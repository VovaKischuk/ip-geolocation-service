from pathlib import Path

import pytest

from geolocation_service.config import Settings, get_settings


def test_trusted_proxies_are_read_from_comma_separated_env_var(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GEO_TRUSTED_PROXIES", "10.0.0.0/8, 192.168.0.1 ,")

    settings = Settings(_env_file=None)

    assert settings.trusted_proxies == ["10.0.0.0/8", "192.168.0.1"]


def test_defaults_point_at_public_ip_api(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)  # make sure no local .env file is picked up
    get_settings.cache_clear()

    settings = get_settings()

    assert settings.provider == "ip_api"
    assert str(settings.ip_api.base_url) == "http://ip-api.com/"
    assert settings.trusted_proxies == ["127.0.0.1"]


def test_provider_settings_are_read_from_nested_env_vars(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GEO_IP_API__BASE_URL", "https://pro.ip-api.com")
    monkeypatch.setenv("GEO_IP_API__TIMEOUT_SECONDS", "2.5")

    settings = Settings(_env_file=None)

    assert str(settings.ip_api.base_url) == "https://pro.ip-api.com/"
    assert settings.ip_api.timeout_seconds == 2.5
