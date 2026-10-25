import pytest

from backend.tests.conftest import pytest_configure


def test_backend_checks_refuse_an_application_database_before_clearing_stores(monkeypatch):
    monkeypatch.setenv("APP_DATABASE_URL", "host=example.invalid dbname=production")
    with pytest.raises(pytest.UsageError, match="Unset APP_DATABASE_URL"):
        pytest_configure()


def test_backend_checks_allow_memory_store_without_an_application_database(monkeypatch):
    monkeypatch.delenv("APP_DATABASE_URL", raising=False)
    pytest_configure()
