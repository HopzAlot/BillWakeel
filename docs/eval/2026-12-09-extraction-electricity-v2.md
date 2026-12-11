# Extraction eval — 2026-12-09

Prompt version: v2
Model: gemini-3.5-flash-lite
Scope: electricity samples (11 bills)

## Result

11/11 schema-valid

## Per-sample

- hazeco_001: schema-valid, 3 field(s) off: provider (got 'HAZACO', expected 'HAZECO'); total_payable_by_due_date (got 2586.0, expected 2485.0); total_payable_after_due_date (got 2686.0, expected 2586.0)
- hazeco_002: schema-valid, all fields matched
- hazeco_003: schema-valid, all fields matched
- hazeco_004: schema-valid, 2 field(s) off: provider (got 'HAZARA ELECTRIC SUPPLY COMPANY', expected 'HAZECO'); sanctioned_load_kw (got None, expected 1.0)
- iesco_001: schema-valid, 1 field(s) off: tariff_category (got 'A1a(01)', expected 'A-1a(01)')
- iesco_002: schema-valid, all fields matched
- iesco_003: schema-valid, 1 field(s) off: provider (got 'Islamabad Electric Supply Company', expected 'IESCO')
- k-electric_001: schema-valid, 1 field(s) off: provider (got 'KE', expected 'K-Electric')
- k-electric_002: schema-valid, 4 field(s) off: provider (got 'KE', expected 'K-Electric'); billing_month (got None, expected '2026-04'); units_consumed (got None, expected 16); document_incomplete (got False, expected True)
- lesco_001: schema-valid, 1 field(s) off: provider (got 'Lahore Electric Supply Company', expected 'LESCO')
- lesco_002: schema-valid, all fields matched

## Per-field accuracy

- provider: 5/11
- utility: 11/11
- billing_month: 10/11
- issue_date: 11/11
- due_date: 11/11
- tariff_category: 10/11
- sanctioned_load_kw: 10/11
- meter_reading_previous: 11/11
- meter_reading_current: 11/11
- units_consumed: 10/11
- total_payable_by_due_date: 10/11
- total_payable_after_due_date: 10/11
- consumer_status: 11/11
- reading_type: 11/11
- document_incomplete: 10/11
