# Prompt changelog

Every prompt change gets a new version file and a line here. Never edit a released version.

| Date | Agent | Version | Jira | Change |
|---|---|---|---|---|
| 2026-10-23 | extraction | v1 | SCRUM-13 | Initial extraction prompt |
| 2026-11-25 | grounding | v1 | SCRUM-31 | Initial grounding prompt: phrase one pre-verified discrepancy, non-accusatory wording only |
| 2026-12-07 | extraction | v2 | SCRUM-51 | Read consumer_status, reading_type and document_incomplete from the bill; never guess consumer_status; privacy rule: no personal or account identifiers in any field; by-due vs "Till"/"After" totals; sanctioned load never MDI; units null for several meter rows without a printed total; redaction is not incompleteness |
| 2026-12-09 | letter | v1 | SCRUM-38 | Initial dispute letter prompt: the model writes only the opening, linking and closing sentences, with no numbers, names or links; code inserts every fact |
| 2026-12-10 | letter | v2 | SCRUM-39 | Tone instructions for polite, firm and blunt ("No More Mr. Nice Guy"): tone changes only the wording of the three connecting parts; blunt stays respectful; no threats in any tone; v1 kept for comparison |

## Final versions (Sprint 4)

The versions the app loads at the end of Sprint 4, tagged on 2026-12-11 (SCRUM-45). `tests/prompt/test_prompt_versions.py`
fails if this table and the code disagree, or if a newer version file exists than the one tagged here.

| Agent | Final version | Tagged | Jira |
|---|---|---|---|
| extraction | v2 | 2026-12-11 | SCRUM-45 |
| grounding | v1 | 2026-12-11 | SCRUM-45 |
| letter | v2 | 2026-12-11 | SCRUM-45 |

