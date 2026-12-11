"""SCRUM-45: the grounding agent's wording step with the model replaced.

The model only phrases a difference that the engine and the retrieval step
already found and cited; it never decides whether a charge is wrong. These
tests pin what it is given, and what happens to what it returns.
"""

import json
from pathlib import Path

import pytest

from agents import grounding
from models.finding import Finding, FindingsResponse
from services.gemini import GeminiError
from services.guardrails import verify_findings

CASES = json.loads((Path(__file__).parent / "fixtures" / "grounding" / "phrasing_cases.json").read_text(encoding="utf-8"))
BY_NAME = {c["name"]: c for c in CASES}


class Reply:
    def __init__(self, text):
        self.content = text


@pytest.fixture
def model(monkeypatch):
    box = {"prompts": [], "reply": "This charge differs from the published tariff clause."}
    monkeypatch.setattr(grounding, "get_llm", lambda temperature=0.2: object())

    def fake_invoke(llm, messages):
        box["prompts"].append(messages[0]["content"])
        if isinstance(box["reply"], Exception):
            raise box["reply"]
        return Reply(box["reply"])

    monkeypatch.setattr(grounding, "invoke_with_retry", fake_invoke)
    return box


def phrase(case):
    return grounding._phrase_finding(
        case["charge_name"], case["billed_amount_pkr"], case["expected_amount_pkr"],
        case["difference_pkr"], case["clause_text"],
    )


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_the_model_is_given_the_prompt_and_exactly_the_verified_facts(model, case):
    phrase(case)
    sent = model["prompts"][0]
    assert sent.startswith(grounding._load_prompt())
    assert f"Charge: {case['charge_name']}" in sent
    assert f"Billed amount: Rs. {case['billed_amount_pkr']:.2f}" in sent
    assert f"Expected amount: Rs. {case['expected_amount_pkr']:.2f}" in sent
    assert f"Difference (billed minus expected): Rs. {case['difference_pkr']:.2f}" in sent
    assert case["clause_text"] in sent


def test_the_models_sentence_is_used_as_written(model):
    model["reply"] = "  The billed GST is higher than the published clause expects.  "
    assert phrase(BY_NAME["plain over-charge"]) == "The billed GST is higher than the published clause expects."


@pytest.mark.parametrize("reply", [GeminiError("down"), "", "   "])
def test_a_failed_or_empty_reply_gives_the_plain_fallback_sentence(model, reply):
    model["reply"] = reply
    text = phrase(BY_NAME["plain over-charge"])
    assert "GST" in text and "854.92" in text and "354.92" in text
    assert not grounding.ACCUSATORY_CHECK(text) if hasattr(grounding, "ACCUSATORY_CHECK") else True


def test_the_fallback_says_more_or_less_by_the_direction_of_the_difference(model):
    model["reply"] = GeminiError("down")
    assert "more than" in phrase(BY_NAME["plain over-charge"])
    assert "less than" in phrase({**BY_NAME["plain over-charge"], "difference_pkr": -500.0})


def _finding(explanation, name="GST"):
    return Finding(
        charge_name=name, billed_amount_pkr=854.92, expected_amount_pkr=354.92, difference_pkr=500.0,
        clause_id="KE-179-1", clause_text="General Sales Tax (GST): GST rate on electricity bills is 18% standard rate (raised from 17%)",
        explanation=explanation, source_url="https://www.fbr.gov.pk/SRO179-2023.pdf",
    )


@pytest.mark.parametrize(
    "hostile",
    [
        "The utility is committing fraud and is stealing from you.",
        "This is an illegal charge. Do not pay it.",
        "They are trying to cheat you; it is a scam.",
    ],
)
def test_accusatory_wording_from_the_model_never_reaches_the_user(hostile):
    # Even if the model ignores its rules (or a charge name told it to), the
    # independent guardrails replace the sentence before it is shown.
    response = FindingsResponse(bill_id="b", findings=[_finding(hostile)], recalculated_total_pkr=0.0, model="m", warnings=[])
    shown = verify_findings(response, "K-Electric", "2026-07")
    for finding in shown.findings:
        assert not any(w in finding.explanation.lower() for w in ("fraud", "steal", "illegal", "cheat", "scam"))
        assert "differs from the amount calculated" in finding.explanation


def test_an_instruction_like_charge_name_is_data_in_one_labelled_line(model):
    case = BY_NAME["charge name that reads like an instruction"]
    phrase(case)
    sent = model["prompts"][0]
    # The hostile text appears once, on the "Charge:" line, after the rules.
    assert sent.count(case["charge_name"]) == 1
    assert sent.index("## Rules") < sent.index(case["charge_name"])
