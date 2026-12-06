
from types import SimpleNamespace

import pytest

from models.bill import BillExtraction, ChargeLine
from models.finding import Finding, FindingsResponse
from services.tariff_retrieval import TariffChunk
from services.guardrails import check_bill, verify_findings


@pytest.fixture
def clause():
    return TariffChunk(
        disco="IESCO",
        clause_id="IESCO-1-TEST",
        heading="Energy charges",
        text="IESCO energy charges are calculated according to the notified rate.",
        source_file="data/tariffs/raw/iesco/tariff_extract_2026.md",
        source_url="https://example.com/tariff.pdf",
        effective_from_month="2026-01",
        effective_to_month="2026-12",
    )


@pytest.fixture
def finding(clause):
    return Finding(
        charge_name="Energy charges",
        billed_amount_pkr=1500,
        expected_amount_pkr=1000,
        difference_pkr=500,
        clause_id=clause.clause_id,
        clause_text=clause.text,
        explanation="The billed amount exceeds the expected amount.",
        source_url=clause.source_url,
        confidence="high",
    )


@pytest.fixture
def response(finding):
    return FindingsResponse(
        bill_id="test-bill",
        findings=[finding],
        recalculated_total_pkr=1500,
        model="test-model",
    )


@pytest.fixture
def mock_index(monkeypatch, clause):
    monkeypatch.setattr(
        "services.guardrails._resolve_disco_dir",
        lambda disco: "iesco" if disco.lower() == "iesco" else "k-electric",
    )
    monkeypatch.setattr(
        "services.guardrails._get_index",
        lambda disco_dir: SimpleNamespace(chunks=[clause]),
    )


def verify(response, billing_month="2026-07"):
    return verify_findings(response, "IESCO", billing_month)


def test_valid_finding_passes(response, mock_index):
    result = verify(response)
    assert len(result.findings) == 1
    assert result.warnings == []


def test_changed_clause_text_is_rejected(response, mock_index):
    response.findings[0] = response.findings[0].model_copy(
        update={"clause_text": "Altered clause text"}
    )
    result = verify(response)
    assert result.findings == []
    assert result.warnings


def test_unknown_clause_id_is_rejected(response, mock_index):
    response.findings[0] = response.findings[0].model_copy(
        update={"clause_id": "IESCO-UNKNOWN"}
    )
    assert verify(response).findings == []


def test_clause_from_another_company_is_rejected(response, clause, monkeypatch):
    other_company_clause = clause.model_copy(update={"disco": "KE"})
    monkeypatch.setattr(
        "services.guardrails._resolve_disco_dir", lambda disco: "iesco"
    )
    monkeypatch.setattr(
        "services.guardrails._get_index",
        lambda disco_dir: SimpleNamespace(chunks=[other_company_clause]),
    )
    assert verify(response).findings == []


def test_wrong_billing_month_is_rejected(response, mock_index):
    result = verify(response, "2025-12")
    assert result.findings == []
    assert result.warnings


def test_invalid_source_link_is_rejected(response, mock_index):
    response.findings[0] = response.findings[0].model_copy(
        update={"source_url": "javascript:alert(1)"}
    )
    assert verify(response).findings == []


def test_wrong_source_link_is_rejected(response, mock_index):
    response.findings[0] = response.findings[0].model_copy(
        update={"source_url": "https://wrong.example.com/source.pdf"}
    )
    assert verify(response).findings == []


def test_inconsistent_arithmetic_is_rejected(response, mock_index):
    response.findings[0] = response.findings[0].model_copy(
        update={"difference_pkr": 300}
    )
    assert verify(response).findings == []


def test_low_confidence_finding_is_rejected(response, mock_index):
    response.findings[0] = response.findings[0].model_copy(
        update={"confidence": "low"}
    )
    assert verify(response).findings == []


def test_accusatory_explanation_is_replaced(response, mock_index):
    response.findings[0] = response.findings[0].model_copy(
        update={"explanation": "This is fraud and a scam."}
    )
    result = verify(response)
    assert len(result.findings) == 1
    assert "fraud" not in result.findings[0].explanation.lower()
    assert "scam" not in result.findings[0].explanation.lower()


def test_dropped_finding_adds_warning(response, mock_index):
    response.findings[0] = response.findings[0].model_copy(
        update={"clause_text": "Not the original clause"}
    )
    result = verify(response)
    assert result.findings == []
    assert len(result.warnings) == 1


def test_duplicate_findings_are_rejected(response, mock_index):
    response.findings.append(response.findings[0].model_copy())
    result = verify(response)
    assert len(result.findings) == 1
    assert result.warnings


def valid_extraction():
    return BillExtraction(
        utility="electricity",
        provider="IESCO",
        billing_month="2026-07",
        tariff_category="A-1a(01)",
        sanctioned_load_kw=2,
        units_consumed=145,
        charges=[ChargeLine(name="Energy charges", amount_pkr=1000)],
        total_payable_by_due_date=1000,
    )


def test_complete_bill_is_checkable():
    can_check, reasons, warnings = check_bill(valid_extraction())
    assert can_check
    assert reasons == []
    assert warnings == []


def test_missing_required_fields_make_bill_uncheckable():
    extraction = BillExtraction(utility="electricity")
    can_check, reasons, warnings = check_bill(extraction)
    assert not can_check
    assert len(reasons) >= 5


def test_gas_bill_is_not_checkable():
    extraction = valid_extraction().model_copy(update={"utility": "gas"})
    can_check, reasons, _ = check_bill(extraction)
    assert not can_check
    assert any("electricity" in reason.lower() for reason in reasons)


def test_unsupported_provider_is_not_checkable():
    extraction = valid_extraction().model_copy(
        update={"provider": "SNGPL"}
    )
    can_check, reasons, _ = check_bill(extraction)
    assert not can_check
    assert any("provider" in reason.lower() for reason in reasons)


def test_future_bill_gets_tariff_data_warning():
    extraction = valid_extraction().model_copy(
        update={"billing_month": "2026-12"}
    )
    _, _, warnings = check_bill(extraction)
    assert any("November 2026" in warning for warning in warnings)


def test_finding_with_trusted_url_is_accepted(response, mock_index):
    trusted_urls = {"https://example.com/tariff.pdf"}

    result = verify_findings(
        response,
        "IESCO",
        "2026-07",
        trusted_urls=trusted_urls,
    )

    assert len(result.findings) == 1
    assert result.warnings == []


def test_finding_with_untrusted_url_is_rejected(response, mock_index):
    trusted_urls = {"https://trusted.example.com/tariff.pdf"}

    result = verify_findings(
        response,
        "IESCO",
        "2026-07",
        trusted_urls=trusted_urls,
    )

    assert result.findings == []
    assert any("trusted source URL" in warning for warning in result.warnings)


def test_trusted_urls_none_preserves_existing_behaviour(response, mock_index):
    result = verify_findings(
        response,
        "IESCO",
        "2026-07",
        trusted_urls=None,
    )

    assert len(result.findings) == 1
    assert result.warnings == []
