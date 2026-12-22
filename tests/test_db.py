from __future__ import annotations

from relaix import db


def _connect_args(monkeypatch, url: str) -> dict:
    seen: dict = {}
    real = db.create_engine

    def spy(u, **kw):
        seen.update(kw)
        return real(u, **kw)

    monkeypatch.setattr(db, "create_engine", spy)
    db.set_database_url(url)
    db.get_engine()
    return seen.get("connect_args", {})


def test_postgres_sem_connect_timeout_recebe_10(monkeypatch):
    args = _connect_args(monkeypatch, "postgresql+psycopg://u:p@127.0.0.1:1/x")
    assert args == {"connect_timeout": 10}


def test_connect_timeout_da_url_prevalece(monkeypatch):
    args = _connect_args(
        monkeypatch, "postgresql+psycopg://u:p@127.0.0.1:1/x?connect_timeout=3"
    )
    assert "connect_timeout" not in args
