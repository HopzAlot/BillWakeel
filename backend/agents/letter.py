"""Dispute-Letter Agent v1 (SCRUM-38): turns verified findings into a letter
the user reviews and sends themselves. Nothing is ever sent automatically.

The letter is bound to the findings:
- Code writes every fact: each charge, billed and expected amount, difference,
  clause id, the quoted clause and its source link.
- Gemini writes only the opening, one linking sentence and the closing
  (prompts/letter/v2.md). It is never shown charge names, amounts or any text
  from the bill, so instruction-like text on a bill cannot reach it.
- Its text is checked in code: no digits or money words (so no invented amount
  or clause number), no links, no accusatory words. On failure it is asked once more,
  then a plain template is used instead.
- Code appends the disclaimer.

Only charges billed above the expected amount go in. A charge billed below it
is left out (a complaint should not ask to pay more), and the disclaimer says so.
"""

from __future__ import annotations

import re
from pathlib import Path

from config import settings
from models.bill import BillExtraction
from models.finding import Finding, FindingsResponse
from models.letter import LetterResponse, Tone
from services.gemini import GeminiError, extract_text, get_llm, invoke_with_retry

PROMPT_VERSION = "v2"
TEMPLATE_MODEL = "template"

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
_PROMPT_PATH = _REPO_ROOT / "prompts" / "letter" / f"{PROMPT_VERSION}.md"

_PARTS = ("OPENING", "LINK", "CLOSING")
_PART_RE = re.compile(r"^\s*(OPENING|LINK|CLOSING)\s*:\s*(.*)$")
_MAX_PART_CHARS = 400
_BANNED_RE = re.compile(r"\b(fraud\w*|cheat\w*|steal\w*|stole\w*|illegal\w*|scam\w*)\b", re.I)
_LINK_RE = re.compile(r"https?://|www\.", re.I)
# Amounts written out in words ("five hundred rupees") slip past the digit check.
# No threats in any tone, blunt included: a letter that threatens is a worse
# letter and could hurt the user.
_THREAT_RE = re.compile(
    r"\b(court|sue|sued|suing|lawsuit|lawyer\w*|legal\w*|attorney|penalt\w*|"
    r"consequences|prosecut\w*|police|media|public)\b",
    re.I,
)
_MONEY_WORDS_RE = re.compile(
    r"\b(rupees?|rs|pkr|hundred|thousand|lakh|lac|crore|percent|per ?cent)\b", re.I
)

# Fixed wording used when the model is unavailable or its text fails a check.
# One per tone, so the tone choice still works offline. Same checks as model
# text: no digits, money words, links, accusations or threats.
_TEMPLATES: dict[str, dict[str, str]] = {
    "polite": {
        "OPENING": (
            "I have compared my electricity bill with the published tariff, and I would be "
            "grateful if you could review the charges listed below."
        ),
        "LINK": (
            "Please check each of these charges against the cited tariff clause and correct "
            "the bill if any was charged wrongly."
        ),
        "CLOSING": (
            "I would appreciate a written reply and, if needed, a corrected bill. "
            "Thank you for your help."
        ),
    },
    "firm": {
        "OPENING": (
            "I have compared my electricity bill with the published tariff. The charges "
            "listed below need to be reviewed."
        ),
        "LINK": (
            "Check each of these charges against the cited tariff clause and correct the "
            "bill where it was charged wrongly."
        ),
        "CLOSING": (
            "I expect a prompt written reply and a corrected bill if one is needed."
        ),
    },
    "blunt": {
        "OPENING": (
            "I compared my bill with the published tariff. These charges do not match it."
        ),
        "LINK": (
            "Check each one against the clause cited. Fix the ones that are wrong."
        ),
        "CLOSING": (
            "Send me a written reply and a corrected bill. I expect both."
        ),
    },
}


class NoVerifiedFindingsError(Exception):
    """There is nothing to dispute: the endpoint answers 409 and writes no letter."""


def write_letter(
    bill_id: str,
    extraction: BillExtraction,
    findings: FindingsResponse,
    tone: Tone = "polite",
) -> LetterResponse:
    """Draft a dispute letter from findings that already passed verification.

    Raises NoVerifiedFindingsError (and makes no model call) when no finding
    shows a charge billed above the expected amount.
    """
    disputed = [f for f in findings.findings if f.difference_pkr > 0]
    left_out = [f for f in findings.findings if f.difference_pkr <= 0]
    if not disputed:
        if left_out:
            raise NoVerifiedFindingsError(
                "Every difference found was a charge billed below the published tariff, "
                "so there is nothing to dispute."
            )
        raise NoVerifiedFindingsError(
            "There are no verified findings for this bill, so no letter can be written."
        )

    parts, model = _connecting_text(tone, len(disputed))
    body = _assemble_body(extraction, disputed, parts)
    return LetterResponse(
        bill_id=bill_id,
        tone=tone,
        subject=_subject(extraction),
        body=body,
        cited_clause_ids=list(dict.fromkeys(f.clause_id for f in disputed)),
        disclaimer=_disclaimer(left_out),
        prompt_version=PROMPT_VERSION,
        model=model,
    )


# --- Facts, written by code --------------------------------------------------

def _money(amount: float) -> str:
    return f"Rs. {amount:,.2f}"


def _subject(extraction: BillExtraction) -> str:
    month = f" for {extraction.billing_month}" if extraction.billing_month else ""
    return f"Request to review charges on my electricity bill{month}"


def _fact_lines(index: int, finding: Finding) -> list[str]:
    return [
        f"{index}. {finding.charge_name}: billed {_money(finding.billed_amount_pkr)}, "
        f"expected {_money(finding.expected_amount_pkr)} under clause {finding.clause_id}, "
        f"a difference of {_money(finding.difference_pkr)}.",
        f'   Published clause: "{finding.clause_text.strip()}"',
        f"   Source: {finding.source_url}",
    ]


def _assemble_body(
    extraction: BillExtraction, disputed: list[Finding], parts: dict[str, str]
) -> str:
    # Personal and account details are left blank for the user to fill in.
    month = extraction.billing_month or "____________"
    lines = [
        "To: ____________________",
        "",
        "Consumer name: ____________________",
        "Reference number: ____________________",
        f"Bill month: {month}",
        "",
        "Dear Sir or Madam,",
        "",
        parts["OPENING"],
        "",
    ]
    for index, finding in enumerate(disputed, start=1):
        lines += _fact_lines(index, finding) + [""]
    lines += [
        parts["LINK"],
        "",
        "This letter covers only the charges listed above. Other charges on the bill "
        "were not reviewed in it.",
        "",
        parts["CLOSING"],
        "",
        "Yours sincerely,",
        "____________________",
    ]
    return "\n".join(lines)


def _disclaimer(left_out: list[Finding]) -> str:
    text = (
        "Drafted by BillWakeel. This is not legal advice. The expected amounts come from "
        "the published tariff as recorded in the app; please check every figure against "
        "your bill before you send it. You review and send this letter yourself: nothing "
        "has been sent."
    )
    if left_out:
        names = ", ".join(dict.fromkeys(f.charge_name for f in left_out))
        text += (
            f" Left out of the letter because they were billed below the published tariff: "
            f"{names}."
        )
    return text


# --- Connecting sentences, written by Gemini and checked in code -------------

def _connecting_text(tone: Tone, count: int) -> tuple[dict[str, str], str]:
    """Returns (parts, model name). Two tries, then the template."""
    for _ in range(2):
        try:
            parts = _parse_parts(_ask_model(tone, count))
        except GeminiError:
            continue
        if parts is not None:
            return parts, settings.gemini_model
    return dict(_TEMPLATES[tone]), TEMPLATE_MODEL


def _ask_model(tone: Tone, count: int) -> str:
    message = {
        "role": "user",
        "content": (
            f"{_PROMPT_PATH.read_text()}\n\n"
            f"Tone: {tone}\n"
            f"Number of charges listed: {count}"
        ),
    }
    llm = get_llm(temperature=0.3)
    return extract_text(invoke_with_retry(llm, [message]))


def _parse_parts(text: str) -> dict[str, str] | None:
    """The three labelled parts, or None if any is missing or fails a check."""
    parts: dict[str, str] = {}
    current = None
    for line in text.splitlines():
        match = _PART_RE.match(line)
        if match:
            current = match.group(1)
            parts[current] = match.group(2).strip()
        elif current and line.strip():
            parts[current] = f"{parts[current]} {line.strip()}".strip()
    if set(parts) != set(_PARTS):
        return None
    for value in parts.values():
        if not _acceptable(value):
            return None
    return parts


def _acceptable(text: str) -> bool:
    return (
        0 < len(text) <= _MAX_PART_CHARS
        and not any(ch.isdigit() for ch in text)
        and not _LINK_RE.search(text)
        and not _BANNED_RE.search(text)
        and not _THREAT_RE.search(text)
        and not _MONEY_WORDS_RE.search(text)
    )
