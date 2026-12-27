"""Document attachments for assets, loans and insurance policies: API/service tests."""

from __future__ import annotations

import re
import stat
from types import SimpleNamespace
from urllib.parse import unquote

import httpx
import pytest
from httpx import ASGITransport
from sqlalchemy import select, text
from sqlalchemy.dialects import postgresql

from wealthtracker import cli
from wealthtracker.auth.passwords import hash_password
from wealthtracker.config import Settings
from wealthtracker.main import app
from wealthtracker.models import EntityDocument, Household, User
from wealthtracker.services import entity_documents as document_service
from wealthtracker.services import export_import as transfer_service
from wealthtracker.services import insurance as insurance_service
from wealthtracker.services.insurance import _policy_lock_statement

PASSWORD = "WealthLedger#2026"
PDF_BYTES = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\n%%EOF\n"
PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"fake-png-payload" * 3
JPEG_BYTES = b"\xff\xd8\xff\xe0" + b"fake-jpeg-payload" * 3
WEBP_BYTES = b"RIFF" + (24).to_bytes(4, "little") + b"WEBP" + b"VP8 " + b"payload" * 2
TEXT_BYTES = b"Policy notes: renewed annually.\n"
UUID_DOCUMENT_NAME = re.compile(r"^[0-9a-f]{32}\.(pdf|jpg|png|webp|txt)$")

ENTITY_ROUTES = {
    "asset": "/api/v1/assets",
    "loan": "/api/v1/loans",
    "insurance_policy": "/api/v1/insurance-policies",
}


async def register(client: httpx.AsyncClient, email: str = "documents@example.com") -> dict:
    response = await client.post(
        "/api/v1/auth/register",
        json={
            "household_name": "Document Household",
            "name": "Asha",
            "email": email,
            "password": PASSWORD,
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


def csrf(client: httpx.AsyncClient) -> dict[str, str]:
    token = client.cookies.get("wt_csrf")
    assert token
    return {"X-CSRF-Token": token}


async def create_asset(client: httpx.AsyncClient, name: str = "Ring") -> dict:
    response = await client.post(
        "/api/v1/assets",
        json={"category": "jewellery", "name": name, "details": {"weight_gms": 5}},
        headers=csrf(client),
    )
    assert response.status_code == 200, response.text
    return response.json()


async def create_loan(client: httpx.AsyncClient, name: str = "Home loan") -> dict:
    response = await client.post(
        "/api/v1/loans",
        json={
            "name": name,
            "type": "personal",
            "principal_paise": 12_000_000,
            "annual_rate_pct": "10",
            "tenure_months": 12,
        },
        headers=csrf(client),
    )
    assert response.status_code == 200, response.text
    return response.json()


async def create_policy(client: httpx.AsyncClient, name: str = "Life cover") -> dict:
    response = await client.post(
        "/api/v1/insurance-policies",
        json={"name": name, "category": "life", "premium_paise": 500_000},
        headers=csrf(client),
    )
    assert response.status_code == 200, response.text
    return response.json()


async def upload_documents(
    client: httpx.AsyncClient,
    entity_type: str,
    entity_id: int,
    files: list[tuple[str, str, bytes]],
    *,
    headers: dict[str, str] | None = None,
):
    multipart = [("files", (name, data, content_type)) for name, content_type, data in files]
    request_headers = csrf(client) if headers is None else headers
    return await client.post(
        f"{ENTITY_ROUTES[entity_type]}/{entity_id}/documents",
        files=multipart,
        headers=request_headers,
    )


def _document_files(uploads_dir):
    docs_dir = uploads_dir / "documents"
    return sorted(docs_dir.iterdir()) if docs_dir.is_dir() else []


def _staging_dirs(uploads_dir):
    if not uploads_dir.is_dir():
        return []
    return sorted(path for path in uploads_dir.iterdir() if path.name.startswith(".upload-stage-"))


async def test_document_config_and_all_entities_upload_list_download_delete(
    client, session, tmp_path, monkeypatch
):
    uploads = tmp_path / "uploads"
    monkeypatch.setenv("WT_UPLOADS_DIR", str(uploads))
    await register(client)
    config = await client.get("/api/v1/documents/config")
    assert config.status_code == 200
    assert config.json() == {
        "upload_max_documents_per_entity": 10,
        "upload_max_document_bytes": 10 * 1024 * 1024,
        "upload_max_document_batch_bytes": 100 * 1024 * 1024,
    }
    monkeypatch.setenv("WT_UPLOAD_MAX_DOCUMENTS_PER_ENTITY", "3")
    monkeypatch.setenv("WT_UPLOAD_MAX_DOCUMENT_BYTES", "2048")
    monkeypatch.setenv("WT_UPLOAD_MAX_DOCUMENT_BATCH_BYTES", "4096")
    config = await client.get("/api/v1/documents/config")
    assert config.json() == {
        "upload_max_documents_per_entity": 3,
        "upload_max_document_bytes": 2048,
        "upload_max_document_batch_bytes": 4096,
    }
    monkeypatch.delenv("WT_UPLOAD_MAX_DOCUMENTS_PER_ENTITY")
    monkeypatch.delenv("WT_UPLOAD_MAX_DOCUMENT_BYTES")
    monkeypatch.delenv("WT_UPLOAD_MAX_DOCUMENT_BATCH_BYTES")

    asset = await create_asset(client)
    loan = await create_loan(client)
    policy = await create_policy(client)

    # Asset: PDF + plain text; all allowed binary image types are covered below.
    uploaded = await upload_documents(
        client,
        "asset",
        asset["id"],
        [
            ("sale deed.pdf", "application/pdf", PDF_BYTES),
            ("notes.txt", "text/plain; charset=utf-8", TEXT_BYTES),
        ],
    )
    assert uploaded.status_code == 200, uploaded.text
    rows = uploaded.json()
    assert len(rows) == 2
    assert [row["original_name"] for row in rows] == ["sale deed.pdf", "notes.txt"]
    assert [row["content_type"] for row in rows] == ["application/pdf", "text/plain"]
    assert [row["size_bytes"] for row in rows] == [len(PDF_BYTES), len(TEXT_BYTES)]
    assert all(row["uploaded_by"] is None for row in rows)
    assert all(
        row["url"]
        == f"/api/v1/assets/{asset['id']}/documents/{row['id']}/content"
        for row in rows
    )
    assert all("filename" not in row for row in rows)
    assert stat.S_IMODE(uploads.stat().st_mode) == 0o700
    docs_dir = uploads / "documents"
    assert stat.S_IMODE(docs_dir.stat().st_mode) == 0o700
    stored = _document_files(uploads)
    assert len(stored) == 2
    assert all(UUID_DOCUMENT_NAME.fullmatch(path.name) for path in stored)
    assert all(stat.S_IMODE(path.stat().st_mode) == 0o600 for path in stored)
    assert {path.read_bytes() for path in stored} == {PDF_BYTES, TEXT_BYTES}
    assert _staging_dirs(uploads) == []

    listed = await client.get(f"/api/v1/assets/{asset['id']}/documents")
    assert listed.status_code == 200
    assert [row["id"] for row in listed.json()] == [row["id"] for row in rows]

    downloaded = await client.get(rows[0]["url"])
    assert downloaded.status_code == 200
    assert downloaded.content == PDF_BYTES
    assert downloaded.headers["content-type"] == "application/pdf"
    assert downloaded.headers["x-content-type-options"] == "nosniff"
    assert "no-store" in downloaded.headers["cache-control"]
    assert downloaded.headers["content-disposition"].startswith("attachment")
    assert "sale%20deed.pdf" in downloaded.headers["content-disposition"]

    deleted = await client.delete(
        f"/api/v1/assets/{asset['id']}/documents/{rows[0]['id']}", headers=csrf(client)
    )
    assert deleted.status_code == 200, deleted.text
    assert deleted.json() == {"status": "removed"}
    assert len(_document_files(uploads)) == 1
    assert (await client.get(rows[0]["url"])).status_code == 404
    assert (
        await client.get(f"/api/v1/assets/{asset['id']}/documents")
    ).json()[0]["id"] == rows[1]["id"]

    # Archived assets remain readable/attachable; other categories work the same way.
    archived = await client.patch(
        f"/api/v1/assets/{asset['id']}", json={"status": "archived"}, headers=csrf(client)
    )
    assert archived.status_code == 200, archived.text
    archived_doc = await upload_documents(
        client, "asset", asset["id"], [("archived.png", "image/png", PNG_BYTES)]
    )
    assert archived_doc.status_code == 200, archived_doc.text

    loan_doc = await upload_documents(
        client,
        "loan",
        loan["id"],
        [
            ("loan.png", "image/png", PNG_BYTES),
            ("loan.jpg", "image/jpeg", JPEG_BYTES),
        ],
    )
    assert loan_doc.status_code == 200, loan_doc.text
    loan_row = loan_doc.json()[0]
    assert loan_row["url"] == (
        f"/api/v1/loans/{loan['id']}/documents/{loan_row['id']}/content"
    )
    served = await client.get(loan_row["url"])
    assert served.status_code == 200
    assert served.content == PNG_BYTES
    assert served.headers["content-disposition"].startswith("attachment")

    policy_doc = await upload_documents(
        client,
        "insurance_policy",
        policy["id"],
        [("cover.webp", "image/webp", WEBP_BYTES)],
    )
    assert policy_doc.status_code == 200, policy_doc.text
    policy_row = policy_doc.json()[0]
    assert policy_row["url"] == (
        f"/api/v1/insurance-policies/{policy['id']}/documents/"
        f"{policy_row['id']}/content"
    )
    policy_served = await client.get(policy_row["url"])
    assert policy_served.status_code == 200
    assert policy_served.content == WEBP_BYTES
    assert (
        await client.get(f"/api/v1/insurance-policies/{policy['id']}/documents")
    ).json()[0]["original_name"] == "cover.webp"

    # Activity audit events are household-scoped and record document actions.
    activity = (await client.get("/api/v1/activity?limit=100")).json()
    assert any(item["action"] == "document.uploaded" for item in activity)
    assert any(item["action"] == "document.removed" for item in activity)

    # Deleting a loan/policy removes its document rows and stored files; deleted entities 404.
    loan_db_row = await session.scalar(
        select(EntityDocument).where(EntityDocument.id == loan_row["id"])
    )
    assert loan_db_row is not None
    loan_file = uploads / "documents" / loan_db_row.filename
    assert loan_file.exists()
    loan_delete = await client.delete(f"/api/v1/loans/{loan['id']}", headers=csrf(client))
    assert loan_delete.status_code == 200, loan_delete.text
    assert not loan_file.exists()
    assert (
        await client.get(f"/api/v1/loans/{loan['id']}/documents")
    ).status_code == 404
    assert (
        await upload_documents(
            client, "loan", loan["id"], [("late.pdf", "application/pdf", PDF_BYTES)]
        )
    ).status_code == 404
    assert (await client.get(loan_row["url"])).status_code == 404

    policy_db_row = await session.scalar(
        select(EntityDocument).where(EntityDocument.id == policy_row["id"])
    )
    assert policy_db_row is not None
    policy_file = uploads / "documents" / policy_db_row.filename
    assert policy_file.exists()
    policy_delete = await client.delete(
        f"/api/v1/insurance-policies/{policy['id']}", headers=csrf(client)
    )
    assert policy_delete.status_code == 200, policy_delete.text
    assert not policy_file.exists()
    assert (
        await client.get(f"/api/v1/insurance-policies/{policy['id']}/documents")
    ).status_code == 404
    assert (await client.get(policy_row["url"])).status_code == 404
    remaining_rows = (
        (
            await session.execute(
                select(EntityDocument).where(
                    EntityDocument.loan_id == loan["id"]
                )
            )
        )
        .scalars()
        .all()
    )
    assert remaining_rows == []


async def test_document_validation_limits_sanitization_and_body_cap(
    client, tmp_path, monkeypatch
):
    uploads = tmp_path / "uploads"
    monkeypatch.setenv("WT_UPLOADS_DIR", str(uploads))
    await register(client)
    asset = await create_asset(client)

    invalid_cases = [
        (("bad.html", "text/html", b"<html>alert(1)</html>"), 415),
        (("bad.svg", "image/svg+xml", b"<svg onload=alert(1)>"), 415),
        (("bad.js", "application/javascript", b"alert(1)"), 415),
        (("bad.zip", "application/zip", b"PK\x03\x04payload"), 415),
        (("fake.pdf", "application/pdf", b"<html>not a pdf</html>"), 415),
        (("mismatch.pdf", "application/pdf", PNG_BYTES), 400),
        (("mismatch.txt", "text/plain", PNG_BYTES), 400),
        (("active.txt", "text/plain", b"<!doctype html><html></html>"), 415),
        (("leading-active.txt", "text/plain", b" \n\t<HTML></HTML>"), 415),
        (("svg.txt", "text/plain", b"  <svg xmlns='http://www.w3.org/2000/svg'>"), 415),
        (("null.txt", "text/plain", b"hello\x00world"), 415),
        (("del.txt", "text/plain", b"hello\x7fworld"), 415),
        (("c1.txt", "text/plain", b"hello\xc2\x80world"), 415),
        (("control.txt", "text/plain", b"hello\x01world"), 415),
        (("whitespace.txt", "text/plain", b" \t\r\n "), 415),
        (("bom.txt", "text/plain", b"\xef\xbb\xbf"), 415),
        (("invalid.txt", "text/plain", b"\xff\xfe\x00bad"), 415),
        (("split-active.txt", "text/plain", b" " * 65536 + b"<!doctype html>"), 415),
        (("late-null.txt", "text/plain", b"a" * 70000 + b"\x00"), 415),
        (("empty.txt", "text/plain", b""), 400),
        (("mismatch.png", "image/jpeg", PNG_BYTES), 400),
    ]
    for (filename, content_type, data), status in invalid_cases:
        response = await upload_documents(
            client, "asset", asset["id"], [(filename, content_type, data)]
        )
        assert response.status_code == status, (filename, response.status_code, response.text)
    assert _document_files(uploads) == []

    # Safe original filename: paths, quotes, backslashes and controls are stripped.
    sanitized = await upload_documents(
        client,
        "asset",
        asset["id"],
        [('../../evil\r\n"x".pdf', "application/pdf", PDF_BYTES)],
    )
    assert sanitized.status_code == 200, sanitized.text
    assert sanitized.json()[0]["original_name"] == "evilx.pdf"
    served = await client.get(sanitized.json()[0]["url"])
    assert "\r" not in served.headers["content-disposition"]
    assert "\n" not in served.headers["content-disposition"]
    assert "evilx.pdf" in served.headers["content-disposition"]

    # Per-file limit and atomic batch validation (no file written on failure).
    monkeypatch.setenv("WT_UPLOAD_MAX_DOCUMENT_BYTES", "1024")
    too_big = await upload_documents(
        client,
        "asset",
        asset["id"],
        [("big.pdf", "application/pdf", b"%PDF-" + b"x" * 2000)],
    )
    assert too_big.status_code == 413
    batch_fail = await upload_documents(
        client,
        "asset",
        asset["id"],
        [
            ("ok.pdf", "application/pdf", PDF_BYTES),
            ("bad.html", "text/html", b"<html></html>"),
        ],
    )
    assert batch_fail.status_code == 415
    assert len(_document_files(uploads)) == 1
    assert _staging_dirs(uploads) == []
    monkeypatch.setenv("WT_UPLOAD_MAX_DOCUMENT_BATCH_BYTES", "1024")
    over_batch = await upload_documents(
        client,
        "asset",
        asset["id"],
        [
            ("part1.pdf", "application/pdf", b"%PDF-" + b"x" * 690),
            ("part2.pdf", "application/pdf", b"%PDF-" + b"x" * 690),
        ],
    )
    assert over_batch.status_code == 413
    assert "one upload must total" in over_batch.json()["detail"]
    assert len(_document_files(uploads)) == 1
    assert _staging_dirs(uploads) == []
    monkeypatch.delenv("WT_UPLOAD_MAX_DOCUMENT_BATCH_BYTES")
    monkeypatch.delenv("WT_UPLOAD_MAX_DOCUMENT_BYTES")

    # Count limit: preflight and batch are atomic, existing docs remain.
    asset_two = await create_asset(client, "Second ring")
    monkeypatch.setenv("WT_UPLOAD_MAX_DOCUMENTS_PER_ENTITY", "2")
    two = await upload_documents(
        client,
        "asset",
        asset_two["id"],
        [
            ("one.pdf", "application/pdf", PDF_BYTES),
            ("two.txt", "text/plain", TEXT_BYTES),
        ],
    )
    assert two.status_code == 200, two.text
    third = await upload_documents(
        client, "asset", asset_two["id"], [("three.pdf", "application/pdf", PDF_BYTES)]
    )
    assert third.status_code == 400
    assert "up to 2 documents" in third.json()["detail"]
    full = await client.post(
        f"/api/v1/assets/{asset_two['id']}/documents", headers=csrf(client)
    )
    assert full.status_code == 400
    assert "up to 2 documents" in full.json()["detail"]
    assert len(_document_files(uploads)) == 3
    monkeypatch.delenv("WT_UPLOAD_MAX_DOCUMENTS_PER_ENTITY")

    # Request-body cap: declared Content-Length and streamed chunked bodies -> 413.
    asset_three = await create_asset(client, "Cap ring")
    monkeypatch.setenv("WT_UPLOAD_MAX_DOCUMENTS_PER_ENTITY", "1")
    monkeypatch.setenv("WT_UPLOAD_MAX_DOCUMENT_BYTES", "1024")
    oversized = b"%PDF-" + b"x" * (1024 * 1024 + 10_000)
    declared = await upload_documents(
        client, "asset", asset_three["id"], [("huge.pdf", "application/pdf", oversized)]
    )
    assert declared.status_code == 413
    assert len(_document_files(uploads)) == 3

    async def chunks():
        for _ in range(40):
            yield b"x" * (64 * 1024)

    streamed = await client.post(
        f"/api/v1/assets/{asset_three['id']}/documents",
        content=chunks(),
        headers={
            **csrf(client),
            "Content-Type": "multipart/form-data; boundary=streamed",
        },
    )
    assert streamed.status_code == 413
    assert len(_document_files(uploads)) == 3

async def test_document_auth_csrf_tenant_cross_entity_and_bearer(
    client, session, tmp_path, monkeypatch
):
    uploads = tmp_path / "uploads"
    monkeypatch.setenv("WT_UPLOADS_DIR", str(uploads))
    await register(client)
    asset = await create_asset(client)
    loan = await create_loan(client)

    uploaded = await upload_documents(
        client, "asset", asset["id"], [("deed.pdf", "application/pdf", PDF_BYTES)]
    )
    assert uploaded.status_code == 200, uploaded.text
    document = uploaded.json()[0]

    # Cookie writes require CSRF; anonymous requests are rejected.
    no_csrf = await upload_documents(
        client,
        "asset",
        asset["id"],
        [("x.pdf", "application/pdf", PDF_BYTES)],
        headers={},
    )
    assert no_csrf.status_code == 403
    no_csrf_delete = await client.delete(
        f"/api/v1/assets/{asset['id']}/documents/{document['id']}", headers={}
    )
    assert no_csrf_delete.status_code == 403
    anonymous = httpx.AsyncClient(transport=ASGITransport(app=app), base_url="http://test")
    async with anonymous:
        assert (await anonymous.get("/api/v1/documents/config")).status_code == 401
        assert (
            await anonymous.get(f"/api/v1/assets/{asset['id']}/documents")
        ).status_code == 401
        assert (await anonymous.get(document["url"])).status_code == 401
        assert (
            await anonymous.delete(
                f"/api/v1/assets/{asset['id']}/documents/{document['id']}"
            )
        ).status_code == 401

    # Cross-entity document IDs return 404 (upload to loan is separate).
    assert (
        await client.get(
            f"/api/v1/loans/{loan['id']}/documents/{document['id']}/content"
        )
    ).status_code == 404
    assert (
        await client.delete(
            f"/api/v1/loans/{loan['id']}/documents/{document['id']}",
            headers=csrf(client),
        )
    ).status_code == 404
    assert (
        await upload_documents(
            client, "loan", loan["id"], [("loan.png", "image/png", PNG_BYTES)]
        )
    ).status_code == 200

    # Another household cannot list/upload/download/delete these documents.
    other_household = Household(name="Other household")
    session.add(other_household)
    await session.flush()
    session.add(
        User(
            household_id=other_household.id,
            email="other-docs@example.com",
            name="Other",
            password_hash=hash_password(PASSWORD),
            role="owner",
        )
    )
    await session.commit()
    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as other:
        login = await other.post(
            "/api/v1/auth/login",
            json={"email": "other-docs@example.com", "password": PASSWORD},
        )
        assert login.status_code == 200, login.text
        assert (
            await other.get(f"/api/v1/assets/{asset['id']}/documents")
        ).status_code == 404
        assert (await other.get(document["url"])).status_code == 404
        assert (
            await upload_documents(
                other, "asset", asset["id"], [("x.pdf", "application/pdf", PDF_BYTES)]
            )
        ).status_code == 404
        assert (
            await other.delete(
                f"/api/v1/assets/{asset['id']}/documents/{document['id']}",
                headers=csrf(other),
            )
        ).status_code == 404

    read_token = (
        await client.post(
            "/api/v1/agent-tokens",
            json={"name": "Reader", "scopes": ["wealth:read"]},
            headers=csrf(client),
        )
    ).json()["token"]
    write_token = (
        await client.post(
            "/api/v1/agent-tokens",
            json={"name": "Writer", "scopes": ["wealth:read", "wealth:write"]},
            headers=csrf(client),
        )
    ).json()["token"]
    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as agent:
        auth_read = {"Authorization": f"Bearer {read_token}"}
        auth_write = {"Authorization": f"Bearer {write_token}"}
        assert (await agent.get("/api/v1/documents/config", headers=auth_read)).status_code == 200
        assert (
            await agent.get(f"/api/v1/assets/{asset['id']}/documents", headers=auth_read)
        ).status_code == 200
        assert (await agent.get(document["url"], headers=auth_read)).status_code == 200
        assert (
            await upload_documents(
                agent, "asset", asset["id"], [("x.pdf", "application/pdf", PDF_BYTES)],
                headers=auth_read,
            )
        ).status_code == 403
        assert (
            await agent.delete(
                f"/api/v1/assets/{asset['id']}/documents/{document['id']}",
                headers=auth_read,
            )
        ).status_code == 403
        allowed = await upload_documents(
            agent,
            "asset",
            asset["id"],
            [("agent.pdf", "application/pdf", PDF_BYTES)],
            headers=auth_write,
        )
        assert allowed.status_code == 200, allowed.text
        agent_doc = allowed.json()[0]
        assert agent_doc["uploaded_by"] == "Writer"
        removed = await agent.delete(
            f"/api/v1/assets/{asset['id']}/documents/{agent_doc['id']}",
            headers=auth_write,
        )
        assert removed.status_code == 200, removed.text
        assert (
            await agent.get(agent_doc["url"], headers=auth_read)
        ).status_code == 404

    activity = (await client.get("/api/v1/activity?limit=100")).json()
    agent_events = [
        item
        for item in activity
        if item["action"] == "document.uploaded" and item["source"] == "agent"
    ]
    assert agent_events
    assert agent_events[0]["actor"] == "Writer"


async def test_document_malformed_db_filename_missing_file_and_cleanup(
    client, session, tmp_path, monkeypatch
):
    uploads = tmp_path / "uploads"
    monkeypatch.setenv("WT_UPLOADS_DIR", str(uploads))
    await register(client)
    asset = await create_asset(client)
    uploaded = await upload_documents(
        client, "asset", asset["id"], [("deed.pdf", "application/pdf", PDF_BYTES)]
    )
    assert uploaded.status_code == 200, uploaded.text
    document = uploaded.json()[0]
    row = await session.scalar(
        select(EntityDocument).where(EntityDocument.id == document["id"])
    )
    assert row is not None
    original_path = uploads / "documents" / row.filename
    assert original_path.exists()

    row.filename = "../escaped.pdf"
    await session.commit()
    assert (await client.get(document["url"])).status_code == 404
    deleted = await client.delete(
        f"/api/v1/assets/{asset['id']}/documents/{document['id']}", headers=csrf(client)
    )
    assert deleted.status_code == 200
    assert original_path.exists()  # corrupt DB filename cannot unlink unexpectedly
    session.expire_all()

    # Missing file returns 404 on download; delete still removes metadata.
    second = await upload_documents(
        client, "asset", asset["id"], [("missing.png", "image/png", PNG_BYTES)]
    )
    assert second.status_code == 200
    second_row = second.json()[0]
    row_two = await session.scalar(
        select(EntityDocument).where(EntityDocument.id == second_row["id"])
    )
    assert row_two is not None
    (uploads / "documents" / row_two.filename).unlink()
    assert (await client.get(second_row["url"])).status_code == 404
    assert (
        await client.delete(
            f"/api/v1/assets/{asset['id']}/documents/{second_row['id']}",
            headers=csrf(client),
        )
    ).status_code == 200

    # Orphan cleanup only deletes app-named document files with no metadata row.
    keep_doc = await upload_documents(
        client, "asset", asset["id"], [("keep.pdf", "application/pdf", PDF_BYTES)]
    )
    assert keep_doc.status_code == 200
    docs_dir = uploads / "documents"
    orphan = docs_dir / ("a" * 32 + ".pdf")
    orphan.write_bytes(PDF_BYTES)
    unknown = docs_dir / "notes.txt"
    unknown.write_text("keep me")
    image = uploads / ("b" * 32 + ".png")
    image.write_bytes(PNG_BYTES)
    removed = await document_service.cleanup_orphan_document_files(
        session, uploads_dir=uploads
    )
    # Includes original_path left orphaned by the corrupt-filename row.
    assert removed == 2
    assert not orphan.exists()
    assert not original_path.exists()
    assert unknown.exists()
    assert image.exists()
    assert all(
        (docs_dir / path.name).exists()
        for path in docs_dir.iterdir()
        if UUID_DOCUMENT_NAME.fullmatch(path.name) and path.name != orphan.name
    )


async def test_document_upload_rolls_back_files_on_failure(
    client, session, tmp_path, monkeypatch
):
    uploads = tmp_path / "uploads"
    monkeypatch.setenv("WT_UPLOADS_DIR", str(uploads))
    await register(client)
    asset = await create_asset(client)

    async def fail_activity(*args, **kwargs):
        raise RuntimeError("audit write failed")

    monkeypatch.setattr(document_service, "record_activity", fail_activity)
    with pytest.raises(RuntimeError, match="audit write failed"):
        await document_service.upload_entity_documents(
            session,
            "asset",
            asset["id"],
            1,
            [("rollback.pdf", "application/pdf", PDF_BYTES)],
            uploads_dir=uploads,
            max_documents=10,
            max_bytes=1024 * 1024,
        )
    assert _document_files(uploads) == []
    assert _staging_dirs(uploads) == []
    rows = (await session.execute(select(EntityDocument))).scalars().all()
    assert rows == []


async def test_document_export_import_metadata_skip_and_replace_cleanup(
    client, session, tmp_path, monkeypatch
):
    uploads = tmp_path / "uploads"
    monkeypatch.setenv("WT_UPLOADS_DIR", str(uploads))
    await register(client)
    asset = await create_asset(client, "Exported ring")
    loan = await create_loan(client, "Exported loan")
    policy = await create_policy(client, "Exported policy")
    for entity_type, entity, name, content_type, data in [
        ("asset", asset, "deed.pdf", "application/pdf", PDF_BYTES),
        ("loan", loan, "statement.txt", "text/plain", TEXT_BYTES),
        ("insurance_policy", policy, "cover.png", "image/png", PNG_BYTES),
    ]:
        response = await upload_documents(
            client, entity_type, entity["id"], [(name, content_type, data)]
        )
        assert response.status_code == 200, response.text
    assert len(_document_files(uploads)) == 3

    backup = (await client.get("/api/v1/export")).json()
    exported_asset = next(item for item in backup["assets"] if item["name"] == "Exported ring")
    exported_loan = next(item for item in backup["loans"] if item["name"] == "Exported loan")
    exported_policy = next(
        item for item in backup["insurance_policies"] if item["name"] == "Exported policy"
    )
    exported_docs = [
        exported_asset["documents"][0],
        exported_loan["documents"][0],
        exported_policy["documents"][0],
    ]
    assert [doc["original_name"] for doc in exported_docs] == [
        "deed.pdf",
        "statement.txt",
        "cover.png",
    ]
    for doc in exported_docs:
        assert {"original_name", "content_type", "size_bytes", "uploaded_by", "created_at"} <= set(doc)
        assert "filename" not in doc
        assert "data" not in doc
        assert "content" not in doc

    # Invalid document metadata in a backup is rejected before writes.
    invalid = {**backup}
    invalid["assets"] = [dict(backup["assets"][0])]
    invalid["assets"][0]["documents"] = [
        {**exported_asset["documents"][0], "content_type": "text/html"}
    ]
    rejected = await client.post(
        "/api/v1/import?mode=merge", json=invalid, headers=csrf(client)
    )
    assert rejected.status_code == 400, rejected.text
    assert "unsupported document content type" in rejected.json()["detail"]
    assert len(_document_files(uploads)) == 3

    # Merge leaves existing docs untouched and skips imported metadata (no binaries).
    merged = await client.post(
        "/api/v1/import?mode=merge", json=backup, headers=csrf(client)
    )
    assert merged.status_code == 200, merged.text
    assert merged.json()["skipped"]["entity_documents"] == 3
    assert len(_document_files(uploads)) == 3
    assert len((await session.execute(select(EntityDocument))).scalars().all()) == 3
    assets = (await client.get("/api/v1/assets?category=jewellery")).json()
    copy = next(item for item in assets if item["id"] != asset["id"])
    assert (await client.get(f"/api/v1/assets/{copy['id']}/documents")).json() == []

    # Replace removes old document rows/files; imported metadata is skipped.
    replaced = await client.post(
        "/api/v1/import?mode=replace&confirm=replace", json=backup, headers=csrf(client)
    )
    assert replaced.status_code == 200, replaced.text
    assert replaced.json()["skipped"]["entity_documents"] == 3
    assert _document_files(uploads) == []
    rows = (await session.execute(select(EntityDocument))).scalars().all()
    assert rows == []


def test_document_settings_bounds_and_cli_cleanup(tmp_path, monkeypatch):
    for env_name, value in [
        ("upload_max_documents_per_entity", 0),
        ("upload_max_documents_per_entity", 101),
        ("upload_max_document_bytes", 1023),
        ("upload_max_document_bytes", 100 * 1024 * 1024 + 1),
        ("upload_max_document_batch_bytes", 1023),
        ("upload_max_document_batch_bytes", 256 * 1024 * 1024 + 1),
    ]:
        with pytest.raises(ValueError):
            Settings(_env_file=None, **{env_name: value})

    db_path = tmp_path / "cli-docs.db"
    uploads = tmp_path / "cli-uploads"
    docs = uploads / "documents"
    docs.mkdir(parents=True)
    orphan_image = uploads / ("a" * 32 + ".png")
    orphan_image.write_bytes(PNG_BYTES)
    orphan_doc = docs / ("b" * 32 + ".pdf")
    orphan_doc.write_bytes(PDF_BYTES)
    keep_doc = docs / "keep.txt"
    keep_doc.write_text("keep")
    monkeypatch.setenv("WT_DATABASE_URL", f"sqlite+aiosqlite:///{db_path}")
    monkeypatch.setenv("WT_UPLOADS_DIR", str(uploads))
    assert cli.main(["migrate"]) == 0
    assert cli.main(["cleanup-uploads"]) == 0
    assert not orphan_image.exists()
    assert not orphan_doc.exists()
    assert keep_doc.exists()


async def test_document_download_missing_content_headers_and_body_cap_streamed(
    client, tmp_path, monkeypatch
):
    uploads = tmp_path / "uploads"
    monkeypatch.setenv("WT_UPLOADS_DIR", str(uploads))
    await register(client)
    asset = await create_asset(client)
    uploaded = await upload_documents(
        client, "asset", asset["id"], [("x.txt", "text/plain", TEXT_BYTES)]
    )
    assert uploaded.status_code == 200
    doc = uploaded.json()[0]
    response = await client.get(doc["url"])
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/plain")
    assert response.headers["content-disposition"].startswith("attachment")
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["cache-control"] == "no-store"

    monkeypatch.setenv("WT_UPLOAD_MAX_DOCUMENTS_PER_ENTITY", "1")
    monkeypatch.setenv("WT_UPLOAD_MAX_DOCUMENT_BYTES", "1024")
    second = await create_asset(client, "Cap stream")

    async def chunks():
        for _ in range(40):
            yield b"x" * (64 * 1024)

    streamed = await client.post(
        f"/api/v1/assets/{second['id']}/documents",
        content=chunks(),
        headers={**csrf(client), "Content-Type": "multipart/form-data; boundary=streamed"},
    )
    assert streamed.status_code == 413


async def test_document_malformed_multipart_limits_and_atomic_cleanup(
    client, tmp_path, monkeypatch
):
    uploads = tmp_path / "uploads"
    monkeypatch.setenv("WT_UPLOADS_DIR", str(uploads))
    await register(client)
    asset = await create_asset(client)

    malformed = await client.post(
        f"/api/v1/assets/{asset['id']}/documents",
        content=b"not-a-multipart-body",
        headers={
            **csrf(client),
            "Content-Type": "multipart/form-data; boundary=broken",
        },
    )
    assert malformed.status_code == 400
    assert "multipart" in malformed.json()["detail"].lower()
    assert _staging_dirs(uploads) == []

    monkeypatch.setenv("WT_UPLOAD_MAX_DOCUMENTS_PER_ENTITY", "1")
    too_many = await upload_documents(
        client,
        "asset",
        asset["id"],
        [
            ("one.pdf", "application/pdf", PDF_BYTES),
            ("two.pdf", "application/pdf", PDF_BYTES),
        ],
    )
    assert too_many.status_code == 400
    assert "too many" in too_many.json()["detail"].lower()
    assert _document_files(uploads) == []
    assert _staging_dirs(uploads) == []
    monkeypatch.delenv("WT_UPLOAD_MAX_DOCUMENTS_PER_ENTITY")

    too_many_fields = await client.post(
        f"/api/v1/assets/{asset['id']}/documents",
        data={"a": "1", "b": "2", "c": "3", "d": "4", "e": "5"},
        files={"files": ("one.pdf", PDF_BYTES, "application/pdf")},
        headers=csrf(client),
    )
    assert too_many_fields.status_code == 400
    assert "too many" in too_many_fields.json()["detail"].lower()
    assert _document_files(uploads) == []
    assert _staging_dirs(uploads) == []


async def test_document_sold_asset_closed_loan_non_ascii_and_corrupt_download(
    client, session, tmp_path, monkeypatch
):
    uploads = tmp_path / "uploads"
    monkeypatch.setenv("WT_UPLOADS_DIR", str(uploads))
    await register(client)

    asset_resp = await client.post(
        "/api/v1/assets",
        json={
            "category": "other",
            "name": "Sold holding",
            "invested_paise": 1000,
            "current_value_paise": 1000,
        },
        headers=csrf(client),
    )
    assert asset_resp.status_code == 200, asset_resp.text
    sold_asset = asset_resp.json()
    sold = await client.post(
        f"/api/v1/assets/{sold_asset['id']}/disposals",
        json={"proceeds_paise": 1200},
        headers=csrf(client),
    )
    assert sold.status_code == 200, sold.text
    assert (await client.get(f"/api/v1/assets/{sold_asset['id']}")).json()["status"] == "sold"

    non_ascii_name = "naïve-document.pdf"
    uploaded = await upload_documents(
        client,
        "asset",
        sold_asset["id"],
        [(non_ascii_name, "application/pdf", PDF_BYTES)],
    )
    assert uploaded.status_code == 200, uploaded.text
    inserted = uploaded.json()[0]
    assert inserted["original_name"] == non_ascii_name
    served = await client.get(inserted["url"])
    assert served.status_code == 200
    disposition = served.headers["content-disposition"]
    assert disposition.startswith("attachment")
    assert "filename*=utf-8''" in disposition
    encoded = disposition.split("filename*=utf-8''", 1)[1]
    assert unquote(encoded) == non_ascii_name
    assert (
        await client.get(f"/api/v1/assets/{sold_asset['id']}/documents")
    ).json()[0]["original_name"] == non_ascii_name

    closed_loan = await create_loan(client, "Closed docs loan")
    close = await client.post(
        f"/api/v1/loans/{closed_loan['id']}/close", json={}, headers=csrf(client)
    )
    assert close.status_code == 200, close.text
    assert close.json()["status"] == "closed"
    closed_upload = await upload_documents(
        client, "loan", closed_loan["id"], [("closed.pdf", "application/pdf", PDF_BYTES)]
    )
    assert closed_upload.status_code == 200, closed_upload.text
    assert (
        await client.get(f"/api/v1/loans/{closed_loan['id']}/documents")
    ).json()[0]["original_name"] == "closed.pdf"

    # Corrupt stored content_type (CHECK bypassed on this connection) is never served.
    asset = await create_asset(client, "Corrupt metadata")
    corrupt_upload = await upload_documents(
        client, "asset", asset["id"], [("corrupt.pdf", "application/pdf", PDF_BYTES)]
    )
    assert corrupt_upload.status_code == 200
    corrupt_doc = corrupt_upload.json()[0]
    await session.execute(text("PRAGMA ignore_check_constraints = ON"))
    row = await session.scalar(
        select(EntityDocument).where(EntityDocument.id == corrupt_doc["id"])
    )
    assert row is not None
    row.content_type = "text/html"
    await session.commit()
    await session.execute(text("PRAGMA ignore_check_constraints = OFF"))
    assert (await client.get(corrupt_doc["url"])).status_code == 404
    assert (
        await client.delete(
            f"/api/v1/assets/{asset['id']}/documents/{corrupt_doc['id']}",
            headers=csrf(client),
        )
    ).status_code == 200


def test_policy_delete_lock_statement_compiles_for_postgres():
    sql = str(_policy_lock_statement(1, 2).compile(dialect=postgresql.dialect()))
    assert "FROM insurance_policies" in sql
    assert "insurance_policies.household_id" in sql
    assert "FOR UPDATE" in sql


async def test_failed_policy_delete_and_replace_import_preserve_files(
    client, session, tmp_path, monkeypatch
):
    uploads = tmp_path / "uploads"
    monkeypatch.setenv("WT_UPLOADS_DIR", str(uploads))
    await register(client)
    asset = await create_asset(client, "Keep ring")
    policy = await create_policy(client, "Keep policy")
    for entity_type, entity, name in [
        ("asset", asset, "asset.pdf"),
        ("insurance_policy", policy, "policy.pdf"),
    ]:
        response = await upload_documents(
            client, entity_type, entity["id"], [(name, "application/pdf", PDF_BYTES)]
        )
        assert response.status_code == 200, response.text
    files = _document_files(uploads)
    assert len(files) == 2
    file_bytes = {path.name: path.read_bytes() for path in files}

    async def fail_activity(*args, **kwargs):
        raise RuntimeError("audit failed")

    original_insurance_record_activity = insurance_service.record_activity
    monkeypatch.setattr(insurance_service, "record_activity", fail_activity)
    with pytest.raises(RuntimeError, match="audit failed"):
        await insurance_service.remove_policy(
            session, policy["id"], 1, uploads_dir=uploads
        )
    await session.rollback()
    assert (await client.get(f"/api/v1/insurance-policies/{policy['id']}")).status_code == 200
    assert len(_document_files(uploads)) == 2
    assert {
        path.name: path.read_bytes() for path in _document_files(uploads)
    } == file_bytes
    assert (
        await client.get(f"/api/v1/insurance-policies/{policy['id']}/documents")
    ).json()[0]["original_name"] == "policy.pdf"
    monkeypatch.setattr(insurance_service, "record_activity", original_insurance_record_activity)

    backup = (await client.get("/api/v1/export")).json()
    monkeypatch.setattr(transfer_service, "record_activity", fail_activity)
    failed_import = await client.post(
        "/api/v1/import?mode=replace&confirm=replace",
        json=backup,
        headers=csrf(client),
    )
    assert failed_import.status_code == 400
    assert "no changes were saved" in failed_import.json()["detail"]
    assert (await client.get(f"/api/v1/assets/{asset['id']}/documents")).json()[0][
        "original_name"
    ] == "asset.pdf"
    assert (
        await client.get(f"/api/v1/insurance-policies/{policy['id']}/documents")
    ).json()[0]["original_name"] == "policy.pdf"
    assert len(_document_files(uploads)) == 2
    assert {
        path.name: path.read_bytes() for path in _document_files(uploads)
    } == file_bytes


async def test_document_collision_preserves_preexisting_file(
    client, session, tmp_path, monkeypatch
):
    uploads = tmp_path / "uploads"
    monkeypatch.setenv("WT_UPLOADS_DIR", str(uploads))
    await register(client)
    asset = await create_asset(client, "Collision ring")
    stage = document_service.create_staging_dir(uploads)
    assert stat.S_IMODE(stage.stat().st_mode) == 0o700
    stage.rmdir()
    docs_dir = uploads / "documents"
    docs_dir.mkdir(parents=True)
    collision_filename = "a" * 32 + ".pdf"
    sentinel = docs_dir / collision_filename
    sentinel.write_bytes(b"pre-existing")
    monkeypatch.setattr(
        document_service.uuid, "uuid4", lambda: SimpleNamespace(hex="a" * 32)
    )
    with pytest.raises(FileExistsError):
        await document_service.upload_entity_documents(
            session,
            "asset",
            asset["id"],
            1,
            [("collision.pdf", "application/pdf", PDF_BYTES)],
            uploads_dir=uploads,
            max_documents=10,
            max_bytes=1024 * 1024,
            max_batch_bytes=1024 * 1024,
        )
    assert sentinel.exists()
    assert sentinel.read_bytes() == b"pre-existing"
    assert (await session.execute(select(EntityDocument))).scalars().all() == []
