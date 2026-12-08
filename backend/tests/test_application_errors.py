"""Historial general: API, interfaz, procesos de fondo y cargas sin datos sensibles."""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Annotated

import httpx
import pytest
from celery.exceptions import Retry
from fastapi import Depends, HTTPException
from sqlalchemy import func, select

from app.core.auth import AuthContext, require_scopes
from app.db.session import SessionFactory, engine
from app.models.application_errors import ApplicationError
from app.models.platform import DeadLetter, OutboxEvent
from app.models.tax_load_errors import TaxLoadError
from app.services import application_errors
from tests.test_billing_api import TENANT_A, TENANT_B, auth, token_for

CANARY = "PRIVATE_LOG_CANARY_" + "7" * 49


async def reader(client, tenant=TENANT_A):
    email = "a@iaerp.local" if tenant == TENANT_A else "b@iaerp.local"
    return await token_for(client, email, tenant, ["operations:read"])


async def reporter(client, tenant=TENANT_A):
    email = "a@iaerp.local" if tenant == TENANT_A else "b@iaerp.local"
    return await token_for(client, email, tenant, ["context:read"])


def report(event_id=None, **extra):
    return {
        "eventId": str(event_id or uuid.uuid4()),
        "source": "window.onerror",
        "kind": "TypeError",
        **extra,
    }


def api_error(*, tenant_id=TENANT_A, created_at=None, error_id=None, **extra):
    return ApplicationError(
        id=error_id or uuid.uuid4(),
        tenant_id=tenant_id,
        source="API",
        level="ERROR",
        code="API_UNEXPECTED",
        error_type="RuntimeError",
        correlation_id=uuid.uuid4(),
        created_at=created_at or datetime.now(UTC),
        **extra,
    )


@pytest.fixture
def probe_routes():
    from app.main import app

    original = list(app.router.routes)

    @app.get("/_qa/errors/protected/{document_id}")
    async def protected(
        document_id: str,
        context: Annotated[AuthContext, Depends(require_scopes("context:read"))],
        status: int = 409,
    ):
        if status >= 500:
            raise RuntimeError(CANARY)
        raise HTTPException(status, CANARY)

    @app.get("/_qa/errors/public/{document_id}")
    async def public(document_id: str, status: int = 404):
        if status >= 500:
            raise RuntimeError(CANARY)
        raise HTTPException(status, CANARY)

    added = app.router.routes[len(original) :]
    app.router.routes[:] = added + original
    yield app
    app.router.routes[:] = original


async def test_error_list_and_export_require_operations_read(client):
    denied = await reporter(client)
    for path in ("/api/v1/ops/errors", "/api/v1/ops/errors/export"):
        assert (await client.get(path)).status_code == 401
        assert (await client.get(path, headers=auth(denied))).status_code == 403


async def test_unified_history_filters_tenant_and_never_returns_raw_fields(client):
    now = datetime.now(UTC)
    api = api_error(created_at=now - timedelta(seconds=1))
    async with SessionFactory() as session, session.begin():
        session.add_all(
            [
                api,
                api_error(tenant_id=TENANT_B),
                api_error(tenant_id=None),
                TaxLoadError(
                    tenant_id=TENANT_A,
                    source="XML_RECOVERY",
                    stage="parse",
                    error_code="INVALID_XML",
                    message=CANARY,
                    error_type="HTTPException",
                    correlation_id=uuid.uuid4(),
                    http_status=422,
                    created_at=now - timedelta(seconds=2),
                ),
                DeadLetter(
                    tenant_id=TENANT_A,
                    source_type="OUTBOX",
                    source_id=uuid.uuid4(),
                    event_type=CANARY,
                    error=CANARY,
                    attempts=5,
                    status="OPEN",
                    payload={"tenant_id": str(TENANT_B), "token": CANARY, "stack": CANARY},
                    created_at=now - timedelta(seconds=3),
                ),
                DeadLetter(
                    tenant_id=TENANT_B,
                    source_type="OUTBOX",
                    source_id=uuid.uuid4(),
                    event_type="synthetic.other",
                    payload={},
                    error=CANARY,
                    attempts=5,
                    status="OPEN",
                ),
            ]
        )
    token = await reader(client)
    result = await client.get("/api/v1/ops/errors", headers=auth(token))
    assert result.status_code == 200, result.text
    body = result.json()
    assert len(body["items"]) == 3
    assert body["hasMore"] is False
    assert {row["source"] for row in body["items"]} == {"API", "IMPORT", "WORKER"}
    assert {row["code"] for row in body["items"]} == {
        "API_UNEXPECTED",
        "INVALID_XML",
        "WORKER_TERMINAL",
    }
    assert result.headers["Cache-Control"] == "no-store"
    assert CANARY not in result.text
    for row in body["items"]:
        assert "tenantId" not in row
        assert "payload" not in row
        assert "error" not in row
        assert "actorId" not in row
        assert (
            datetime.fromisoformat(row["occurredAt"].replace("Z", "+00:00")).utcoffset() is not None
        )
    for source in ("API", "IMPORT", "WORKER"):
        filtered = await client.get(
            "/api/v1/ops/errors", headers=auth(token), params={"source": source}
        )
        assert len(filtered.json()["items"]) == 1
        assert filtered.json()["items"][0]["source"] == source


async def test_history_date_range_and_stable_offset_pagination(client):
    now = datetime.now(UTC)
    ids = [uuid.UUID(int=n) for n in range(1, 4)]
    async with SessionFactory() as session, session.begin():
        session.add_all(
            [
                api_error(error_id=ids[0], created_at=now - timedelta(hours=2)),
                api_error(error_id=ids[1], created_at=now - timedelta(hours=1)),
                api_error(error_id=ids[2], created_at=now - timedelta(hours=1)),
            ]
        )
    token = await reader(client)
    first = await client.get("/api/v1/ops/errors", headers=auth(token), params={"limit": 1})
    second = await client.get(
        "/api/v1/ops/errors", headers=auth(token), params={"limit": 1, "offset": 1}
    )
    third = await client.get(
        "/api/v1/ops/errors", headers=auth(token), params={"limit": 1, "offset": 2}
    )
    assert first.json()["items"][0]["id"] == str(ids[2])
    assert second.json()["items"][0]["id"] == str(ids[1])
    assert third.json()["items"][0]["id"] == str(ids[0])
    assert first.json()["hasMore"] and second.json()["hasMore"]
    assert not third.json()["hasMore"]
    ranged = await client.get(
        "/api/v1/ops/errors",
        headers=auth(token),
        params={
            "since": (now - timedelta(minutes=90)).isoformat(),
            "until": (now - timedelta(minutes=30)).isoformat(),
        },
    )
    assert {row["id"] for row in ranged.json()["items"]} == {str(ids[1]), str(ids[2])}


@pytest.mark.parametrize(
    "params",
    [
        {"since": "2026-12-08T00:00:00"},
        {"until": "2026-12-08T00:00:00"},
        {"since": "2026-12-09T00:00:00Z", "until": "2026-12-08T00:00:00Z"},
        {"limit": 201},
        {"limit": 0},
        {"offset": -1},
        {"offset": 10001},
        {"source": "UNTRUSTED_SOURCE"},
    ],
)
async def test_history_rejects_unbounded_or_ambiguous_filters(client, params):
    token = await reader(client)
    response = await client.get("/api/v1/ops/errors", headers=auth(token), params=params)
    assert response.status_code == 422, response.text


async def test_export_caps_at_5000_and_reports_truncation(client):
    now = datetime.now(UTC)
    async with SessionFactory() as session, session.begin():
        session.add(api_error(created_at=now - timedelta(seconds=2)))
        session.add_all([api_error(created_at=now - timedelta(seconds=1)) for _ in range(5000)])
    token = await reader(client)
    response = await client.get("/api/v1/ops/errors/export", headers=auth(token))
    assert response.status_code == 200, response.text[:1000]
    body = response.json()
    assert body["schemaVersion"] == 1
    assert body["limit"] == 5000
    assert len(body["items"]) == 5000
    assert body["truncated"] is True
    assert response.headers["Cache-Control"] == "no-store"
    assert response.headers["Content-Disposition"] == 'attachment; filename="iaerp-errors.json"'
    exact = await client.get(
        "/api/v1/ops/errors/export",
        headers=auth(token),
        params={
            "since": (now - timedelta(milliseconds=1500)).isoformat(),
            "until": (now + timedelta(days=1)).isoformat(),
        },
    )
    assert len(exact.json()["items"]) == 5000
    assert exact.json()["truncated"] is False
    assert datetime.fromisoformat(exact.json()["to"].replace("Z", "+00:00")) <= datetime.now(UTC)


async def test_frontend_reports_need_context_permission_and_are_deduplicated_per_tenant(client):
    event_id = uuid.uuid4()
    read_only = await reader(client)
    assert (await client.post("/api/v1/ops/client-errors", json=report())).status_code == 401
    denied = await client.post("/api/v1/ops/client-errors", headers=auth(read_only), json=report())
    assert denied.status_code == 403
    for tenant in (TENANT_A, TENANT_B):
        token = await reporter(client, tenant)
        for _ in range(2):
            response = await client.post(
                "/api/v1/ops/client-errors", headers=auth(token), json=report(event_id)
            )
            assert response.status_code == 202, response.text
            assert response.json() == {"accepted": True}
    async with SessionFactory() as session:
        rows = list(
            await session.scalars(
                select(ApplicationError).where(ApplicationError.source == "FRONTEND")
            )
        )
    assert len(rows) == 2
    assert {row.tenant_id for row in rows} == {TENANT_A, TENANT_B}
    assert {row.client_event_id for row in rows} == {event_id}


@pytest.mark.parametrize(
    "extra",
    [
        {"message": CANARY},
        {"stack": CANARY},
        {"path": CANARY},
        {"query": CANARY},
        {"tenantId": str(TENANT_B)},
        {"source": CANARY},
        {"kind": CANARY},
        {"eventId": CANARY},
        {"correlationId": CANARY},
    ],
)
async def test_frontend_schema_rejects_free_text_and_invalid_identifiers(client, extra, caplog):
    token = await reporter(client)
    response = await client.post(
        "/api/v1/ops/client-errors", headers=auth(token), json=report(**extra)
    )
    assert response.status_code == 422, response.text
    async with SessionFactory() as session:
        count = await session.scalar(
            select(func.count())
            .select_from(ApplicationError)
            .where(ApplicationError.source == "FRONTEND")
        )
    assert count == 0
    async with SessionFactory() as session:
        assert await session.scalar(select(func.count()).select_from(ApplicationError)) == 0
    exported = await client.get("/api/v1/ops/errors/export", headers=auth(await reader(client)))
    assert CANARY not in exported.text + caplog.text


async def test_frontend_quota_rejects_new_event_but_accepts_duplicate(client):
    event_id = uuid.uuid4()
    async with SessionFactory() as session, session.begin():
        session.add_all(
            [
                ApplicationError(
                    tenant_id=TENANT_A,
                    client_event_id=event_id if n == 0 else uuid.uuid4(),
                    source="FRONTEND",
                    level="ERROR",
                    code="FRONTEND_ERROR",
                    error_type="TypeError",
                    correlation_id=uuid.uuid4(),
                    created_at=datetime.now(UTC),
                )
                for n in range(60)
            ]
        )
    token = await reporter(client)
    duplicate = await client.post(
        "/api/v1/ops/client-errors", headers=auth(token), json=report(event_id)
    )
    rejected = await client.post("/api/v1/ops/client-errors", headers=auth(token), json=report())
    assert duplicate.status_code == 202
    assert rejected.status_code == 429
    async with SessionFactory() as session:
        count = await session.scalar(
            select(func.count())
            .select_from(ApplicationError)
            .where(ApplicationError.source == "FRONTEND")
        )
    assert count == 60
    async with SessionFactory() as session:
        assert await session.scalar(select(func.count()).select_from(ApplicationError)) == 60


@pytest.mark.skipif(
    engine.dialect.name != "postgresql",
    reason="La cuota concurrente usa el lock de fila de PostgreSQL",
)
async def test_frontend_concurrent_quota_and_duplicate_are_serialized(client):
    async with SessionFactory() as session, session.begin():
        session.add_all(
            [
                ApplicationError(
                    tenant_id=TENANT_A,
                    client_event_id=uuid.uuid4(),
                    source="FRONTEND",
                    level="ERROR",
                    code="FRONTEND_ERROR",
                    error_type="TypeError",
                    correlation_id=uuid.uuid4(),
                    created_at=datetime.now(UTC),
                )
                for _ in range(59)
            ]
        )
    token = await reporter(client)
    responses = await asyncio.gather(
        *[
            client.post("/api/v1/ops/client-errors", headers=auth(token), json=report())
            for _ in range(2)
        ]
    )
    assert sorted(r.status_code for r in responses) == [202, 429]
    async with SessionFactory() as session:
        existing = await session.scalar(
            select(ApplicationError.client_event_id).where(ApplicationError.source == "FRONTEND")
        )
    replays = await asyncio.gather(
        *[
            client.post("/api/v1/ops/client-errors", headers=auth(token), json=report(existing))
            for _ in range(3)
        ]
    )
    assert [r.status_code for r in replays] == [202, 202, 202]


async def test_authenticated_http_failure_is_safe_and_has_route_template(
    client, probe_routes, caplog
):
    token = await reporter(client)
    correlation = str(uuid.uuid4())
    response = await client.get(
        f"/_qa/errors/protected/{CANARY}",
        headers={**auth(token), "X-Correlation-Id": correlation},
        params={"status": 409, "secret": CANARY},
    )
    assert response.status_code == 409
    errors = await client.get("/api/v1/ops/errors", headers=auth(await reader(client)))
    [item] = errors.json()["items"]
    assert (item["code"], item["statusCode"]) == ("HTTP_CONFLICT", 409)
    assert item["route"] == "/_qa/errors/protected/{document_id}"
    assert item["requestMethod"] == "GET"
    assert item["correlationId"] == correlation
    assert CANARY not in errors.text + caplog.text


async def test_anonymous_4xx_are_not_persisted(client, probe_routes):
    assert (await client.get(f"/_qa/errors/public/{CANARY}")).status_code == 404
    assert (await client.get(f"/_qa/errors/protected/{CANARY}")).status_code == 401
    async with SessionFactory() as session:
        assert await session.scalar(select(func.count()).select_from(ApplicationError)) == 0


async def test_unhandled_500_is_recorded_once_with_no_exception_text(client, probe_routes, caplog):
    token = await reporter(client)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=probe_routes, raise_app_exceptions=False),
        base_url="http://test",
    ) as browser:
        response = await browser.get(
            f"/_qa/errors/protected/{CANARY}",
            headers=auth(token),
            params={"status": 500, "secret": CANARY},
        )
    assert response.status_code == 500, response.text
    errors = await client.get("/api/v1/ops/errors", headers=auth(await reader(client)))
    [item] = errors.json()["items"]
    assert item["code"] == "API_UNEXPECTED"
    assert item["errorType"] == "RuntimeError"
    assert CANARY not in errors.text + caplog.text + response.text


async def test_anonymous_500_is_system_only(client, probe_routes, caplog):
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=probe_routes, raise_app_exceptions=False),
        base_url="http://test",
    ) as browser:
        response = await browser.get(f"/_qa/errors/public/{CANARY}", params={"status": 500})
    assert response.status_code == 500
    async with SessionFactory() as session:
        [row] = list(await session.scalars(select(ApplicationError)))
        assert row.tenant_id is None
    listed = await client.get("/api/v1/ops/errors", headers=auth(await reader(client)))
    assert listed.json()["items"] == []
    assert CANARY not in caplog.text + response.text


async def test_diagnostic_database_failure_cannot_mask_http_result(
    client, probe_routes, monkeypatch, caplog
):
    token = await reporter(client)

    def unavailable():
        raise RuntimeError(CANARY)

    monkeypatch.setattr(application_errors, "SessionFactory", unavailable)
    response = await client.get(
        f"/_qa/errors/protected/{CANARY}", headers=auth(token), params={"status": 409}
    )
    assert response.status_code == 409
    assert "HTTP_CONFLICT" in caplog.text
    assert CANARY not in caplog.text


async def test_worker_tenant_and_correlation_come_from_stored_event(client, caplog):
    correlation = str(uuid.uuid4())
    event = OutboxEvent(
        tenant_id=TENANT_A,
        event_type="synthetic.qa",
        aggregate_type="synthetic",
        aggregate_id="qa",
        payload={"tenant_id": str(TENANT_B), "message": CANARY},
        correlation_id=correlation,
        attempts=3,
        available_at=datetime.now(UTC),
    )
    async with SessionFactory() as session, session.begin():
        session.add(event)
        await session.flush()
        event_id = event.id
    await application_errors.capture_worker(event_id, RuntimeError(CANARY))
    a = await client.get("/api/v1/ops/errors", headers=auth(await reader(client)))
    b = await client.get("/api/v1/ops/errors", headers=auth(await reader(client, TENANT_B)))
    [item] = a.json()["items"]
    assert item["source"] == "WORKER"
    assert item["correlationId"] == correlation
    assert item["attempts"] == 3
    assert b.json()["items"] == []
    assert CANARY not in a.text + b.text + caplog.text


async def test_worker_unknown_event_is_system_only_and_database_failure_is_best_effort(
    client, monkeypatch, caplog
):
    await application_errors.capture_worker(uuid.uuid4(), RuntimeError(CANARY))
    async with SessionFactory() as session:
        [row] = list(await session.scalars(select(ApplicationError)))
        assert row.tenant_id is None

    def unavailable():
        raise RuntimeError(CANARY)

    monkeypatch.setattr(application_errors, "SessionFactory", unavailable)
    await application_errors.capture_worker(uuid.uuid4(), RuntimeError(CANARY))
    assert "WORKER_FAILED" in caplog.text
    assert CANARY not in caplog.text


@pytest.mark.parametrize("retry", [False, True])
def test_celery_signal_observes_original_exception_and_ignores_payload_tenant(monkeypatch, retry):
    from app.workers import tasks

    event_id = uuid.uuid4()
    original = RuntimeError(CANARY)
    captured = []

    async def no_op():
        pass

    def observe(resolved_id, exc):
        captured.append((resolved_id, exc))
        return no_op()

    monkeypatch.setattr(tasks.application_errors, "capture_worker", observe)
    monkeypatch.setattr(tasks, "_run", lambda coro: coro.close())
    arguments = {"event_id": str(event_id), "tenant_id": str(TENANT_B), "payload": CANARY}
    if retry:
        tasks._record_task_error(
            reason=Retry(exc=original), request=SimpleNamespace(kwargs=arguments)
        )
    else:
        tasks._record_task_error(exception=original, kwargs=arguments)
    assert captured == [(event_id, original)]
    assert arguments["payload"] == CANARY


async def test_broken_log_sink_does_not_prevent_database_diagnostic(monkeypatch):
    def unavailable(_entity):
        raise RuntimeError(CANARY)

    monkeypatch.setattr(application_errors, "_emit", unavailable)
    await application_errors.persist(
        tenant_id=TENANT_A,
        source="API",
        code="API_UNEXPECTED",
        exc=RuntimeError(CANARY),
    )
    async with SessionFactory() as session:
        [item] = list(await session.scalars(select(ApplicationError)))
        assert item.code == "API_UNEXPECTED"
        assert item.error_type == "RuntimeError"
        assert item.tenant_id == TENANT_A


def test_broken_tax_log_sink_never_interrupts_original_operation(monkeypatch):
    from app.services.tax import load_errors

    def unavailable(*args, **kwargs):
        raise RuntimeError(CANARY)

    monkeypatch.setattr(load_errors.logger, "warning", unavailable)
    load_errors.emit(
        cause=load_errors.Cause("INVALID_XML"),
        source="XML_RECOVERY",
        stage="parse",
        correlation_id=uuid.uuid4(),
        tenant_id=TENANT_A,
    )


def test_celery_signal_diagnostic_and_log_sink_failures_do_not_escape(monkeypatch):
    import logging

    from app.workers import tasks

    def unavailable(*args, **kwargs):
        raise RuntimeError(CANARY)

    def failed_runner(coro):
        coro.close()
        raise RuntimeError(CANARY)

    monkeypatch.setattr(tasks, "_run", failed_runner)
    monkeypatch.setattr(logging.getLogger(tasks.__name__), "warning", unavailable)
    tasks._record_task_error(exception=RuntimeError(CANARY), kwargs={"event_id": str(uuid.uuid4())})


async def test_preview_log_does_not_suppress_later_http_500(caplog):
    from starlette.requests import Request

    from app.core.error_context import ErrorContext, error_context
    from app.services.tax import load_errors

    correlation = uuid.uuid4()
    request = Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/qa/secret",
            "headers": [],
            "route": SimpleNamespace(path="/qa/{document_id}"),
        }
    )
    request.state.tenant_id = TENANT_A
    request.state.correlation_id = str(correlation)
    state = ErrorContext()
    token = error_context.set(state)
    try:
        load_errors.emit(
            cause=load_errors.Cause("INVALID_XML"),
            source="BULK_PREVIEW",
            stage="parse",
            correlation_id=correlation,
            tenant_id=TENANT_A,
        )
        assert state.captured is False
        await application_errors.capture_http(request, 500, RuntimeError(CANARY))
    finally:
        error_context.reset(token)
    async with SessionFactory() as session:
        [item] = list(await session.scalars(select(ApplicationError)))
        assert item.code == "API_UNEXPECTED"
        assert item.tenant_id == TENANT_A
        assert item.correlation_id == correlation
        assert item.route == "/qa/{document_id}"
    assert CANARY not in caplog.text


async def test_sentry_failure_preserves_json_500_and_correlation_header(
    client,
    probe_routes,
    monkeypatch,
    caplog,
):
    from app import main as app_main

    def unavailable(*args, **kwargs):
        raise RuntimeError(CANARY)

    monkeypatch.setattr(app_main, "capture_exception", unavailable)
    correlation = str(uuid.uuid4())
    token = await reporter(client)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=probe_routes, raise_app_exceptions=False),
        base_url="http://test",
    ) as browser:
        response = await browser.get(
            f"/_qa/errors/protected/{CANARY}",
            headers={**auth(token), "X-Correlation-Id": correlation},
            params={"status": 500},
        )
    assert response.status_code == 500
    assert response.json()["code"] == "internal_error"
    assert response.json()["correlationId"] == correlation
    assert response.headers["X-Correlation-Id"] == correlation
    assert "application/json" in response.headers["Content-Type"]
    assert CANARY not in response.text + caplog.text
