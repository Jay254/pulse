import logging

import pytest

from pulse import cli


@pytest.fixture
def httpx_logger():
    logger = logging.getLogger("httpx")
    old = logger.level
    logger.setLevel(logging.NOTSET)
    yield logger
    logger.setLevel(old)


def test_digest_silences_httpx_request_logs(tmp_path, monkeypatch, caplog, httpx_logger):
    monkeypatch.setattr(cli, "default_collectors", lambda: [])
    monkeypatch.setattr(cli, "run_digest", lambda *a, **k: tmp_path / "digest.md")
    caplog.set_level(logging.INFO)

    cli.main(["digest", "--db", str(tmp_path / "pulse.db"), "--out", str(tmp_path)])

    assert httpx_logger.level == logging.WARNING
    httpx_logger.info("HTTP Request: POST https://api.telegram.org/botSECRET/sendMessage")
    assert "SECRET" not in caplog.text
