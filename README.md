# Pensyon: Senior Citizen Pension Payout Tracker

<!-- Section 1: title, description, live URL -->

Tracks the quarterly social pension payout for indigent senior citizens of Lingayen, Pangasinan: beneficiary records with eligibility checks, payout schedules per barangay, claim recording with duplicate-claim blocking, unclaimed lists and a payout summary report.

**Live URL:** https://senior-pension-payout-tracker.onrender.com
**Case study:** CS-28 · ELEC4-A Group 6 · Pangasinan State University · SY 2026-2027

---

## 2. Problem statement, objectives and intended users

**Problem.** Social welfare offices list pension beneficiaries on paper, so missed payouts and duplicate claims are hard to catch. Barangay masterlists arrive in different formats, with the same senior sometimes listed twice, and nobody can say quickly who has not claimed yet.

**Objectives**
1. Keep one clean list of beneficiaries, with the eligibility decision and its reason recorded for each senior.
2. Plan one payout day per barangay per quarter that never falls on a weekend or PH holiday.
3. Record every release and block a second claim for the same quarter, both in the code and in the database.
4. Show who has not claimed yet, and summarize released and unreleased amounts per barangay.

**Intended users**

| Role | What they do |
|------|--------------|
| MSWDO staff | Import masterlists, manage beneficiaries, plan payouts, release claims, view reports, manage accounts |
| Barangay officials | See their own barangay's seniors and schedule, release claims at their barangay hall |
| Senior citizen beneficiaries | See their own record, next payout date, venue and amount, and their claim history |

## 3. Features

| Feature | Screenshot |
|---------|------------|
| Staff dashboard: claimed vs. eligible, released amount, claim-rate chart, next payout days | ![dashboard](docs/screenshots/02-staff-dashboard.png) |
| Beneficiary records with eligibility status and reason; search, filter, add, edit, delete | ![beneficiaries](docs/screenshots/03-beneficiaries.png) |
| Payout schedule per barangay; dates moved off weekends and holidays (reason shown) | ![schedules](docs/screenshots/04-schedules.png) |
| Release desk: record a claim by OSCA ID; duplicate claim blocked; live unclaimed list | ![release](docs/screenshots/05-release-duplicate-blocked.png) |
| Payout summary report per quarter with CSV download and print | ![report](docs/screenshots/06-report.png) |
| CSV import through the pipeline; Pipeline page with each stage and rejected rows | ![pipeline](docs/screenshots/07-pipeline.png) |
| Senior's own page: next payout, record, claim history | ![senior](docs/screenshots/09-senior-dashboard.png) |
| Barangay official view | ![official](docs/screenshots/11-official-dark.png) |
| Analytics: amount released per year and per month (cash, e-wallet, bank), per barangay | ![analytics](docs/screenshots/14-analytics.png) |
| Messages: seniors and barangay officials write to the MSWDO office; staff reply or start a conversation | ![messages](docs/screenshots/15-messages-staff.png) |
| Senior's messages with the MSWDO office | ![senior messages](docs/screenshots/16-messages-senior.png) |
| Excel downloads (report, claims, beneficiaries, pipeline output): dates are real Excel dates and columns are already wide enough to read | – |

## 4. Tech stack

| Part | Choice |
|------|--------|
| Language and runtime | Python 3.11+ (developed on 3.12/3.13) |
| Framework | Flask 3.1 (Jinja2 templates) |
| Database | SQLite (`sqlite3` standard library), schema in `schema.sql` |
| Frontend | Hand-written HTML/CSS, small vanilla JavaScript, Chart.js 4.4.1 and Mermaid 11 (vendored in `static/vendor/`) |
| External APIs | PSGC API (barangays), Nager.Date (PH holidays) |
| Testing | `unittest`, `unittest.mock`, Flask test client |
| Hosting | Render (free web service), `gunicorn app:app` |

**Installed Python modules** (`pip freeze`, same as `requirements.txt`):

```
blinker==1.9.0
certifi==2026.11.20
charset-normalizer==3.5.3
click==8.5.1
Flask==3.1.3
gunicorn==27.0.1
idna==3.21
itsdangerous==2.2.0
Jinja2==3.1.6
MarkupSafe==3.0.4
python-dotenv==1.2.4
requests==2.34.2
urllib3==2.8.0
Werkzeug==3.1.9
```

We installed four directly (`Flask`, `requests`, `python-dotenv`, `gunicorn`). The others are their dependencies.

## 5. System architecture

Full page: [`/architecture`](docs/architecture.html) in the running system (also `docs/architecture.html`).

```mermaid
flowchart TB
  U["Users: MSWDO staff · Barangay officials · Seniors"] -->|HTTPS| H["Render · gunicorn"]
  H --> F["Frontend: Jinja2 pages + fetch() to /api"]
  F --> B["Flask backend: routes/ → services/ → models/"]
  B --> P["pipeline/: Acquire → Validate → Clean → Process → Store → Serve"]
  B -->|"SQL with ? placeholders"| D[("SQLite: barangays, beneficiaries, payout_schedules, claims, users, pipeline_*")]
  P --> D
  B -->|"HTTPS JSON, 5 s timeout, cache"| X["PSGC API · Nager.Date"]
```

Folder layout:

```
app.py               Flask app factory, error handlers, auto-seed
config.py            settings from environment variables
db.py / schema.sql   SQLite connection and tables
core/                custom exceptions, date helpers (recursion)
models/              Person → Beneficiary, User → Staff/Official/BeneficiaryUser, PayoutSchedule, Claim
services/            claims, schedules, beneficiaries, users, reports, eligibility rules, PSGC, holidays, cache
pipeline/            one module per stage + run.py
routes/              pages.py (HTML), api.py (REST), auth.py, helpers.py (login, roles, CSRF)
templates/ static/   pages, CSS, JS, vendored Chart.js and Mermaid
scripts/             seed.py, make_sample_data.py
tests/               unittest suite
ai_slop/             the unreviewed AI version, kept only for the comparison
data/raw/            sample CSVs and fallback data;  data/processed/ pipeline outputs
docs/                architecture.html, pipeline.md, screenshots, test results
```

## 6. Pipeline

Details and sample output: [`docs/pipeline.md`](docs/pipeline.md). Page in the system: **Pipeline** (`/pipeline`).

```mermaid
flowchart LR
  A["1 Acquire<br/>CSV masterlist + PSGC barangay API"] --> B{"2 Validate"}
  B -->|valid| C["3 Clean<br/>names, dates, phones, duplicates"]
  B -->|invalid| X[("Rejects log")]
  C -->|duplicate| X
  C --> D["4 Process<br/>eligibility rules"]
  D --> E[("5 Store<br/>SQLite")]
  E --> F["6 Serve<br/>CSV outputs + REST API"]
  F --> G["Dashboard, schedules, reports"]
```

| Stage | Input | Output | What it does |
|-------|-------|--------|--------------|
| 1 Acquire | CSV file or upload | row dicts with line numbers | Checks columns and size; loads the barangay list from the PSGC API |
| 2 Validate | rows | valid rows + rejects | Required fields, formats, ranges; rejects bad rows with a reason |
| 3 Clean | valid rows | clean records | Proper-case names, ISO dates, mobile format, PSGC code; removes duplicates with sets |
| 4 Process | clean records | records with status | `Beneficiary` objects + eligibility rules (age, residency, other pension, income) |
| 5 Store | records | database rows | Upsert in one transaction |
| 6 Serve | records | CSV files, API data | Cleaned masterlist and rejects CSV; served by `/api/beneficiaries` and pages |

## 7. Course topics map

| Syllabus topic | File and function where it is used |
|----------------|-----------------------------------|
| Variables, data types, comments, arithmetic `+ - * / // % **` | `services/reports.py` `payout_summary()` (claim rate `/`, `*`), `mean_and_std()` (`** 2`, `** 0.5`); `core/dates.py` `period_of()` (`//`), `period_bounds()` (`//`, `%`); `services/schedules.py` `generate_schedules()` (`index % per_day`); `config.py` `pension_per_period()` (`*`) |
| `input()` | `pipeline/run.py` `main()`: asks which CSV to import when no path is given |
| Strings and string methods | `pipeline/clean.py` `clean_name()` (`strip`, `lower`, `capitalize`, `split`, `join`, `replace`), `normalize_contact()`; `pipeline/validate.py` `parse_money()` |
| Selection (`if`, `if-else`, `if-elif-else`) | `pipeline/clean.py` `normalize_contact()`; `services/claims.py` `ClaimService.record()`; `services/psgc.py` `PSGCService.get_barangays()` |
| Loops (`for`, `while`, `break`, `continue`) | `while` in `clean_name()`; `for … continue` in `ValidateStage.run()` and `CleanStage.run()`; `for … continue` in `core/dates.py` `parse_date()` (tries each format); `for … break` in `pipeline/validate.py` `validate_row()` (stops at the first missing field); `for … continue` in `scripts/seed.py` `seed()` |
| Lists, tuples, dictionaries | tuples `DATE_FORMATS`, `REQUIRED_FIELDS`, `EXPECTED_COLUMNS`; dicts for rows, `barangay_lookup()`, `ROLE_CLASSES`; tuple identity key in `clean.py` `identity_key()`; lists of results everywhere |
| Functions and modules (packages) | one module per pipeline stage in `pipeline/`; packages `core`, `models`, `services`, `routes`, `pipeline` |
| Sets | `CleanStage.run()` (`seen_osca`, `seen_people` for duplicates); `services/claims.py` `find_duplicate_claims()`; `ResidencyRule` (barangay code set); `dashboard()` `claimed_periods` |
| Exceptions (custom, `try/except/else/finally`) | custom classes in `core/exceptions.py` (`DuplicateClaimError`, `IneligibleBeneficiaryError`, `PSGCServiceError`, `StageFailedError`, …); `try/except/else/finally` in `pipeline/base.py` `PipelineStage.execute()`; `try/except/finally` in `pipeline/run.py` `run_pipeline()`; `try/except/else` in `services/psgc.py` `get_barangays()` and `routes/auth.py` `login()` |
| File input/output | reads CSV: `pipeline/acquire.py` `read_csv_file()`; writes CSV: `pipeline/serve.py` `ServeStage.run()`, `services/reports.py` `write_summary_file()`; log file: `pipeline/run.py` `_write_log_line()`; JSON cache: `services/cache.py` `JsonFileCache` |
| Recursion | `core/dates.py` `next_working_day()`: base case = a working day; recursive case = try the next day (handles holiday + weekend chains like Dec 24 → Dec 28) |
| Classes, objects, constructors, instance variables, methods | `models/beneficiary.py` `Beneficiary`, `models/schedule.py` `PayoutSchedule`, `Claim`; `services/claims.py` `ClaimService`; `services/psgc.py` `PSGCService` |
| Access modifiers `_protected`, `__private` | `Beneficiary._status`, `Beneficiary.__monthly_income` (only the property setter can change it; rejects negatives); `User.__password_hash` (never exposed); `JsonFileCache._dir` |
| Inheritance and polymorphism | `Person` → `Beneficiary` (overrides `describe()`); `PipelineStage` → six stages (each overrides `run()`); `EligibilityRule` → `AgeRule`, `ResidencyRule`, `NoOtherPensionRule`, `IndigencyRule` (each overrides `check()`); `User` → `StaffUser`, `OfficialUser`, `BeneficiaryUser` (override `can_record_claim_for()`, `can_view_barangay()`, …); exception hierarchy |
| Git and GitHub | this repository: feature branches, pull requests, every member committing (section 17) |

## 8. RESTful API

All endpoints are under `/api`, take and return JSON, and use one error format: `{"error": "message", "field": "name"}` (`field` only when one input is at fault). Log in first with `POST /api/auth/login`; it returns a `csrf_token` to send as the `X-CSRF-Token` header on every POST, PUT and DELETE.

Status codes: `200` OK · `201` created · `204` deleted · `400` validation · `401` not logged in · `403` role or CSRF · `404` not found · `409` duplicate / in use / claim refused · `422` pipeline failed · `500` server error · `503` external API.

| Method | Path | Description | Request body | Sample response | Role |
|--------|------|-------------|--------------|-----------------|------|
| POST | `/api/auth/login` | Log in | `{"username","password"}` | `{"user":{…,"role":"staff"},"csrf_token":"…"}` | public |
| POST | `/api/auth/logout` | Log out | – | `204` | any |
| GET | `/api/me` | Current user | – | `{"user":{…},"csrf_token":"…"}` | any |
| GET | `/api/health` | Health check (Render) | – | `{"status":"ok","beneficiaries":96}` | public |
| GET | `/api/barangays` | Barangays with eligible counts | – | `{"barangays":[{"code":"015522028","name":"Poblacion","eligible":3}]}` | any |
| POST | `/api/barangays/sync` | Refresh from PSGC | – | `{"synced":32,"source":"live"}` | staff |
| GET | `/api/beneficiaries?q=&barangay=&status=&page=&per_page=` | List (officials: own barangay; seniors: self) | – | `{"items":[…],"total":96,"page":1,"per_page":25}` | any |
| GET | `/api/beneficiaries/:id` | One beneficiary | – | `{"id":1,"osca_id":"LNG-00001","status":"eligible",…}` | any (scoped) |
| POST | `/api/beneficiaries` | Create; eligibility checked | `{"osca_id","last_name","first_name","middle_name","sex","birthdate","barangay_code","address","contact_no","monthly_income","has_other_pension"}` | `201 {…,"status":"eligible","status_reason":""}` | staff |
| PUT | `/api/beneficiaries/:id` | Update (any subset of fields; `"status":"inactive"` + `"status_reason"`) | `{"contact_no":"09175550101"}` | `200 {…}` | staff |
| DELETE | `/api/beneficiaries/:id` | Delete (409 if they have claims) | – | `204` | staff |
| GET | `/api/beneficiaries/:id/claims` | Claim history | – | `{"items":[…]}` | any (scoped) |
| GET | `/api/schedules?period=&barangay=&status=` | Payout schedules | – | `{"items":[{"id":33,"period":"2026-Q4","payout_date":"2026-12-01","moved_reason":"",…}]}` | any (scoped) |
| GET | `/api/schedules/:id` | One schedule with counts | – | `{…,"claimed_count":2,"eligible_count":3}` | any (scoped) |
| POST | `/api/schedules` | Create one (date moved off holidays) | `{"barangay_code","period","payout_date","venue","amount?","status?"}` | `201 {…}` | staff |
| POST | `/api/schedules/generate` | Plan a whole quarter | `{"period":"2027-Q2","start_date":"2027-04-05","per_day":4,"venue?","amount?","status?"}` | `201 {"count":32,"items":[…]}` | staff |
| PUT | `/api/schedules/:id` | Update date, venue, status | `{"status":"open"}` | `200 {…}` | staff |
| DELETE | `/api/schedules/:id` | Delete (409 if claims exist) | – | `204` | staff |
| GET | `/api/schedules/:id/unclaimed` | Eligible seniors who have not claimed | – | `{"count":1,"items":[{"osca_id":"LNG-00101",…}]}` | staff, official |
| GET | `/api/claims?period=&barangay=&schedule_id=&limit=` | Claims list | – | `{"count":112,"items":[…]}` | staff, official |
| POST | `/api/claims` | Record a claim; amount comes from the schedule | `{"schedule_id":40,"osca_id":"LNG-00015","claimant_type":"self","representative_name":"","remarks":""}` | `201 {"id":114,"amount":3000,…}` · `409 {"error":"Duplicate claim blocked: …"}` | staff, official (own barangay) |
| DELETE | `/api/claims/:id` | Void a wrong entry | – | `204` | staff |
| GET | `/api/reports/summary?period=` | Payout summary | – | `{"period":"2026-Q4","rows":[…],"totals":{…},"stats":{"mean_rate":…,"std_rate":…}}` | staff, official |
| GET | `/api/reports/summary.csv?period=` | Same, as CSV | – | `text/csv` file | staff |
| GET | `/api/reports/summary.xlsx?period=` | Same, as an Excel file (fitted columns, real dates, peso format) | – | `.xlsx` file | staff, official (own barangay) |
| GET | `/api/claims.xlsx?period=` · `/api/beneficiaries.xlsx?q=&status=&barangay=` | Claims / beneficiaries as Excel | – | `.xlsx` file | staff, official (own barangay) |
| GET | `/api/analytics?year=&month=` | Totals per month of a year, per year, per barangay | – | `{"year":2026,"months":[…12],"by_year":[…],"barangays":[…],"totals":{"amount":906000,…}}` · `400` bad month | staff, official (own barangay) |
| GET | `/api/messages` | Conversations and unread count (staff: all; others: their own) | – | `{"unread":3,"threads":[…]}` | any logged-in user |
| GET | `/api/messages/:user_id` | One conversation; marks it read | – | `{"contact":{…},"items":[{"body":"…","from_office":true,…}]}` · `403` someone else's | any (own only unless staff) |
| POST | `/api/messages` | Send a message. Staff give `to` (user id, OSCA ID or username) | `{"to":"LNG-00010","body":"…"}` · seniors/officials: `{"body":"…"}` | `201 {…}` · `400` empty or over 2000 characters · `404` unknown person | any logged-in user |
| GET | `/api/holidays/:year` | PH holidays (cached Nager.Date) | – | `{"year":2026,"source":"live","items":[{"date":"2026-12-25","name":"Christmas Day"}]}` | any |
| GET | `/api/pipeline/runs` | Run history | – | `{"items":[…]}` | staff |
| GET | `/api/pipeline/runs/latest` · `/api/pipeline/runs/:id` | One run with stages and rejects | – | `{"id":2,"status":"done","stages":[…],"rejects":[…]}` | staff |
| POST | `/api/pipeline/run` | Upload a CSV (multipart field `file`) | form-data | `201 {"run_id":2,"records_out":20,"rejected":4,…}` | staff |
| GET | `/api/users?role=&q=` · `/api/users/:id` | Accounts (no password hashes) | – | `{"items":[…]}` | staff |
| POST | `/api/users` | Create account | `{"username","full_name","role","password","barangay_code?","osca_id?","email?"}` | `201 {…}` | staff |
| PUT | `/api/users/:id` | Update (password optional) | `{"full_name":"…"}` | `200 {…}` | staff |
| DELETE | `/api/users/:id` | Delete (not yourself) | – | `204` | staff |

**Postman / Thunder Client:** send `POST /api/auth/login`, copy `csrf_token`, add header `X-CSRF-Token: <token>`; the session cookie is kept automatically.

## 9. External APIs

| API | Link | Used for | Key? |
|-----|------|----------|------|
| PSGC API (built from PSA data) | https://psgc.gitlab.io/api/ | Official barangay list of Lingayen (`015522000`) for the residency check and the barangays table (`services/psgc.py`, Acquire stage) | No |
| Nager.Date | https://date.nager.at | PH public holidays, so payout days skip holidays (`services/holidays.py`) | No |

Both are called from the backend only, with a 5-second timeout and `raise_for_status()`. Responses are cached as JSON files (PSGC 30 days, holidays 7 days). If an API is down the system uses the stale cache, then a bundled fallback file in `data/raw/`, and shows a note instead of crashing. Nager.Date announced that its v3 endpoints end on 31 January 2027; update `BASE_URL` in `services/holidays.py` when the new version is out.

**Payments:** none. The LGU releases cash at the barangay hall; the system does not collect money.

## 10. Installation and run

```bash
git clone https://github.com/<owner>/<repo>.git
cd <repo>
python -m venv .venv
# Windows: .venv\Scripts\activate      macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
pip list                                   # confirm the installed modules
copy .env.example .env                     # macOS/Linux: cp .env.example .env
python -m unittest discover -s tests -v    # all tests must pass
python -m scripts.seed                     # optional: the app also seeds itself when the database is empty
python -m pipeline.run data/raw/new_registrations_dec2026.csv   # run the pipeline once
flask --app app run --debug                # or: python app.py   → http://127.0.0.1:5000
```

`python -m http.server` only serves static files and cannot run the Python logic or the API, so this system uses the Flask server.

## 11. Environment variables

| Variable | Example | Meaning |
|----------|---------|---------|
| `SECRET_KEY` | long random string | Signs the session cookie. Required in production |
| `DATABASE_PATH` | (blank) | SQLite file; blank = `instance/pensyon.db` |
| `PSGC_MUNICIPALITY_CODE` | `015522000` | PSGC code of the municipality (Lingayen) |
| `MUNICIPALITY_NAME` | `Lingayen, Pangasinan` | Shown in the header |
| `MONTHLY_PENSION` | `1000` | Monthly social pension in PHP (paid ×3 per quarter) |
| `INDIGENCY_INCOME_LIMIT` | `3000` | Highest monthly income still counted as indigent (LGU policy) |
| `EXTERNAL_API_TIMEOUT` | `5` | Seconds before an external API call gives up |
| `USE_LIVE_APIS` | `1` | `0` = never call external APIs (cache/fallback only) |
| `AUTO_SEED` | `1` | Load sample data when the database is empty |
| `MAIL_SERVER` | (blank) | SMTP server for an e-mail copy of staff replies (e.g. Brevo `smtp-relay.brevo.com`). Blank = off |
| `MAIL_PORT` · `MAIL_USERNAME` · `MAIL_PASSWORD` · `MAIL_FROM` | `587` | SMTP login and sender address |

## 12. Database and sample data

```mermaid
erDiagram
  barangays ||--o{ beneficiaries : "lives in"
  barangays ||--o{ payout_schedules : "has"
  barangays ||--o{ users : "official of"
  beneficiaries ||--o{ claims : "receives"
  payout_schedules ||--o{ claims : "released at"
  users ||--o{ claims : "released by"
  beneficiaries ||--o| users : "login of"
  pipeline_runs ||--o{ pipeline_stage_logs : "logs"
  pipeline_runs ||--o{ pipeline_rejects : "rejects"
  users ||--o{ messages : "conversation with the office"
```

Key rules in `schema.sql`: `beneficiaries.osca_id` UNIQUE; `payout_schedules` UNIQUE(`barangay_code`, `period`); `claims` UNIQUE(`beneficiary_id`, `period`) so the database itself refuses a duplicate claim.

**Seed:** `python -m scripts.seed` (`--reset` to reload). It runs the pipeline on `data/raw/beneficiaries_masterlist.csv` (102 rows, 6 deliberately bad), creates the accounts, plans nine quarters (`2025-Q1` to `2026-Q3` closed, `2026-Q4` open, `2027-Q1` scheduled) and records claims through `ClaimService`. All names and numbers are made up; passwords are hashed (PBKDF2-SHA256).

| Role | Sample accounts |
|------|-----------------|
| MSWDO staff | 20 (`staff01` … `staff20`) |
| Barangay officials | 32 (one per barangay, `brgy.<barangay>`) |
| Senior citizens | 96 (username = OSCA ID in lowercase) |

| Table | Rows after seeding |
|-------|--------------------|
| barangays | 32 |
| beneficiaries | 96 |
| payout_schedules | 288 |
| claims | 600+ (depends on today's date: Q4 claims exist only for payout days already reached) |
| messages | 11 sample messages in 7 conversations |
| users | 148 |

**Test logins (test data only):**

| Role | Username | Password |
|------|----------|----------|
| MSWDO staff | `staff01` | `Staff@2026` |
| Barangay official | `brgy.poblacion` | `Brgy@2026` |
| Senior citizen | `lng-00001` | `Senior@2026` |

## 13. Testing

```bash
python -m unittest discover -s tests -v
python -m unittest discover -s tests -v 2> docs/test-results.txt
```

160 tests, all passing ([docs/test-results.txt](docs/test-results.txt)). Tests run on a temporary copy of the seeded database with external APIs switched off.

| File | Covers |
|------|--------|
| `tests/test_pipeline.py` | every stage: positive, negative and boundary case (e.g. age 120 vs 121, turning 60 today, empty input, rollback on a bad row); full run; failed run marks later stages skipped |
| `tests/test_models.py` | classes, inherited and overridden methods, private attribute, role subclasses |
| `tests/test_eligibility.py` | each rule (boundaries), polymorphic checker, custom rule plug-in |
| `tests/test_dates.py` | date formats, leap day, age, quarters, recursive `next_working_day()` and its depth guard |
| `tests/test_services.py` | claims (duplicate, closed, ineligible, wrong barangay, role, void), schedules, beneficiaries, users, reports; `assertRaises` for every custom exception |
| `tests/test_external_apis.py` | PSGC and Nager.Date replaced with `unittest.mock.patch`: success, timeout, HTTP error, cache, fallback |
| `tests/test_api.py` | endpoints with the Flask test client: status codes, JSON, validation, roles, CSRF, upload |
| `tests/test_pages.py` | login, role access, forms, field errors, CSRF, create a user then log in as them |
| `tests/test_features.py` | Excel files (real dates, column widths, blank and long values), analytics (months add up to the year, one month, empty year, bad month), messages (who can read/write, length limits, unread counts, e-mail copy with a mocked SMTP server) |

![test results](docs/screenshots/13-test-results.png)

## 14. Deployment

Platform: **Render** free web service (`render.yaml` in the repo).

1. Push the repository to GitHub.
2. Render → New → Blueprint → pick the repo (or New → Web Service with build `pip install -r requirements.txt` and start `gunicorn app:app --workers 1 --timeout 120`).
3. Set the variables from `.env.example` (`SECRET_KEY` is generated by the blueprint).
4. Deploy, then open `/api/health`, log in as each role, record a claim, and import `data/raw/new_registrations_dec2026.csv`.

Free-tier limits we ran into: the service sleeps after 15 minutes without traffic (open the URL a few minutes before presenting), and there is no permanent disk, so the SQLite file resets on every redeploy or restart. The app reseeds itself when the database is empty. One gunicorn worker is used so two workers never seed at the same time.

## 15. AI slop vs. engineered

Page in the system: **AI slop vs. ours** (`/compare`). The unreviewed AI versions are kept in `ai_slop/` and are never imported by the app or deployed.

| Desktop: before | Desktop: after |
|---|---|
| ![slop](static/img/compare/slop-desktop.png) | ![engineered](static/img/compare/engineered-desktop.png) |

| Aspect | AI slop | Engineered |
|--------|---------|------------|
| Code structure | One function does SQL, rules and output; period hard-coded | `ClaimService`; models, services, routes, pipeline in packages |
| Readability | `c[1] == b[0]`, `if claimed == False` | Named columns, small functions, docstrings |
| Validation | None | Open schedule, eligible senior, same barangay, representative name |
| Error handling | Raw `IntegrityError` crashes | Custom exceptions, 409 with a clear message |
| Security | f-string SQL (injection); amount from the browser | `?` placeholders, amount from the schedule, CSRF, hashed passwords, role checks |
| Accessibility | Low-contrast text, unlabeled inputs | AA contrast, labels, focus outlines, live regions, skip link |
| Responsiveness | Fixed 1200 px widths | Fluid layout down to 360 px |
| Performance | N×M queries for unclaimed list | One `NOT EXISTS` query, indexed |
| Tests | None; fails 6 of 7 shared tests | Passes 7 of 7 + full suite |
| Documentation | Comments restate code | README, endpoint table, diagrams, architecture page |

Proof: `python -m unittest ai_slop.test_compare -v` runs the same seven claim tests on both versions ([docs/slop-test-results.txt](docs/slop-test-results.txt)): engineered 7 pass; slop 1 pass, 3 fail, 3 errors.

## 16. AI usage disclosure

| Tool | Used for |
|------|----------|
| Claude (Anthropic) | Drafting the first version of the code, tests, sample data generator, architecture page and this README; producing the `ai_slop/` before-versions |
| (add any others you used) | |

Every member reviewed, ran and tested the code and can explain it in their own words.

| Name | GitHub | Role |
|------|--------|------|
| Rhuella Marie C. Untalan (leader) | [@Ella-Eiram](https://github.com/Ella-Eiram) | Project lead; data pipeline and CSV import, eligibility rules, PSGC API integration, architecture page, deployment |
| John Louie C. Caasi | [@johnlouiecaasi-arch](https://github.com/johnlouiecaasi-arch) | Claims and payout schedules, duplicate-claim blocking, REST API, Nager.Date holidays API, reports |
| Daniel Eidderf P. Manaois | [@danieleidderfm-cpu](https://github.com/danieleidderfm-cpu) | Domain models and user accounts, login and roles, HTML pages and UI design, AI slop vs. engineered comparison |

Course project for ELEC4 (Python), Pangasinan State University. Sample data is fictional. Chart.js (MIT) and Mermaid (MIT) are included in `static/vendor/` with their licenses.
