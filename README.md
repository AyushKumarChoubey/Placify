# Placify

Placify is a resume builder and job matching platform with a Streamlit frontend
and a FastAPI backend. Candidate resumes are private by default. Recruiter
search and resume details require the candidate's current consent; demo resume
records use a separate search path.

## Run with Docker Compose

Generate fresh local values in your shell and start the stack:

```bash
export SECRET_KEY="$(python -c 'import secrets; print(secrets.token_urlsafe(48))')"
export DB_PASSWORD="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
docker compose up --build
```

Open [http://localhost:8501](http://localhost:8501). Compose runs the Alembic
migration service before starting the API. The API and database have no host
published ports. The web service and API share the `web_api` network; only the
API and migration service share the internal `api_db` network with PostgreSQL.

For local API development outside Compose, set `DATABASE_URL` to a disposable
SQLite file and set `SECRET_KEY` to a newly generated value before running
`alembic upgrade head`, `uvicorn backend.main:app --port 8000`, and
`streamlit run frontend/app.py`. The Streamlit process calls the local API at
`http://127.0.0.1:8000` by default. Never point this workflow at production data.

## Authentication and sessions

Public registration creates seeker accounts only. Existing recruiter accounts
continue to authenticate with their stored role. New passwords must contain at
least 12 characters and no more than 72 UTF-8 bytes. Login continues to verify
existing password hashes without applying the new-registration minimum.

Access tokens are stored in Streamlit's server-side session state. Placify no
longer stores or restores a JWT from a browser cookie. The first frontend run
deletes the legacy `placify_token` cookie. A new browser session, full page
reload, or server restart may require signing in again. Tokens issued before
strict `jti` and `iat` validation was deployed are rejected, so users may need
to sign in again after an authentication upgrade.

Logout clears the local Streamlit session and asks the API to revoke the token.
If the API cannot confirm revocation, Placify still signs out the local session
and displays a warning. In that case the token may remain usable until its
expiry. Previously viewed or copied information cannot be remotely recalled.

## Database migrations

Alembic is the schema migration system; application startup does not create or
alter tables. Apply migrations with:

```bash
alembic upgrade head
```

The token revocation migration is additive and does not modify resume privacy
migrations. Its downgrade refuses to remove unexpired revocation records,
because dropping those records could make revoked tokens usable again. Before
rolling back code or schema, coordinate token expiry or rotate the signing key.

## Test suite

Run tests with synthetic credentials and a temporary working directory so
settings cannot load a project `.env` file:

```bash
PROJECT_DIR="$(pwd)"
TEST_DIR="$(mktemp -d)"
trap 'rm -rf "$TEST_DIR"' EXIT
cd "$TEST_DIR"
SECRET_KEY="synthetic-test-key-with-more-than-32-bytes" \
DATABASE_URL="sqlite:///$TEST_DIR/placify-tests.sqlite3" \
PYTHONPATH="$PROJECT_DIR" \
"$PROJECT_DIR/venv/bin/python" -m pytest -q "$PROJECT_DIR/tests"
```

Migration and API tests create their own temporary SQLite databases. Do not use
the configured application database for tests or migration verification.
