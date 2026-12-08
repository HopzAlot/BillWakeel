# Extraction eval — 2026-12-09

Prompt version: v2
Model: gemini-3.5-flash-lite
Scope: electricity samples (11 bills)

## Result

11/11 schema-valid

## Per-sample

- hazeco_001: schema-valid, 2 field(s) off: provider (got 'HAZACO', expected 'HAZECO'); tariff_category (got None, expected 'A-1a(01)')
- hazeco_002: schema-valid, 1 field(s) off: consumer_status (got 'unprotected', expected None)
- hazeco_003: schema-valid, all fields matched
- hazeco_004: schema-valid, 2 field(s) off: provider (got 'HAZACO', expected 'HAZECO'); sanctioned_load_kw (got None, expected 1.0)
- iesco_001: schema-valid, 2 field(s) off: provider (got 'ISLAMABAD ELECTRIC SUPPLY COMPANY (LTD).', expected 'IESCO'); tariff_category (got 'A1a(01)', expected 'A-1a(01)')
- iesco_002: schema-valid, 1 field(s) off: provider (got 'ISLAMABAD ELECTRIC SUPPLY COMPANY (LTD).', expected 'IESCO')
- iesco_003: schema-valid, all fields matched
- k-electric_001: schema-valid, all fields matched
- k-electric_002: schema-valid, 4 field(s) off: provider (got 'KE', expected 'K-Electric'); billing_month (got None, expected '2026-04'); units_consumed (got None, expected 16); document_incomplete (got False, expected True)
- lesco_001: schema-valid, 1 field(s) off: provider (got 'Lahore Electric Supply Company', expected 'LESCO')
- lesco_002: schema-valid, all fields matched

## Per-field accuracy

- provider: 5/11
- utility: 11/11
- billing_month: 10/11
- issue_date: 11/11
- due_date: 11/11
- tariff_category: 9/11
- sanctioned_load_kw: 10/11
- meter_reading_previous: 11/11
- meter_reading_current: 11/11
- units_consumed: 10/11
- total_payable_by_due_date: 11/11
- total_payable_after_due_date: 11/11
- consumer_status: 10/11
- reading_type: 11/11
- document_incomplete: 10/11
