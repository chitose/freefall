import pytest as _pytest


@_pytest.fixture(autouse=True)
def _no_login_keyring(monkeypatch):
    """Tests never read the real login keyring (it could prompt to unlock)."""
    from freefall import secrets

    monkeypatch.setattr(secrets, "keyring_get", lambda vendor: None)


@_pytest.fixture(autouse=True)
def _no_user_config(monkeypatch, tmp_path_factory):
    """Tests never read ~/.config/freefall/config.toml or ./freefall.toml."""
    from freefall import config

    missing = tmp_path_factory.mktemp("nocfg") / "none.toml"
    monkeypatch.setattr(config, "CONFIG_PATHS", [missing])
