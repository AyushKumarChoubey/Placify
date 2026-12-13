# Placify – AI-Powered Resume Builder and Job Matching Platform

Placify is an AI-powered resume builder and job matching platform designed to help job seekers improve their resumes and explore suitable career opportunities.

## Tech stack

- Language: Python
- Frontend: Streamlit
- Backend: FastAPI
- Database: PostgreSQL (Docker Compose) or SQLite (local default)
- ORM: SQLAlchemy
- Authentication: bcrypt password hashes and signed JWT access tokens
- Deployment: Docker and Docker Compose

## Authentication architecture

Authentication is split between the Streamlit frontend and the FastAPI backend.

1. The frontend sends registration or login credentials to the API over the configured service connection.
2. The API validates the request, stores only a bcrypt password hash, and issues a signed HS256 access token after successful login.
3. The frontend keeps the access token in Streamlit server-side session state. It does not write the JWT into a JavaScript-readable browser cookie.
4. Protected API requests send the token in the Authorization: Bearer header.
5. The API verifies the token signature and expiry, checks its token ID against the revocation table, and loads the current user from the database.
6. Role checks use the role stored in the database, not a role value supplied by the frontend.
7. Logout calls the API to revoke the token before clearing the local Streamlit session.

Access tokens expire after 60 minutes by default. Because the token is no longer persisted in a browser cookie, a full browser refresh may require the user to sign in again. This avoids exposing bearer tokens to browser JavaScript.

Recruiter accounts can access candidate information and recruiter-only features. New recruiter registrations therefore require the administrator-configured RECRUITER_SIGNUP_CODE. If that setting is blank, recruiter self-registration is disabled. Existing recruiter accounts are not changed.

The revocation table is created automatically by SQLAlchemy on application startup. Existing access tokens issued before this change do not contain a token ID and will need to be replaced by signing in again.

## Configuration

Copy the example environment file:

    cp .env.example .env

Generate independent secrets:

    python -c "import secrets; print(secrets.token_urlsafe(48))"

Use a generated value for SECRET_KEY and a separate generated value for DB_PASSWORD. DB_PASSWORD should be URL-safe because it is included in the PostgreSQL connection URL. Set RECRUITER_SIGNUP_CODE to a separate secret only when recruiter registration is enabled.

SECRET_KEY must contain at least 32 UTF-8 bytes. Keep .env out of version control and never share these values.

## Run with Docker Compose

    docker compose up --build

The Streamlit frontend is published on port 8501. The API listens on port 8000 inside the private Compose network and is not published directly to the host. The frontend reaches it at http://api:8000.

For a public deployment, expose the frontend through a trusted HTTPS reverse proxy or hosting platform, keep the database and API private, and configure request-rate limiting for login and registration at the edge. Do not expose the database port publicly. The current Streamlit-to-FastAPI calls are server-to-server, so naive IP-based rate limiting inside FastAPI can treat every application user as the same client.

## Run locally without Docker

Create and activate a Python virtual environment, install requirements, configure SECRET_KEY and DATABASE_URL in the environment, then start the API and Streamlit frontend separately:

    pip install -r requirements.txt
    uvicorn backend.main:app --reload
    streamlit run frontend/app.py

For local development, the backend defaults to SQLite. Keep production secrets and database credentials out of source control.

## Project structure

- backend/routers: API endpoints, including authentication
- backend/services: password hashing, JWT creation and verification, and business logic
- backend/dependencies.py: authenticated-user and role dependencies
- backend/models: SQLAlchemy database models, including revoked access tokens
- backend/schemas: request and response validation
- frontend/views: Streamlit pages
- frontend/api_client.py: server-side HTTP client and session handling

## Tests

Run the authentication service unit tests with:

    python -m unittest discover -s tests

## Future scope

- Resume analysis and improvement
- Automated job recommendations
- Resume and job description matching
- Email verification and password reset
- Stronger observability and deployment-level abuse protection
