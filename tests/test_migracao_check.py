"""check_migracao_pendente with a real closed port (no connection mock)."""

from __future__ import annotations

import logging
import socket
import time

from relaix import db
from relaix.migracao_check import check_migracao_pendente


def _closed_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_banco_fora_do_ar_devolve_none_sem_critical(caplog):
    db.set_database_url(
        f"postgresql+psycopg://u:segredo@127.0.0.1:{_closed_port()}/x?connect_timeout=3"
    )
    t0 = time.monotonic()
    with caplog.at_level(logging.DEBUG):
        assert check_migracao_pendente() is None
    assert time.monotonic() - t0 < 10
    assert not [r for r in caplog.records if r.levelno >= logging.CRITICAL]
    assert "did not respond" in caplog.text
    assert "segredo" not in caplog.text


def test_banco_sem_alembic_version_continua_pendente(tmp_path):
    db.set_database_url(f"sqlite:///{tmp_path / 'vazio.db'}")
    assert check_migracao_pendente() is True
