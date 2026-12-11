"""SCRUM-45: prompt files, the changelog and the code agree.

A prompt change must be a new version file with a changelog row, never an edit
of a released version (prompts/CHANGELOG.md). These tests fail if a prompt
file has no changelog row, a row has no file, the version the code loads is
not the one marked final, or a rule the product depends on is missing from
the final prompt text.
"""

import re
from pathlib import Path

import pytest

from agents import extraction, grounding, letter

PROMPTS = Path(__file__).resolve().parents[2] / "prompts"
CHANGELOG = (PROMPTS / "CHANGELOG.md").read_text(encoding="utf-8")

# The version each agent loads in the app.
LOADED = {
    "extraction": extraction.PROMPT_VERSION,
    "grounding": grounding.PROMPT_VERSION,
    "letter": letter.PROMPT_VERSION,
}


def _rows(section_header: str | None = None):
    text = CHANGELOG
    if section_header:
        text = text.split(section_header, 1)[1]
    return [
        [cell.strip() for cell in line.strip().strip("|").split("|")]
        for line in text.splitlines()
        if line.startswith("|") and not set(line) <= set("|-: ")
    ]


def _history_rows():
    header = CHANGELOG.split("## Final versions", 1)[0]
    return [
        [cell.strip() for cell in line.strip().strip("|").split("|")]
        for line in header.splitlines()
        if re.match(r"^\| \d{4}-\d{2}-\d{2} \|", line)
    ]


def _final_rows():
    section = CHANGELOG.split("## Final versions", 1)[1]
    return [
        [cell.strip() for cell in line.strip().strip("|").split("|")]
        for line in section.splitlines()
        if line.startswith("|") and not set(line) <= set("|-: ") and not line.startswith("| Agent")
    ]


def test_every_prompt_file_has_a_changelog_row_and_every_row_has_a_file():
    files = {(p.parent.name, p.stem) for p in PROMPTS.glob("*/v*.md")}
    logged = {(row[1], row[2]) for row in _history_rows()}
    assert files == logged, f"only in files: {files - logged}; only in changelog: {logged - files}"


def test_changelog_rows_say_who_asked_for_the_change():
    for row in _history_rows():
        assert re.match(r"^SCRUM-\d+$", row[3]), f"row without a Jira key: {row}"
        assert len(row[4]) > 15, f"row without a description: {row}"


def test_final_versions_are_tagged_for_every_agent():
    final = {row[0]: row[1] for row in _final_rows()}
    assert set(final) == {"extraction", "grounding", "letter"}


def test_the_version_the_code_loads_is_the_one_tagged_final():
    final = {row[0]: row[1] for row in _final_rows()}
    assert final == LOADED


@pytest.mark.parametrize("agent", sorted(LOADED))
def test_the_final_version_is_the_newest_released_version(agent):
    versions = sorted(int(p.stem[1:]) for p in (PROMPTS / agent).glob("v*.md"))
    assert f"v{versions[-1]}" == LOADED[agent]


@pytest.mark.parametrize("agent", sorted(LOADED))
def test_the_loaded_prompt_file_exists_and_is_not_empty(agent):
    text = (PROMPTS / agent / f"{LOADED[agent]}.md").read_text(encoding="utf-8")
    assert len(text.strip()) > 200


# ── rules the product depends on must stay in the final prompts ─────────
def _final(agent: str) -> str:
    text = (PROMPTS / agent / f"{LOADED[agent]}.md").read_text(encoding="utf-8").lower()
    return " ".join(text.split())  # prompts wrap lines mid-sentence


@pytest.mark.parametrize(
    "needle",
    [
        "never calculate",          # report values as printed
        "null",                     # missing means null, not a guess
        "consumer_status",
        "never work the status out",  # status is only read, never inferred
        "document_incomplete",
        "reading_type",
        "never copy personal or account identifiers",
    ],
)
def test_extraction_prompt_keeps_its_safety_rules(needle):
    assert needle in _final("extraction")


@pytest.mark.parametrize(
    "needle",
    ["do not decide whether", "non-accusatory", "fraud", "do not invent a clause number", "return only the sentence"],
)
def test_grounding_prompt_keeps_its_safety_rules(needle):
    assert needle in _final("grounding")


@pytest.mark.parametrize(
    "needle",
    ["no numbers or digits", "never use the words fraud", "no threats", "no links", "polite", "firm", "blunt"],
)
def test_letter_prompt_keeps_its_safety_rules(needle):
    assert needle in _final("letter")


def test_released_versions_are_not_edited_after_release():
    """A guard against editing a released version: the letter v1 prompt must still
    describe itself as v1 and must not mention the tone rules added in v2."""
    v1 = (PROMPTS / "letter" / "v1.md").read_text(encoding="utf-8").lower()
    assert "prompt v1" in v1 and "no threats" not in v1
