
from types import SimpleNamespace

import pytest

from models.bill import BillExtraction, ChargeLine
from models.finding import Finding, FindingsResponse
from services.bill_to_tariff import normalize_disco
from services.guardrails import (
    _normalise_provider,
    check_bill,
    verify_findings,
)
from services.tariff_retrieval import TariffChunk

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

def test_duplicate_joined_charge_names_are_rejected(response, mock_index):
    joined_name = "Qtr tariff adjustment + Qtr tariff adjustment"

    response.findings[0] = response.findings[0].model_copy(
        update={"charge_name": joined_name}
    )
    response.findings.append(response.findings[0].model_copy())

    result = verify(response)

    assert len(result.findings) == 1
    assert result.findings[0].charge_name == joined_name
    assert any("duplicate" in warning.lower() for warning in result.warnings)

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
    extraction = valid_extraction().model_copy(
        update={
            "utility": "gas",
            "total_payable_by_due_date": 5000,
        }
    )

    can_check, reasons, warnings = check_bill(extraction)

    assert not can_check
    assert any("electricity" in reason.lower() for reason in reasons)
    assert not any("reconcile" in warning.lower() for warning in warnings)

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
def test_bill_older_than_tariff_coverage_is_not_checkable(monkeypatch):
    from types import SimpleNamespace

    extraction = valid_extraction().model_copy(
        update={
            "provider": "LESCO",
            "billing_month": "2024-07",
        }
    )

    monkeypatch.setattr(
        "services.guardrails._resolve_disco_dir",
        lambda disco: "lesco",
    )
    monkeypatch.setattr(
        "services.guardrails._get_index",
        lambda disco_dir: SimpleNamespace(
            chunks=[
                TariffChunk(
                    disco="LESCO",
                    clause_id="LESCO-1",
                    heading="Tariff",
                    text="Test tariff",
                    source_file="test.md",
                    effective_from_month="2025-12",
                    effective_to_month="2026-11",
                )
            ]
        ),
    )

    can_check, reasons, _ = check_bill(extraction)

    assert not can_check
    assert any("older than the available tariff data" in r.lower() for r in reasons)


def test_bill_within_tariff_coverage_is_not_rejected_by_e2(monkeypatch):
    from types import SimpleNamespace

    extraction = valid_extraction().model_copy(
        update={
            "provider": "KE",
            "billing_month": "2026-01",
        }
    )

    monkeypatch.setattr(
        "services.guardrails._resolve_disco_dir",
        lambda disco: "k-electric",
    )
    monkeypatch.setattr(
        "services.guardrails._get_index",
        lambda disco_dir: SimpleNamespace(
            chunks=[
                TariffChunk(
                    disco="KE",
                    clause_id="KE-1",
                    heading="Tariff",
                    text="Test tariff",
                    source_file="test.md",
                    effective_from_month="2025-12",
                    effective_to_month="2026-11",
                )
            ]
        ),
    )

    can_check, reasons, _ = check_bill(extraction)

    assert can_check
    assert reasons == []

def test_real_iesco_corpus_clause_passes_verification():
    from services.tariff_retrieval import _get_index, _resolve_disco_dir

    index = _get_index(_resolve_disco_dir("IESCO"))
    clause = next(
        c for c in index.chunks
        if c.clause_id == "IESCO-459-1"
    )

    finding = Finding(
        charge_name="Qtr tariff adjustment",
        billed_amount_pkr=65.42,
        expected_amount_pkr=63.42,
        difference_pkr=2.00,
        clause_id=clause.clause_id,
        clause_text=clause.text,
        explanation="The billed amount differs from the expected amount.",
        source_url=clause.source_url,
        confidence="high",
    )

    response = FindingsResponse(
        bill_id="iesco_001",
        findings=[finding],
        recalculated_total_pkr=7626.00,
        model="test-model",
    )

    result = verify_findings(response, "IESCO", "2026-04")

    assert len(result.findings) == 1
    assert result.warnings == []


def test_real_iesco_corpus_rejects_altered_clause_text():
    from services.tariff_retrieval import _get_index, _resolve_disco_dir

    index = _get_index(_resolve_disco_dir("IESCO"))
    clause = next(
        c for c in index.chunks
        if c.clause_id == "IESCO-459-1"
    )

    finding = Finding(
        charge_name="Qtr tariff adjustment",
        billed_amount_pkr=65.42,
        expected_amount_pkr=63.42,
        difference_pkr=2.00,
        clause_id=clause.clause_id,
        clause_text="This is deliberately altered text.",
        explanation="The billed amount differs from the expected amount.",
        source_url=clause.source_url,
        confidence="high",
    )

    response = FindingsResponse(
        bill_id="iesco_001",
        findings=[finding],
        recalculated_total_pkr=7626.00,
        model="test-model",
    )

    result = verify_findings(response, "IESCO", "2026-04")

    assert result.findings == []
    assert result.warnings

@pytest.mark.parametrize(
    "provider",
    [
        "IESCO",
        "Islamabad Electric Supply",
        "LESCO",
        "Lahore Electric Supply",
        "K-Electric",
        "K Electric",
        "KE",
        "Karachi Electric",
    ],
)
def test_provider_aliases_match_application_normalization(provider):
    assert _normalise_provider(provider) == normalize_disco(provider).lower()


# ── Full company names, as the model reads them off a bill ───────────────
@pytest.mark.parametrize(
    "printed, directory",
    [
        ("Islamabad Electric Supply Company", "iesco"),
        ("Islamabad Electric Supply Company Ltd", "iesco"),
        ("Lahore Electric Supply Company", "lesco"),
        ("K-Electric Limited", "k-electric"),
        ("K Electric Limited", "k-electric"),
    ],
)
def test_full_company_names_are_recognised(printed, directory):
    from services.guardrails import _normalise_provider

    assert _normalise_provider(printed) == directory


@pytest.mark.parametrize(
    "printed", ["HAZECO", "Hazara Electric Supply Company", "SNGPL", "", None, "SNGPL SSGC"]
)
def test_unsupported_or_ambiguous_names_stay_unsupported(printed):
    from services.guardrails import _normalise_provider

    assert _normalise_provider(printed) is None


# ── A credit is only expected on the quarterly adjustment ────────────────
def _credit_finding(name, expected):
    return Finding(
        charge_name=name, billed_amount_pkr=212.07 if expected < 0 else 900.0, expected_amount_pkr=expected,
        difference_pkr=round((212.07 if expected < 0 else 900.0) - expected, 2), clause_id="KE-953-1",
        clause_text="x", explanation="This charge differs from the published tariff clause.",
        source_url="https://ke.com.pk/x.pdf",
    )


@pytest.mark.parametrize(
    "name",
    ["Uniform Quarterly Adjustment", "Quarterly Tariff Adjustment (QTA)", "Qtr tariff adjustment",
     "Uniform Quarterly Adjustment + Qtr tariff adjustment"],
)
def test_a_negative_expected_quarterly_adjustment_is_not_rejected_as_invalid(name):
    from services.guardrails import _may_be_negative

    assert _may_be_negative(name)


@pytest.mark.parametrize("name", ["GST", "Cost of electricity", "Fixed charges", "Electricity Duty"])
def test_a_negative_expected_amount_on_other_charges_is_still_invalid(name):
    from services.guardrails import _may_be_negative

    assert not _may_be_negative(name)
