"""SCRUM-39: the same facts in every tone.

The facts (charge names, amounts, clause ids, quoted clause text, links) are
written by code, so a tone can only change the three connecting parts. These
tests prove it for the fixed wording and for model text, and prove the
checks that keep the blunt tone respectful and free of threats.
"""

import re

import pytest

from agents import letter as letter_agent
from agents.letter import write_letter
from models.bill import BillExtraction
from models.finding import Finding, FindingsResponse
from services.gemini import GeminiError

TONES = ("polite", "firm", "blunt")

# Text a model could plausibly write in each tone.
MODEL_TEXT = {
    "polite": (
        "OPENING: I have compared my bill with the published tariff and would be grateful "
        "if you could review the charges below.\n"
        "LINK: Please check each charge against the cited clause and correct it if needed.\n"
        "CLOSING: Thank you for looking into this. I would appreciate a written reply."
    ),
    "firm": (
        "OPENING: I have compared my bill with the published tariff. The charges below "
        "need to be reviewed.\n"
        "LINK: Check each charge against the cited clause and correct it where it was wrong.\n"
        "CLOSING: I expect a prompt written reply and a corrected bill."
    ),
    "blunt": (
        "OPENING: I compared my bill with the tariff. These charges do not match.\n"
        "LINK: Check each one against its clause. Fix the wrong ones.\n"
        "CLOSING: Send a written reply and a corrected bill."
    ),
}

BANNED = re.compile(r"\b(fraud|cheat|steal|stole|illegal|scam)\w*", re.I)
THREATS = re.compile(
    r"\b(court|sue|lawsuit|lawyer|legal|penalt\w*|consequences|prosecut\w*|police|media)\b", re.I
)
INSULTS = re.compile(
    r"\b(stupid|idiot\w*|incompetent|liar\w*|useless|ridiculous|pathetic|disgrace\w*|shame\w*|"
    r"greedy|crooks?|thieves|thief)\b",
    re.I,
)


def _finding(name, billed, expected, clause):
    return Finding(
        charge_name=name,
        billed_amount_pkr=billed,
        expected_amount_pkr=expected,
        difference_pkr=round(billed - expected, 2),
        clause_id=clause,
        clause_text=f"Clause text for {name}.",
        explanation="This charge differs from the published tariff clause.",
        source_url="https://www.example.gov.pk/tariff.pdf",
    )


FINDINGS = FindingsResponse(
    bill_id="bill-1",
    findings=[
        _finding("GST", 855.70, 355.70, "KE-179-1"),
        _finding("Fixed charges", 1250.00, 1000.00, "KE-262-4"),
    ],
    recalculated_total_pkr=2485.0,
    model="test",
    warnings=[],
)
EXTRACTION = BillExtraction(utility="electricity", provider="K-Electric", billing_month="2026-07")


def _numbers(text):
    return sorted(re.findall(r"\d[\d,]*\.?\d*", text))


def _stub_model(monkeypatch, per_tone):
    monkeypatch.setattr(
        letter_agent, "_ask_model", lambda tone, count: per_tone[tone]
    )


def _offline(monkeypatch):
    def boom(tone, count):
        raise GeminiError("offline")

    monkeypatch.setattr(letter_agent, "_ask_model", boom)


@pytest.mark.parametrize("source", ["model", "template"])
def test_same_facts_in_every_tone(monkeypatch, source):
    if source == "model":
        _stub_model(monkeypatch, MODEL_TEXT)
    else:
        _offline(monkeypatch)

    letters = {t: write_letter("bill-1", EXTRACTION, FINDINGS, t) for t in TONES}

    for tone, letter in letters.items():
        assert letter.tone == tone
        assert letter.model == (letter_agent.settings.gemini_model if source == "model" else "template")
        for text in ("855.70", "355.70", "1,250.00", "1,000.00", "KE-179-1", "KE-262-4", "GST", "Fixed charges"):
            assert text in letter.body, f"{tone}: {text} missing"
        assert sorted(letter.cited_clause_ids) == ["KE-179-1", "KE-262-4"]
        assert letter.disclaimer
        assert not BANNED.search(letter.body), tone
        assert not THREATS.search(letter.body), tone
        assert not INSULTS.search(letter.body), tone

    # Every number in the letter is a fact, so the numbers are identical.
    assert len({tuple(_numbers(l.body)) for l in letters.values()}) == 1
    assert len({l.subject for l in letters.values()}) == 1
    assert len({l.disclaimer for l in letters.values()}) == 1
    # And the tones are not the same letter.
    assert len({l.body for l in letters.values()}) == 3


def test_every_fixed_template_passes_the_same_checks_as_model_text():
    for tone, parts in letter_agent._TEMPLATES.items():
        assert set(parts) == {"OPENING", "LINK", "CLOSING"}, tone
        for text in parts.values():
            assert letter_agent._acceptable(text), (tone, text)


@pytest.mark.parametrize("tone", TONES)
@pytest.mark.parametrize(
    "bad",
    [
        "I will take you to court if this is not fixed.",
        "You will face legal consequences.",
        "I will go to the media about this.",
        "This is fraud and you are thieves.",
        "Pay me back 500 rupees now.",
        "See https://example.com for proof.",
    ],
)
def test_threats_accusations_and_invented_figures_are_rejected_in_every_tone(monkeypatch, tone, bad):
    text = f"OPENING: {bad}\nLINK: Please check each charge.\nCLOSING: Thank you."
    _stub_model(monkeypatch, {t: text for t in TONES})
    letter = write_letter("bill-1", EXTRACTION, FINDINGS, tone)
    assert letter.model == "template"  # rejected twice, fixed wording used
    assert bad not in letter.body


def test_the_chosen_tone_and_prompt_version_reach_the_model(monkeypatch):
    seen = []

    class Reply:
        content = MODEL_TEXT["blunt"]

    monkeypatch.setattr(letter_agent, "get_llm", lambda temperature=0.3: object())
    monkeypatch.setattr(
        letter_agent, "invoke_with_retry", lambda llm, prompt: seen.append(prompt) or Reply()
    )
    letter = write_letter("bill-1", EXTRACTION, FINDINGS, "blunt")
    sent = seen[0][0]["content"]
    assert "Tone: blunt" in sent
    assert "Dispute letter prompt v2" in sent
    # The model is shown the tone and a count only: no amounts, no charge names.
    assert "855" not in sent and "GST" not in sent
    assert letter.prompt_version == "v2"


def test_the_prompt_file_describes_all_three_tones():
    text = (letter_agent._PROMPT_PATH).read_text()
    for word in ("polite", "firm", "blunt", "No More Mr. Nice Guy", "No threats"):
        assert word in text
