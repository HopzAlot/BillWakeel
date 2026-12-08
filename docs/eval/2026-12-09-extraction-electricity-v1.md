# Extraction eval — 2026-12-09

Prompt version: v1
Model: gemini-3.5-flash-lite
Scope: electricity samples (11 bills)

## Result

11/11 schema-valid

## Per-sample

- hazeco_001: schema-valid, 3 field(s) off: provider (got 'HAZARESCO', expected 'HAZECO'); total_payable_by_due_date (got 2586.0, expected 2485.0); total_payable_after_due_date (got 2686.0, expected 2586.0)
- hazeco_002: schema-valid, 3 field(s) off: provider (got 'HAZARA ELECTRIC SUPPLY COMPANY', expected 'HAZECO'); consumer_status (got 'unprotected', expected None); reading_type (got 'actual', expected None)
- hazeco_003: schema-valid, 1 field(s) off: provider (got 'HAZARA ELECTRIC SUPPLY COMPANY', expected 'HAZECO')
- hazeco_004: schema-valid, 2 field(s) off: provider (got 'HAZARA ELECTRIC SUPPLY COMPANY', expected 'HAZECO'); sanctioned_load_kw (got 1.5, expected 1.0)
- iesco_001: schema-valid, 2 field(s) off: provider (got 'ISLAMABAD ELECTRIC SUPPLY COMPANY (LTD).', expected 'IESCO'); tariff_category (got 'A1a(01)', expected 'A-1a(01)')
- iesco_002: schema-valid, 1 field(s) off: provider (got 'ISLAMABAD ELECTRIC SUPPLY COMPANY (LTD).', expected 'IESCO')
- iesco_003: schema-valid, all fields matched
- k-electric_001: schema-valid, 1 field(s) off: provider (got 'KE', expected 'K-Electric')
- k-electric_002: schema-valid, 4 field(s) off: provider (got 'KE', expected 'K-Electric'); billing_month (got '2026-03', expected '2026-04'); sanctioned_load_kw (got 1.0, expected None); document_incomplete (got False, expected True)
- lesco_001: schema-valid, all fields matched
- lesco_002: schema-valid, 3 field(s) off: meter_reading_previous (got 12956.0, expected None); meter_reading_current (got 14285.0, expected None); units_consumed (got 1329.0, expected None)

## Per-field accuracy

- provider: 3/11
- utility: 11/11
- billing_month: 10/11
- issue_date: 11/11
- due_date: 11/11
- tariff_category: 10/11
- sanctioned_load_kw: 9/11
- meter_reading_previous: 10/11
- meter_reading_current: 10/11
- units_consumed: 10/11
- total_payable_by_due_date: 10/11
- total_payable_after_due_date: 10/11
- consumer_status: 10/11
- reading_type: 10/11
- document_incomplete: 10/11
