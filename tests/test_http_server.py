from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from relaix.http_server import app, set_api_token
from relaix.repository import EventRepository, RuleExecutionRepository, SourceRepository


@pytest.fixture(autouse=True)
def _no_token():
    set_api_token(None)
    yield
    set_api_token(None)


@pytest.fixture
def client():
    return TestClient(app)


def test_version(client):
    resp = client.get("/version")
    assert resp.status_code == 200
    corpo = resp.json()
    assert "version" in corpo
    assert "commit" in corpo
    assert corpo["dependencias"] == {}


def _distribuicao_com(monkeypatch, direct_url_json):
    class _Dist:
        def read_text(self, nome):
            assert nome == "direct_url.json"
            return direct_url_json

    def _distribution(nome):
        assert nome == "relaix"
        return _Dist()

    monkeypatch.setattr("relaix.http_server.distribution", _distribution)


def test_read_commit_com_direct_url_do_git(monkeypatch):
    from relaix.http_server import _read_commit

    _distribuicao_com(
        monkeypatch,
        '{"url": "https://example.com/r.git", "vcs_info": {"vcs": "git", "commit_id": "abc123"}}',
    )
    assert _read_commit() == "abc123"


@pytest.mark.parametrize(
    "direct_url_json",
    [
        None,
        "",
        "nao e json",
        '{"url": "file:///x"}',
        '{"vcs_info": {"vcs": "git"}}',
        '{"vcs_info": {"commit_id": ""}}',
        '{"vcs_info": {"commit_id": 123}}',
        '{"vcs_info": {"commit_id": {"a": 1}}}',
    ],
    ids=[
        "sem arquivo", "vazio", "json invalido", "sem vcs_info", "sem commit_id",
        "commit_id vazio", "commit_id numero", "commit_id objeto",
    ],
)
def test_read_commit_ausente_vira_none(monkeypatch, direct_url_json):
    from relaix.http_server import _read_commit

    _distribuicao_com(monkeypatch, direct_url_json)
    assert _read_commit() is None


def test_read_commit_sem_distribuicao_instalada_vira_none(monkeypatch):
    from importlib.metadata import PackageNotFoundError

    from relaix.http_server import _read_commit

    def _levanta(nome):
        raise PackageNotFoundError(nome)

    monkeypatch.setattr("relaix.http_server.distribution", _levanta)
    assert _read_commit() is None


def test_version_devolve_o_commit_lido_na_subida(client, monkeypatch):
    monkeypatch.setattr("relaix.http_server._COMMIT", "abc123")
    assert client.get("/version").json()["commit"] == "abc123"
    monkeypatch.setattr("relaix.http_server._COMMIT", None)
    assert client.get("/version").json()["commit"] is None


def test_status_sem_nenhum_loop_rodado_ainda(client, monkeypatch, tmp_path):
    from relaix import status_paths
    monkeypatch.setattr(status_paths, "CAMINHO_EXECUTE", tmp_path / "execute.json")
    monkeypatch.setattr(status_paths, "CAMINHO_COLLECT", tmp_path / "collect.json")

    resp = client.get("/status")
    assert resp.status_code == 200
    corpo = resp.json()
    assert corpo["last_run_at"] is None
    assert isinstance(corpo["versao"], str) and corpo["versao"]


@pytest.mark.parametrize("conteudo", [b"[]", b"null", b'"x"', b'{"a": "\xc3'])
def test_status_arquivo_ilegivel_nao_da_500(client, monkeypatch, tmp_path, conteudo):
    from relaix import status_paths
    for nome in ("CAMINHO_EXECUTE", "CAMINHO_COLLECT"):
        caminho = tmp_path / f"{nome}.json"
        caminho.write_bytes(conteudo)
        monkeypatch.setattr(status_paths, nome, caminho)

    resp = client.get("/status")
    assert resp.status_code == 200
    assert resp.json()["last_run_at"] is None


_STATUS_COMPLETO = {"last_run_at": None, "last_run_ok": True, "last_error": None, "counters": {}}


@pytest.mark.parametrize(
    "estado",
    [
        {},
        {**_STATUS_COMPLETO, "last_run_at": 5},
        *({k: v for k, v in _STATUS_COMPLETO.items() if k != falta} for falta in _STATUS_COMPLETO),
        {**_STATUS_COMPLETO, "last_run_at": "ontem"},
        {**_STATUS_COMPLETO, "last_run_ok": "false"},
        {**_STATUS_COMPLETO, "last_run_ok": None},
        {**_STATUS_COMPLETO, "last_error": 5},
        {**_STATUS_COMPLETO, "counters": [1, 2]},
        {**_STATUS_COMPLETO, "counters": "abc"},
        {**_STATUS_COMPLETO, "counters": float("nan")},
        {**_STATUS_COMPLETO, "counters": {"x": [float("nan")]}},
        {**_STATUS_COMPLETO, "counters": {"x": float("-inf")}},
        {**_STATUS_COMPLETO, "last_error": "\ud800"},
    ],
    ids=[
        "vazio", "last_run_at numerico", *(f"sem {k}" for k in _STATUS_COMPLETO),
        "last_run_at nao ISO", "last_run_ok texto", "last_run_ok nulo", "last_error numerico",
        "counters lista", "counters texto", "counters NaN", "NaN dentro de counters",
        "Infinity em counters", "surrogate solto",
    ],
)
def test_status_execute_fora_do_formato_mantem_o_collect(client, monkeypatch, tmp_path, estado):
    from relaix.status_file import StatusFile
    from relaix import status_paths

    caminho_execute = tmp_path / "execute.json"
    caminho_collect = tmp_path / "collect.json"
    monkeypatch.setattr(status_paths, "CAMINHO_EXECUTE", caminho_execute)
    monkeypatch.setattr(status_paths, "CAMINHO_COLLECT", caminho_collect)

    caminho_execute.write_text(json.dumps(estado), encoding="utf-8")
    StatusFile(caminho_collect).registrar(ok=True, counters={"collected": 2})

    resp = client.get("/status")
    assert resp.status_code == 200
    corpo = resp.json()
    assert corpo["last_run_at"] is not None
    assert corpo["last_run_ok"] is True
    assert corpo["counters"] == {"collect": {"collected": 2}}


def test_status_execute_aninhado_demais_mantem_o_collect(client, monkeypatch, tmp_path):
    from relaix.status_file import StatusFile
    from relaix import status_paths

    caminho_execute = tmp_path / "execute.json"
    caminho_collect = tmp_path / "collect.json"
    monkeypatch.setattr(status_paths, "CAMINHO_EXECUTE", caminho_execute)
    monkeypatch.setattr(status_paths, "CAMINHO_COLLECT", caminho_collect)

    caminho_execute.write_text("[" * 100_000 + "]" * 100_000, encoding="utf-8")
    StatusFile(caminho_collect).registrar(ok=True, counters={"collected": 2})

    resp = client.get("/status")
    assert resp.status_code == 200
    assert resp.json()["counters"] == {"collect": {"collected": 2}}


def test_statusfile_ler_counters_aninhado_que_o_encoder_do_fastapi_nao_aguenta(tmp_path):
    # json.loads/dumps aceitam mais níveis que o jsonable_encoder do FastAPI; a janela "json aceita, encoder
    # estoura" é estreita e muda com a build e a pilha, então a varredura cobre ~900..1100 (ler() devolve None)
    from fastapi.encoders import jsonable_encoder
    from relaix.status_file import StatusFile

    caminho = tmp_path / "s.json"
    for niveis in range(900, 1100, 2):
        fundo = "[" * niveis + "]" * niveis
        caminho.write_text(
            '{"last_run_at": null, "last_run_ok": true, "last_error": null, "counters": {"a": ' + fundo + "}}",
            encoding="utf-8",
        )
        dados = StatusFile(caminho).ler()
        if dados is not None:  # o que ler() aceita tem que serializar na resposta
            try:
                jsonable_encoder(dados)
            except RecursionError:
                pytest.fail(f"ler() aceitou {niveis} níveis que o jsonable_encoder não serializa")


@pytest.mark.parametrize("niveis", [2000])
def test_status_counters_aninhado_mantem_o_collect(client, monkeypatch, tmp_path, niveis):
    from relaix.status_file import StatusFile
    from relaix import status_paths

    caminho_execute = tmp_path / "execute.json"
    caminho_collect = tmp_path / "collect.json"
    monkeypatch.setattr(status_paths, "CAMINHO_EXECUTE", caminho_execute)
    monkeypatch.setattr(status_paths, "CAMINHO_COLLECT", caminho_collect)

    fundo = "[" * niveis + "]" * niveis
    caminho_execute.write_text(
        '{"last_run_at": null, "last_run_ok": true, "last_error": null, "counters": {"a": ' + fundo + "}}",
        encoding="utf-8",
    )
    StatusFile(caminho_collect).registrar(ok=True, counters={"collected": 2})

    resp = client.get("/status")
    assert resp.status_code == 200
    assert resp.json()["counters"] == {"collect": {"collected": 2}}


def test_status_last_run_at_nulo_nao_da_500(client, monkeypatch, tmp_path):
    from relaix import status_paths
    for nome in ("CAMINHO_EXECUTE", "CAMINHO_COLLECT"):
        caminho = tmp_path / f"{nome}.json"
        caminho.write_text(json.dumps(_STATUS_COMPLETO), encoding="utf-8")
        monkeypatch.setattr(status_paths, nome, caminho)

    resp = client.get("/status")
    assert resp.status_code == 200
    assert resp.json()["last_run_at"] is None
    assert resp.json()["last_run_ok"] is True


@pytest.mark.parametrize("mais_recente", ["CAMINHO_EXECUTE", "CAMINHO_COLLECT"])
def test_status_last_run_at_e_o_mais_recente_dos_dois_loops(client, monkeypatch, tmp_path, mais_recente):
    from relaix import status_paths
    for nome in ("CAMINHO_EXECUTE", "CAMINHO_COLLECT"):
        caminho = tmp_path / f"{nome}.json"
        hora = "2026-12-04T15:00:00" if nome == mais_recente else "2026-12-04T09:00:00"
        caminho.write_text(json.dumps({**_STATUS_COMPLETO, "last_run_at": hora}), encoding="utf-8")
        monkeypatch.setattr(status_paths, nome, caminho)

    assert client.get("/status").json()["last_run_at"] == "2026-12-04T15:00:00"


def test_status_reporta_pior_dos_dois_loops(client, monkeypatch, tmp_path):
    from relaix.status_file import StatusFile
    from relaix import status_paths

    caminho_execute = tmp_path / "execute.json"
    caminho_collect = tmp_path / "collect.json"
    monkeypatch.setattr(status_paths, "CAMINHO_EXECUTE", caminho_execute)
    monkeypatch.setattr(status_paths, "CAMINHO_COLLECT", caminho_collect)

    StatusFile(caminho_execute).registrar(ok=True, counters={"dispatched": 3})
    StatusFile(caminho_collect).registrar(ok=False, erro="fonte X indisponível")

    resp = client.get("/status")
    corpo = resp.json()
    assert corpo["last_run_ok"] is False
    assert "collect" in corpo["last_error"]
    assert "fonte X indisponível" in corpo["last_error"]


def test_status_expoe_migracao_pendente():
    """Ecosystem audit 2026-09 item 6 — checked at startup via
    relaix.migracao_check (no conta_tools_shared — relaix is independent).
    Only asserts presence + accepted type (True/False/None) — the actual
    value depends on the packaged alembic state."""
    with TestClient(app) as ctx_client:
        resp = ctx_client.get("/status")
    corpo = resp.json()
    assert "migracao_pendente" in corpo
    assert corpo["migracao_pendente"] in (True, False, None)


def test_source_crud(client):
    resp = client.post(
        "/sources", json={"name": "Source A", "api_url": "https://example.com"}
    )
    assert resp.status_code == 200
    source = resp.json()
    assert source["name"] == "Source A"
    source_id = source["id"]

    resp = client.get(f"/sources/{source_id}")
    assert resp.status_code == 200

    resp = client.get("/sources")
    assert resp.status_code == 200
    assert any(s["id"] == source_id for s in resp.json())

    resp = client.patch(f"/sources/{source_id}", json={"active": False})
    assert resp.status_code == 200
    assert resp.json()["active"] is False

    resp = client.delete(f"/sources/{source_id}")
    assert resp.status_code == 204

    resp = client.get(f"/sources/{source_id}")
    assert resp.status_code == 404


def test_rule_crud_with_conditions(client):
    source = client.post(
        "/sources", json={"name": "Source A", "api_url": "https://example.com"}
    ).json()

    resp = client.post(
        "/rules",
        json={
            "name": "Rule A",
            "source_id": source["id"],
            "action_url": "https://internal/action",
            "conditions": [
                {"field_path": "message.name", "operator": "=", "value": "expected"}
            ],
        },
    )
    assert resp.status_code == 200
    rule = resp.json()
    assert len(rule["conditions"]) == 1
    rule_id = rule["id"]

    resp = client.get(f"/rules/{rule_id}")
    assert resp.status_code == 200
    assert resp.json()["conditions"][0]["field_path"] == "message.name"

    resp = client.put(
        f"/rules/{rule_id}/conditions",
        json=[{"field_path": "message.other", "operator": "contains", "value": "x"}],
    )
    assert resp.status_code == 200
    assert len(resp.json()) == 1

    resp = client.delete(f"/rules/{rule_id}")
    assert resp.status_code == 204


def test_rule_rejects_invalid_operator(client):
    source = client.post(
        "/sources", json={"name": "Source A", "api_url": "https://example.com"}
    ).json()
    resp = client.post(
        "/rules",
        json={
            "name": "Rule A",
            "source_id": source["id"],
            "action_url": "https://internal/action",
            "conditions": [
                {"field_path": "message.name", "operator": "??", "value": "x"}
            ],
        },
    )
    assert resp.status_code == 422


def test_events_and_polling_log_endpoints_are_empty_by_default(client):
    assert client.get("/events").json() == []
    assert client.get("/polling-log").json() == []


def test_events_status_filter(client):
    source = SourceRepository().create(name="S", api_url="https://example.com")
    pending = EventRepository().create(source.id, "ext-1", "{}")
    EventRepository().create(source.id, "ext-2", "{}")
    EventRepository().claim(pending.id)  # -> processing

    resp = client.get("/events", params={"status": "processing"})
    assert resp.status_code == 200
    assert [e["id"] for e in resp.json()] == [pending.id]


def test_reset_event(client):
    source = SourceRepository().create(name="S", api_url="https://example.com")
    event = EventRepository().create(source.id, "ext-1", "{}")

    resp = client.post(f"/events/{event.id}/reset")
    assert resp.status_code == 409  # not in processing yet

    EventRepository().claim(event.id)
    resp = client.post(f"/events/{event.id}/reset")
    assert resp.status_code == 200
    assert resp.json()["status"] == "pending"


def test_reset_rule_execution(client):
    source = SourceRepository().create(name="S", api_url="https://example.com")
    event = EventRepository().create(source.id, "ext-1", "{}")
    rule = client.post(
        "/rules",
        json={
            "name": "Rule",
            "source_id": source.id,
            "action_url": "https://internal/action",
        },
    ).json()
    execution = RuleExecutionRepository().create(event.id, rule["id"])

    resp = client.get("/rule-executions", params={"event_id": event.id})
    assert resp.status_code == 200
    assert len(resp.json()) == 1

    resp = client.post(f"/rule-executions/{execution.id}/reset")
    assert resp.status_code == 409  # still pending, not processing

    RuleExecutionRepository().claim(execution.id)
    resp = client.post(f"/rule-executions/{execution.id}/reset")
    assert resp.status_code == 200
    assert resp.json()["status"] == "pending"


def test_html_pages_are_served(client):
    for path in ("/", "/rules-ui", "/history-ui"):
        resp = client.get(path)
        assert resp.status_code == 200
        assert "text/html" in resp.headers["content-type"]


def test_auth_required_when_token_configured(client):
    set_api_token("secret")
    resp = client.get("/sources")
    assert resp.status_code == 401

    resp = client.get("/sources", headers={"Authorization": "Bearer secret"})
    assert resp.status_code == 200


def test_rule_dispatch_timeout_is_configurable_and_validated(client):
    source = client.post(
        "/sources", json={"name": "Source A", "api_url": "https://example.com"}
    ).json()
    base = {"name": "Rule A", "source_id": source["id"], "action_url": "https://internal/a"}

    created = client.post("/rules", json=base).json()
    assert created["dispatch_timeout_seconds"] == 30  # default

    custom = client.post(
        "/rules", json={**base, "dispatch_timeout_seconds": 600}
    ).json()
    assert custom["dispatch_timeout_seconds"] == 600

    url = f"/rules/{created['id']}"
    patched = client.patch(url, json={"dispatch_timeout_seconds": 900})
    assert patched.status_code == 200
    assert patched.json()["dispatch_timeout_seconds"] == 900

    for invalid in (0, 3601):
        body = {"dispatch_timeout_seconds": invalid}
        assert client.post("/rules", json={**base, **body}).status_code == 422
        assert client.patch(url, json=body).status_code == 422
