# Team plan (Group 6): ownership, commits and Q&A prep

The rubric grades each member on **their own commits from their own GitHub account**, spread over the project, with at least one feature branch and pull request each. Do not upload everything in one commit from one account.

## Suggested ownership (adjust it, then copy it into README section 17)

| Member | Owns (commits, presents, answers first) | Folders |
|--------|-----------------------------------------|---------|
| Rhuella (leader) | Pipeline + import, eligibility rules, architecture page, deployment | `pipeline/`, `services/eligibility.py`, `services/psgc.py`, `docs/`, `render.yaml` |
| John Louie | Claims and payout schedules, REST API, holidays API | `services/claims.py`, `services/schedules.py`, `services/holidays.py`, `routes/api.py`, `core/dates.py` |
| Daniel | Models, users/login, pages and UI, AI slop comparison, tests for pages/API | `models/`, `services/users.py`, `routes/pages.py`, `routes/auth.py`, `templates/`, `static/`, `ai_slop/` |

Everyone: tests for their own part (`tests/`), and their rows in the README.

## Suggested commit order

1. Leader creates the repo with `README.md`, `.gitignore`, `requirements.txt`, `config.py`, `db.py`, `schema.sql`, `app.py`, invites the others (Settings → Collaborators).
2. Each member runs `git config --global user.name` / `user.email` (email used on GitHub), then works on a branch, e.g. `feat/pipeline`, `feat/claims-api`, `feat/ui-pages`.
3. Commit in small steps with clear messages (`feat: block duplicate claims per period`, `test: boundary age 60 in ProcessStage`), push, open a pull request, and have another member review and merge.

## Answers to the panel's practice questions (know them without notes)

| Question | Where to show it |
|----------|------------------|
| Walk through the pipeline. What happens to a bad date or negative number? | `pipeline/validate.py` `validate_row()` raises `ValidationError`; `ValidateStage.run()` logs it with `ctx.reject()` and `continue`s. Shown on the Pipeline page under "Rejected rows" (rows 22 and 23 of the sample file). |
| Inheritance and polymorphism? | `pipeline/base.py` `PipelineStage` → six stages overriding `run()`; `services/eligibility.py` `EligibilityRule.check()`; `models/user.py` `User.can_record_claim_for()` overridden by `OfficialUser`. |
| A custom exception: raised, caught, what the user sees? | `DuplicateClaimError` raised in `ClaimService.record()`; caught by `handle_pension_error` in `app.py`, which returns `409 {"error": "Duplicate claim blocked: …"}`; the release page shows it in red. |
| Recursion and its base case? | `core/dates.py` `next_working_day()`. Base case: the day is not a weekend or holiday. Dec 24 → 25 → 26 → 27 → Dec 28. |
| Why a virtual environment? `pip list` vs `pip freeze`? | Keeps this project's packages separate from other projects. `pip list` = readable table; `pip freeze` = exact `name==version` lines for `requirements.txt`. |
| What does Flask do that `python -m http.server` cannot? | Runs Python per request: routes, sessions/login, database, the REST API. `http.server` only sends files. |
| Why `?` placeholders in SQL? | The driver passes values separately, so text like `'); DROP TABLE claims; --` is data, not SQL (see `ai_slop/claims_slop.py` for the unsafe version). |
| Payment confirmation? | Not applicable: the system does not collect money (cash is released by the LGU). |
| External API slow or down? | `services/psgc.py` / `services/holidays.py`: `timeout=5`, `raise_for_status()`, `except requests.RequestException` → stale cache → bundled file in `data/raw/`. The holidays panel shows a note when the fallback is used. |
| A test that fakes the external API, and why? | `tests/test_external_apis.py` `@patch("services.psgc.requests.get", side_effect=requests.Timeout)`: tests must not depend on the internet and must be able to test the failure path. |

## Live demo script (4-5 min)

1. Log in as `staff01`: dashboard numbers and chart.
2. Users → New account → official for a barangay → log out → log in as the new user (live user test).
3. As staff: Beneficiaries → Add with a future birthdate (validation message) → fix → saved with status; Edit; Delete.
4. Payout schedules → an open barangay → release a claim by OSCA ID → try the same OSCA ID again (duplicate blocked).
5. Import → upload `data/raw/new_registrations_dec2026.csv` → Pipeline page (4 rejected rows with reasons).
6. Plan a quarter → holidays panel (Nager.Date) → dates moved off weekends/holidays.
7. Log in as `brgy.poblacion` and `lng-00001` to show the other roles.
