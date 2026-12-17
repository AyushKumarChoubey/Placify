# Placify

Placify is a resume and recruitment platform with separate seeker and recruiter
workspaces. This document describes the implementation on the current
development branch; the authentication hardening work in PR #2 remains a
separate branch and is not included here.

## Architecture

| Layer | Implementation |
| --- | --- |
| Frontend | Streamlit, in `frontend/` |
| API | FastAPI routers in `backend/routers/` |
| Persistence | SQLAlchemy models in `backend/models/` |
| Schema changes | Alembic revisions in `migrations/versions/` |
| Resume parsing | PDF, DOCX and TXT extraction in `backend/services/resume_parser.py` |
| Resume/job matching | Evidence extraction and ranking in `backend/services/resume_intelligence.py` |
| Databases | SQLite for isolated development/tests; PostgreSQL URL support through SQLAlchemy |

The Streamlit client sends authenticated requests to FastAPI using bearer
tokens. The API enforces seeker/recruiter roles and resource ownership. Seeker
public registration creates seeker accounts. Existing recruiter accounts can
continue to authenticate through the recruiter login flow.

## Resume privacy

Real resumes belong to one seeker. Search is off by default. Recruiter search
and profile access require the resume to be active and the latest consent event
to grant the current `resume-search-v2` policy. Recruiter search and detail
access are written to metadata-only audit events before protected results are
returned; audit failure denies access. Candidate lists and job-match results do
not include resume text. Full text is returned only by an authorized detail
request. Imported demo resumes use a separate table and API paths and do not
participate in real candidate search or consent.

Consent revocation blocks new requests. Requests authorized before revocation
may finish, and information previously viewed or copied cannot be remotely
recalled.

## Matching methodology and limits

Resume and job extraction is deterministic and evidence-only:

- Skills are matched using whole-word vocabulary entries and a documented set
  of common aliases (for example, `Postgres`/`PostgreSQL` and `ReactJS`/`React`).
- Job skills in the dedicated required-skills field are treated as required.
  Description lines label a skill as required or preferred only when the text
  states that distinction.
- Experience counts are used only when a number of years is explicitly stated
  near experience text. Education is read from a labelled education section.
- Certifications, projects, achievements, responsibilities and technology
  mentions are retained as extracted text. The matcher does not generate
  qualifications or infer experience from dates, demographics or job titles.
- Required and preferred skill coverage are displayed separately. The recruiter
  ranking orders required coverage, preferred coverage, then lexical TF-IDF
  similarity. Missing experience or education evidence does not lower the rank.
- TF-IDF is word-based lexical similarity, not semantic understanding. It is a
  tie-break signal, not an overall match score. Placify does not claim that
  coverage or similarity predicts hiring success.

No external embedding provider or model is configured in this branch. Semantic
matching beyond explicit aliases remains a future improvement; deterministic
matching remains available without external services or credentials.

The synthetic, manually labelled evaluation set is in
`tests/fixtures/resume_matching_labeled.json`. Its evidence-aware ranking and
TF-IDF-only baseline are measured by
`tests/test_resume_matching_evaluation.py` at a top-three cutoff. The fixture
is small and synthetic; its precision/recall and ranking metrics are regression
signals, not estimates of real-world recruiting quality.

## Local development with an isolated SQLite database

Use a new temporary directory for the database and run processes from that
directory. This keeps local settings separate from project files. Set
`PLACIFY_ROOT` to the absolute checkout path and use synthetic, development-only
values. Do not use a production database URL or production credentials.

```sh
mkdir -p /private/tmp/placify-local
cd /private/tmp/placify-local
export PLACIFY_ROOT=/absolute/path/to/AI-RESUME
export PYTHONPATH="$PLACIFY_ROOT"
export DATABASE_URL=sqlite:////private/tmp/placify-local/placify.sqlite3
export SECRET_KEY=synthetic-local-only-key-change-before-any-shared-use

(cd "$PLACIFY_ROOT" && "$PLACIFY_ROOT/venv/bin/alembic" upgrade head)
```

In one terminal, start the API from the temporary directory:

```sh
cd /private/tmp/placify-local
PYTHONPATH="$PLACIFY_ROOT" DATABASE_URL="$DATABASE_URL" SECRET_KEY="$SECRET_KEY" \
  "$PLACIFY_ROOT/venv/bin/uvicorn" backend.main:app --app-dir "$PLACIFY_ROOT" \
  --host 127.0.0.1 --port 8000
```

In another terminal, start Streamlit:

```sh
cd /private/tmp/placify-local
PYTHONPATH="$PLACIFY_ROOT" API_URL=http://127.0.0.1:8000 \
  "$PLACIFY_ROOT/venv/bin/streamlit" run "$PLACIFY_ROOT/frontend/app.py" \
  --server.address 127.0.0.1 --server.port 8501
```

Open `http://127.0.0.1:8501`; the API health endpoint is
`http://127.0.0.1:8000/health`. Stop the API and Streamlit with Ctrl+C. The
SQLite file above is synthetic development data and can be removed only when
you have finished with that specific temporary test directory.

## Migrations

Always point Alembic explicitly at a disposable test database. Current
development migrations should be applied with `alembic upgrade head`; do not
use ORM `create_all()` as a schema migration mechanism. For example, in a new
temporary working directory:

```sh
cd /absolute/path/to/AI-RESUME
DATABASE_URL=sqlite:////private/tmp/placify-migration-test.sqlite3 \
  venv/bin/alembic upgrade head
```

The current recruiter lifecycle revision is `20261214_0001` after
`20261213_0002`. Authentication PR #2 independently adds revision
`20261214_0003` from `20261213_0002`. If both branches are later integrated,
Alembic will have two heads until a deliberate two-parent merge revision is
added after integration. Do not resolve that graph by editing either existing
revision or silently changing its parent.

## Tests and quality checks

```sh
venv/bin/python -m pytest -q
git diff --check
```

Tests create synthetic accounts and temporary databases. Migration tests cover
SQLite. PostgreSQL requires a running disposable PostgreSQL server; the current
environment's Docker daemon and local PostgreSQL server are unavailable, so
PostgreSQL execution must be completed in an environment that can provision an
isolated instance. Do not point tests or migrations at a configured or
production database.

## PostgreSQL and deployment prerequisites

Set an explicit SQLAlchemy PostgreSQL URL and synthetic credentials for local
integration tests. Use a newly created disposable database/container with no
shared data volume, run Alembic against that database, and remove only the
resources created for the test. Verify migration, foreign-key, transaction and
concurrency behavior before deployment.

Compose uses an isolated internal database network, a separate web/API network,
loopback-only host ports, required secret inputs, service health checks and a
project-scoped PostgreSQL volume. It does not publish the database port. The
database volume is persistent; use a unique Compose project name for disposable
test runs and remove only that test project's resources after review. Migrations
are a separate, explicit operation and are not run automatically by API startup.
The Compose environment values are still supplied as container environment
variables. Use deployment-specific secret storage, TLS, backups, monitoring,
resource limits and CORS settings before production use.

For a disposable local Compose run, use an explicit synthetic environment file
outside the repository and a unique project name. Apply migrations deliberately
before starting the API:

```sh
docker compose --env-file /path/to/synthetic-compose.env -p placify-task05-test \
  --profile operations run --rm migrate
docker compose --env-file /path/to/synthetic-compose.env -p placify-task05-test \
  up --build
```

The API and Streamlit ports bind to `127.0.0.1`; the database has no host port.
Do not reuse a project name or volume for disposable test data.

## Known limitations

- Semantic embeddings and an external AI provider are not configured.
- Resume extraction is text-based; image-only/scanned PDFs need OCR, which is
  not enabled.
- Candidate matching scans currently consented resumes and computes lexical
  similarity at request time. Large datasets will need measured query/index and
  ranking optimization.
- PostgreSQL live-server validation and full live-browser workflow testing are
  still required before Task 05 acceptance.
- Token revocation changes from Authentication PR #2 are not on this branch.
