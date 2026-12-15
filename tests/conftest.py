import pytest as _pytest


@_pytest.fixture(autouse=True)
def _no_login_keyring(monkeypatch):
    """Tests never read the real login keyring (it could prompt to unlock)."""
    from freefall import secrets

    monkeypatch.setattr(secrets, "keyring_get", lambda vendor: None)
