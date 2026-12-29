import pytest


@pytest.fixture(autouse=True)
def _no_telegram_env(monkeypatch):
    """Keep tests from sending real messages if the variables are set locally."""
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.delenv("TELEGRAM_CHAT_ID", raising=False)
