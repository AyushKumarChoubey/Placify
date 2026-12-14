from pathlib import Path

import yaml


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def test_compose_networks_isolate_database_and_keep_api_unpublished():
    compose = yaml.safe_load((PROJECT_ROOT / "docker-compose.yml").read_text())
    services = compose["services"]

    assert "ports" not in services["api"]
    assert "ports" not in services["db"]
    assert services["api"]["expose"] == ["8000"]
    assert set(services["api"]["networks"]) == {"web_api", "api_db"}
    assert services["web"]["networks"] == ["web_api"]
    assert services["db"]["networks"] == ["api_db"]
    assert services["migrate"]["networks"] == ["api_db"]
    assert compose["networks"]["api_db"]["internal"] is True


def test_compose_runs_alembic_before_api_and_requires_synthetic_credentials():
    compose = yaml.safe_load((PROJECT_ROOT / "docker-compose.yml").read_text())
    services = compose["services"]
    api_dependencies = services["api"]["depends_on"]

    assert services["migrate"]["command"] == "alembic upgrade head"
    assert api_dependencies["migrate"]["condition"] == "service_completed_successfully"
    assert "${SECRET_KEY:?" in services["api"]["environment"]["SECRET_KEY"]
    assert "${DB_PASSWORD:?" in services["db"]["environment"]["POSTGRES_PASSWORD"]
    assert "${DB_PASSWORD:?" in services["api"]["environment"]["DATABASE_URL"]
