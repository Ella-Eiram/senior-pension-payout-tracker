# Pensyon processing pipeline

A barangay masterlist (CSV) goes through six stages. Each stage is its own class in `pipeline/`,
inherits `PipelineStage` (`pipeline/base.py`) and overrides `run()`. `pipeline/run.py` runs them in
order and logs records in, records out, rejects and time per stage in `pipeline_runs`,
`pipeline_stage_logs` and `pipeline_rejects`, plus a line in `logs/pipeline.log`.

```mermaid
flowchart LR
  A["1 Acquire<br/>CSV masterlist + PSGC barangay API"] --> B{"2 Validate"}
  B -->|valid| C["3 Clean<br/>names, dates, phones, duplicates"]
  B -->|invalid| X[("Rejects log")]
  C -->|duplicate| X
  C --> D["4 Process<br/>eligibility rules"]
  D --> E[("5 Store<br/>SQLite")]
  E --> F["6 Serve<br/>CSV + Excel outputs, REST API"]
  F --> G["Dashboard, schedules, reports"]
```

| # | Stage | File | Input → output | What it does |
|---|-------|------|----------------|--------------|
| 1 | Acquire | `pipeline/acquire.py` | CSV file or upload → list of row dicts | Checks the 11 columns and size, numbers each row, loads the barangay list from the PSGC API (cache → live → stale cache → bundled file). |
| 2 | Validate | `pipeline/validate.py` | rows → valid rows | Required fields, OSCA ID format `LNG-00123`, name characters, sex, birthdate (real date, not future, age ≤ 120), barangay in the PSGC list, mobile number length, income ≥ 0, yes/no. Raises `ValidationError`; the row is logged with the reason. |
| 3 | Clean | `pipeline/clean.py` | valid rows → clean records | Proper-case names, ISO dates, `09XXXXXXXXX` mobiles, barangay name → PSGC code, income as number. Sets drop duplicate OSCA IDs and same-person rows (name + birthdate); a person already registered under another OSCA ID is rejected; an existing OSCA ID becomes an update. |
| 4 | Process | `pipeline/process.py` | clean records → records with status | Builds `Beneficiary` objects and applies `EligibilityChecker` (age 60+, residency, no other pension, income at or below the limit). Inactive records stay inactive. |
| 5 | Store | `pipeline/store.py` | records → database rows | Upserts barangays and beneficiaries in one transaction (rollback on any error). |
| 6 | Serve | `pipeline/serve.py` | records → files + API | Writes `data/processed/masterlist_run_N.csv` / `.xlsx` and `rejects_run_N.csv` / `.xlsx`. The records are served by `/api/beneficiaries`, `/api/pipeline/runs/latest` and the Pipeline page. |

Run it:

```bash
python -m pipeline.run data/raw/new_registrations_dec2026.csv
```

Sample output (24 rows: 18 new, 2 updates, 4 bad):

```
Pipeline run #2 on new_registrations_dec2026.csv: DONE
#  Stage     Status      In  Out  Err       ms  Message
1  Acquire   done         0   24    0    ...    Read 24 rows; 32 barangays from PSGC (...)
2  Validate  done        24   22    2    ...    22 valid, 2 rejected
3  Clean     done        22   20    2    ...    18 new, 2 updates, 2 duplicates removed
4  Process   done        20   20    0    ...    19 eligible, 1 not eligible
5  Store     done        20   20    0    ...    Saved 20 beneficiaries in one transaction
6  Serve     done        20   20    0    ...    Wrote masterlist_run_2.csv and rejects_run_2.csv

Rejected rows:
  row  22 LNG-00140    [Validate] Unrecognized date '31/02/1950'. Use YYYY-MM-DD
  row  23 LNG-00141    [Validate] Monthly income cannot be negative
  row  24 LNG-00102    [Clean] Duplicate OSCA ID LNG-00102 in this file
  row  25 LNG-00142    [Clean] Already registered under OSCA ID LNG-00010
```
