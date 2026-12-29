"""Full household ZIP backup/restore (ledger JSON + uploaded images/documents) tests."""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import re
import stat
import struct
import threading
import warnings
import zipfile
from pathlib import Path

import httpx
import pytest
from httpx import ASGITransport
from sqlalchemy import select
from sqlalchemy.dialects.sqlite.aiosqlite import SQLiteDialect_aiosqlite
from sqlalchemy.engine.default import DefaultDialect
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.auth.passwords import hash_password
from wealthtracker.config import Settings
from wealthtracker.db import get_session, session_factory
from wealthtracker.main import app
from wealthtracker.models import (
    Asset,
    AssetImage,
    EntityDocument,
    Household,
    Owner,
    User,
)
from wealthtracker.services import export_import as export_import_service
from wealthtracker.services import full_backup as full_backup_service
from wealthtracker.services.export_import import MediaRestorePlan

PASSWORD = "WealthLedger#2026"
WRONG_PASSWORD = "WrongPassword#999"
PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"full-backup-png-payload" * 5
PNG_BYTES_2 = b"\x89PNG\r\n\x1a\n" + b"other-household-png" * 4
PDF_BYTES = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\n%%EOF\n"
TEXT_BYTES = b"Full backup document notes: renewed annually.\n"
OTHER_PDF = b"%PDF-1.4\nother household secret document\n%%EOF\n"
FULL_FILENAME_RE = re.compile(r"^wealth-tracker-full-backup-\d{8}-\d{6}\.zip$")
ENTITY_ROUTES = {
    "asset": "/api/v1/assets",
    "loan": "/api/v1/loans",
    "insurance_policy": "/api/v1/insurance-policies",
}


async def register(
    client: httpx.AsyncClient,
    *,
    name: str = "Asha",
    email: str = "fullbackup@example.com",
    household: str = "Main Household",
) -> dict:
    response = await client.post(
        "/api/v1/auth/register",
        json={
            "household_name": household,
            "name": name,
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


async def create_asset(client: httpx.AsyncClient, name: str = "Ring", owner: str = "Asha") -> dict:
    response = await client.post(
        "/api/v1/assets",
        json={
            "category": "cash",
            "name": name,
            "invested_paise": 100_000,
            "current_value_paise": 100_000,
            "owner_allocations": {owner: 100},
        },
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


async def upload_image(
    client: httpx.AsyncClient, asset_id: int, name: str = "ring.png", data: bytes = PNG_BYTES
) -> list[dict]:
    response = await client.post(
        f"/api/v1/assets/{asset_id}/images",
        files=[("files", (name, data, "image/png"))],
        headers=csrf(client),
    )
    assert response.status_code == 200, response.text
    return response.json()


async def upload_document(
    client: httpx.AsyncClient,
    entity_type: str,
    entity_id: int,
    name: str,
    content_type: str,
    data: bytes,
) -> list[dict]:
    response = await client.post(
        f"{ENTITY_ROUTES[entity_type]}/{entity_id}/documents",
        files=[("files", (name, data, content_type))],
        headers=csrf(client),
    )
    assert response.status_code == 200, response.text
    return response.json()


async def download_full_backup(client: httpx.AsyncClient) -> tuple[bytes, httpx.Headers]:
    response = await client.get("/api/v1/backup/full")
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/zip"
    filename = response.headers["content-disposition"].split("filename=", 1)[1].strip('"')
    assert FULL_FILENAME_RE.fullmatch(filename)
    assert response.headers["cache-control"] == "no-store"
    return response.content, response.headers


def zip_entries(content: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        return {
            info.filename: archive.read(info)
            for info in archive.infolist()
            if not info.is_dir()
        }


def make_zip(entries: dict[str, bytes], *, compression: int = zipfile.ZIP_DEFLATED) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=compression) as archive:
        for name, data in entries.items():
            archive.writestr(name, data)
    return buffer.getvalue()


def resign_manifest(entries: dict[str, bytes]) -> None:
    manifest = json.loads(entries["manifest.json"])
    for entry in manifest["entries"]:
        data = entries[entry["path"]]
        entry["size_bytes"] = len(data)
        entry["sha256"] = hashlib.sha256(data).hexdigest()
    backup = entries["backup.json"]
    manifest["backup"]["size_bytes"] = len(backup)
    manifest["backup"]["sha256"] = hashlib.sha256(backup).hexdigest()
    entries["manifest.json"] = json.dumps(manifest).encode("utf-8")


def files_snapshot(root: Path) -> dict[str, bytes]:
    if not root.exists():
        return {}
    return {
        str(path.relative_to(root)): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def clear_restore_limiter() -> None:
    from wealthtracker.auth.rate_limit import full_restore_rate_limiter

    full_restore_rate_limiter.clear_all()


async def restore_via_api(
    client: httpx.AsyncClient,
    archive_bytes: bytes,
    *,
    confirmation: str = "REPLACE",
    password: str = PASSWORD,
    filename: str = "backup.zip",
) -> httpx.Response:
    return await client.post(
        "/api/v1/restore/full",
        files={"file": (filename, archive_bytes, "application/zip")},
        data={"confirmation": confirmation, "password": password},
        headers=csrf(client),
    )


async def activity_actions(client: httpx.AsyncClient) -> list[str]:
    response = await client.get("/api/v1/activity?limit=100")
    assert response.status_code == 200, response.text
    return [row["action"] for row in response.json()]


async def test_full_backup_round_trip_images_documents_isolation_and_security(
    client, session, tmp_path, monkeypatch
):
    uploads = tmp_path / "uploads"
    monkeypatch.setenv("WT_UPLOADS_DIR", str(uploads))
    signup = await register(client)
    main_household_id = signup["user"]["household_id"]
    assert main_household_id == 1
    metal_payload = {
        "gold24k_per_gram": "7777.77",
        "gold22k_per_gram": "6666.66",
        "gold18k_per_gram": "5555.55",
        "silver999_per_gram": "99.99",
    }
    override = await client.put("/api/v1/metal-rates/override", json=metal_payload, headers=csrf(client))
    assert override.status_code == 200, override.text

    # Agent token secret + session cookie must never enter the archive.
    created_token = await client.post(
        "/api/v1/agent-tokens",
        json={"name": "Backup Writer", "scopes": ["wealth:read", "wealth:write"]},
        headers=csrf(client),
    )
    assert created_token.status_code == 200, created_token.text
    agent_secret = created_token.json()["token"]
    session_cookie = client.cookies.get("wt_session")
    assert session_cookie

    asset = await create_asset(client, "Backup Ring")
    image = (await upload_image(client, asset["id"], "ring.png"))[0]
    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as agent_upload:
        agent_document_response = await agent_upload.post(
            f"/api/v1/assets/{asset['id']}/documents",
            files=[("files", ("deed.pdf", PDF_BYTES, "application/pdf"))],
            headers={"Authorization": f"Bearer {agent_secret}"},
        )
    assert agent_document_response.status_code == 200, agent_document_response.text
    asset_doc = agent_document_response.json()[0]
    assert asset_doc["uploaded_by"] == "Backup Writer"
    loan = await create_loan(client, "Backup Loan")
    loan_doc = (
        await upload_document(
            client, "loan", loan["id"], "loan-notes.txt", "text/plain", TEXT_BYTES
        )
    )[0]
    policy = await create_policy(client, "Backup Policy")
    policy_doc = (
        await upload_document(
            client, "insurance_policy", policy["id"], "cover.pdf", "application/pdf", PDF_BYTES
        )
    )[0]
    main_media_before = files_snapshot(uploads)
    assert len(main_media_before) == 4

    # Second household with its own ledger + binary files must stay completely isolated.
    other_household = Household(name="Other Secret House")
    session.add(other_household)
    await session.flush()
    session.add(Owner(household_id=other_household.id, name="Other"))
    session.add(
        User(
            household_id=other_household.id,
            email="other@example.com",
            name="Other",
            password_hash=hash_password(PASSWORD),
            role="owner",
        )
    )
    await session.commit()
    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as other:
        other_login = await other.post(
            "/api/v1/auth/login",
            json={"email": "other@example.com", "password": PASSWORD},
        )
        assert other_login.status_code == 200, other_login.text
        other_asset = await create_asset(other, "Other Secret Asset", owner="Other")
        await upload_image(other, other_asset["id"], "other.png", PNG_BYTES_2)
        await upload_document(
            other, "asset", other_asset["id"], "other.pdf", "application/pdf", OTHER_PDF
        )
        all_media_after_other = files_snapshot(uploads)
        other_media_before = {
            key: value
            for key, value in all_media_after_other.items()
            if key not in main_media_before
        }
        assert len(other_media_before) == 2
        assert len(all_media_after_other) == 6

        archive_bytes, _ = await download_full_backup(client)
        entries = zip_entries(archive_bytes)
        assert set(entries) == {
            "manifest.json",
            "backup.json",
            *(f"uploads/{rel}" for rel in main_media_before),
        }
        assert len(entries) == 6  # manifest + backup + 4 main media
        assert "Other Secret House" not in entries["backup.json"].decode()
        assert "Other Secret Asset" not in entries["backup.json"].decode()
        assert PNG_BYTES_2 not in b"".join(entries.values())
        assert OTHER_PDF not in b"".join(entries.values())

        manifest = json.loads(entries["manifest.json"])
        assert manifest["format"] == "wealthtracker.full_backup"
        assert manifest["version"] == 1
        assert isinstance(manifest["created_at"], str)
        assert manifest["backup"]["path"] == "backup.json"
        assert manifest["backup"]["format"] == "wealthtracker.export"
        assert manifest["backup"]["version"] == 1
        entry_by_path = {entry["path"]: entry for entry in manifest["entries"]}
        assert set(entry_by_path) == set(entries) - {"manifest.json"}
        for path, entry in entry_by_path.items():
            assert entry["size_bytes"] == len(entries[path])
            assert entry["sha256"] == hashlib.sha256(entries[path]).hexdigest()
        assert len(manifest["media"]) == 4
        assert {media["kind"] for media in manifest["media"]} == {
            "asset_image",
            "entity_document",
        }
        assert {m.get("entity_type", "asset") for m in manifest["media"]} == {
            "asset",
            "loan",
            "insurance_policy",
        }

        backup = json.loads(entries["backup.json"])
        assert backup["format"] == "wealthtracker.export"
        assert backup["version"] == 1
        exported_asset = next(item for item in backup["assets"] if item["name"] == "Backup Ring")
        assert exported_asset["images"][0]["original_name"] == "ring.png"
        assert "filename" not in exported_asset["images"][0]
        assert exported_asset["documents"][0]["original_name"] == "deed.pdf"
        joined = entries["backup.json"] + entries["manifest.json"]
        for secret in (PASSWORD.encode(), agent_secret.encode(), session_cookie.encode()):
            assert secret not in joined
        assert b"password_hash" not in entries["backup.json"]
        assert b"gold24k_per_gram" not in entries["backup.json"]
        assert b"7777.77" not in entries["backup.json"]
        assert b"gold24k_per_gram" not in entries["manifest.json"]

        # Download must not mutate ledger or uploads; it only appends its audit event.
        assets_before = (await client.get("/api/v1/assets?status=all")).json()
        networth_before = (await client.get("/api/v1/networth")).json()
        snapshot_before = files_snapshot(uploads)
        archive_again, _ = await download_full_backup(client)
        entries_again = zip_entries(archive_again)
        assert set(entries_again) == set(entries)
        for path in entries:
            if path.startswith("uploads/"):
                assert entries_again[path] == entries[path]
        assert files_snapshot(uploads) == snapshot_before
        assert (await client.get("/api/v1/assets?status=all")).json() == assets_before
        assert (await client.get("/api/v1/networth")).json() == networth_before
        assert "household.full_backup_downloaded" in await activity_actions(client)

        # Mutate the household: remove media files + metadata and add an extra asset.
        assert (
            await client.delete(
                f"/api/v1/assets/{asset['id']}/images/{image['id']}", headers=csrf(client)
            )
        ).status_code == 200
        for entity_type, entity_id, doc_id in (
            ("asset", asset["id"], asset_doc["id"]),
            ("loan", loan["id"], loan_doc["id"]),
            ("insurance_policy", policy["id"], policy_doc["id"]),
        ):
            deleted = await client.delete(
                f"{ENTITY_ROUTES[entity_type]}/{entity_id}/documents/{doc_id}",
                headers=csrf(client),
            )
            assert deleted.status_code == 200, deleted.text
        assert len(files_snapshot(uploads)) == 2  # other household's two files only
        extra = await create_asset(client, "Extra After Backup")
        assert extra["id"] != asset["id"]

        # Wrong confirmations / password fail atomically and record safe failure audits.
        lower = await restore_via_api(client, archive_bytes, confirmation="replace")
        assert lower.status_code == 400
        assert "Type REPLACE exactly" in lower.json()["detail"]
        bad_pw = await restore_via_api(client, archive_bytes, password=WRONG_PASSWORD)
        assert bad_pw.status_code == 400
        assert bad_pw.json()["detail"] == "Current password is incorrect"
        failed_activity = (await client.get("/api/v1/activity?limit=100")).json()
        failed = [row for row in failed_activity if row["action"] == "household.full_restore_failed"]
        assert len(failed) >= 2
        for row in failed:
            assert row["summary"] == "Full household backup restore failed; no changes were saved"
            assert WRONG_PASSWORD not in json.dumps(row)
            assert "replace" not in json.dumps(row.get("after_json") or {})

        # Restore from the UI-equivalent multipart request.
        restored_response = await restore_via_api(client, archive_bytes)
        assert restored_response.status_code == 200, restored_response.text
        result = restored_response.json()
        assert result["mode"] == "replace"
        assert result["household_updated"] is True
        assert result["imported"]["asset_images"] == 1
        assert result["imported"]["entity_documents"] == 3
        assert result["message"].startswith("Full backup restored:")
        assert "1 images" in result["message"] and "3 documents" in result["message"]
        assert "0 credit cards" in result["message"]
        assert "0 credit card bills" in result["message"]
        assert "0 bill splits" in result["message"]

        assets_after = (await client.get("/api/v1/assets?status=all")).json()
        names = {row["name"] for row in assets_after}
        assert "Backup Ring" in names and "Extra After Backup" not in names
        restored_asset = next(row for row in assets_after if row["name"] == "Backup Ring")
        assert restored_asset["id"] != asset["id"]
        restored_images = (
            await client.get(f"/api/v1/assets/{restored_asset['id']}/images")
        ).json()
        assert len(restored_images) == 1
        assert restored_images[0]["id"] != image["id"]
        assert restored_images[0]["original_name"] == "ring.png"
        assert restored_images[0]["content_type"] == "image/png"
        assert restored_images[0]["size_bytes"] == len(PNG_BYTES)
        assert restored_images[0]["sort_order"] == 1
        assert restored_images[0]["created_at"].rstrip("Z") == image["created_at"].rstrip("Z")
        assert (await client.get(restored_images[0]["url"])).content == PNG_BYTES

        restored_docs = (
            await client.get(f"/api/v1/assets/{restored_asset['id']}/documents")
        ).json()
        assert len(restored_docs) == 1
        assert restored_docs[0]["id"] != asset_doc["id"]
        assert restored_docs[0]["original_name"] == "deed.pdf"
        assert restored_docs[0]["content_type"] == "application/pdf"
        assert restored_docs[0]["uploaded_by"] == asset_doc["uploaded_by"] == "Backup Writer"
        assert restored_docs[0]["created_at"].rstrip("Z") == asset_doc["created_at"].rstrip("Z")
        assert restored_docs[0]["size_bytes"] == asset_doc["size_bytes"]
        assert (await client.get(restored_docs[0]["url"])).content == PDF_BYTES
        loans = (await client.get("/api/v1/loans?status=all")).json()
        restored_loan = next(row for row in loans if row["name"] == "Backup Loan")
        restored_loan_docs = (
            await client.get(f"/api/v1/loans/{restored_loan['id']}/documents")
        ).json()
        assert [row["original_name"] for row in restored_loan_docs] == ["loan-notes.txt"]
        assert (await client.get(restored_loan_docs[0]["url"])).content == TEXT_BYTES
        policies = (await client.get("/api/v1/insurance-policies?status=all")).json()
        restored_policy = next(row for row in policies if row["name"] == "Backup Policy")
        restored_policy_docs = (
            await client.get(
                f"/api/v1/insurance-policies/{restored_policy['id']}/documents"
            )
        ).json()
        assert [row["original_name"] for row in restored_policy_docs] == ["cover.pdf"]
        assert (await client.get(restored_policy_docs[0]["url"])).content == PDF_BYTES

        # Old main files are removed after commit; new main files and other household files remain.
        final_files = files_snapshot(uploads)
        assert len(final_files) == 6
        assert set(final_files) >= set(other_media_before)
        for rel, data in other_media_before.items():
            assert final_files[rel] == data
        assert set(final_files) != set(other_media_before)
        assert len(main_media_before.values()) == 4
        assert not (set(final_files) & set(main_media_before))
        for path in uploads.rglob("*"):
            if path.is_file():
                assert stat.S_IMODE(path.stat().st_mode) == 0o600

        # User/auth/agent tokens/global metal rates remain untouched.
        me = await client.get("/api/v1/auth/me")
        assert me.status_code == 200
        assert me.json()["user"]["email"] == "fullbackup@example.com"
        rates = (await client.get("/api/v1/metal-rates/latest")).json()
        assert rates["gold24k_per_gram"] == 7777.77
        assert rates["silver999_per_gram"] == 99.99
        async with httpx.AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as agent:
            agent_read = await agent.get(
                "/api/v1/networth", headers={"Authorization": f"Bearer {agent_secret}"}
            )
            assert agent_read.status_code == 200, agent_read.text
        async with httpx.AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as login_client:
            login = await login_client.post(
                "/api/v1/auth/login",
                json={"email": "fullbackup@example.com", "password": PASSWORD},
            )
            assert login.status_code == 200, login.text

        # Other household data and media still intact after the main household restore.
        other_assets = (await other.get("/api/v1/assets?status=all")).json()
        assert [row["name"] for row in other_assets] == ["Other Secret Asset"]
        other_images = (
            await other.get(f"/api/v1/assets/{other_assets[0]['id']}/images")
        ).json()
        assert (await other.get(other_images[0]["url"])).content == PNG_BYTES_2
        other_docs = (
            await other.get(f"/api/v1/assets/{other_assets[0]['id']}/documents")
        ).json()
        assert (await other.get(other_docs[0]["url"])).content == OTHER_PDF

        actions = await activity_actions(client)
        assert "household.full_restore_completed" in actions
        assert "import.completed" in actions
        rows = (
            await session.execute(
                select(AssetImage).where(AssetImage.household_id == main_household_id)
            )
        ).scalars().all()
        assert len(rows) == 1
        doc_rows = (
            await session.execute(
                select(EntityDocument).where(
                    EntityDocument.household_id == main_household_id
                )
            )
        ).scalars().all()
        assert len(doc_rows) == 3


async def test_full_backup_auth_csrf_owner_confirmations_and_config(client, session, tmp_path, monkeypatch):
    uploads = tmp_path / "uploads"
    monkeypatch.setenv("WT_UPLOADS_DIR", str(uploads))
    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as anonymous:
        assert (await anonymous.get("/api/v1/backup/full")).status_code == 401
        assert (await anonymous.get("/api/v1/backup/full/config")).status_code == 401
        assert (await anonymous.get("/api/v1/backup/full/status")).status_code == 401
        restore = await anonymous.post(
            "/api/v1/restore/full",
            files={"file": ("backup.zip", b"not-a-zip", "application/zip")},
            data={"confirmation": "REPLACE", "password": PASSWORD},
        )
        assert restore.status_code == 401

    signup = await register(client)
    config = await client.get("/api/v1/backup/full/config")
    assert config.status_code == 200
    assert config.json() == {
        "full_backup_max_bytes": 512 * 1024 * 1024,
        "full_backup_max_uncompressed_bytes": 1024 * 1024 * 1024,
        "full_backup_max_files": 10_000,
        "full_backup_max_compression_ratio": 100.0,
        "orphan_upload_files": 0,
    }
    status_response = await client.get("/api/v1/backup/full/status")
    assert status_response.status_code == 200
    assert status_response.json() == {
        "ready": True,
        "issues": [],
        "orphan_upload_files": 0,
    }
    asset = await create_asset(client, "Keep Asset")
    image = (await upload_image(client, asset["id"]))[0]
    archive_bytes, _ = await download_full_backup(client)

    # Bearer agent token (even write scope) is rejected on sensitive cookie-only routes.
    token_response = await client.post(
        "/api/v1/agent-tokens",
        json={"name": "Full Backup Writer", "scopes": ["wealth:read", "wealth:write"]},
        headers=csrf(client),
    )
    assert token_response.status_code == 200, token_response.text
    bearer = {"Authorization": f"Bearer {token_response.json()['token']}"}
    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as agent:
        assert (await agent.get("/api/v1/networth", headers=bearer)).status_code == 200
        rejected_get = await agent.get("/api/v1/backup/full", headers=bearer)
        assert rejected_get.status_code == 401
        assert rejected_get.json()["detail"] == "Session authentication required"
        assert (await agent.get("/api/v1/backup/full/status", headers=bearer)).status_code == 401
        rejected_post = await agent.post(
            "/api/v1/restore/full",
            files={"file": ("backup.zip", archive_bytes, "application/zip")},
            data={"confirmation": "REPLACE", "password": PASSWORD},
            headers=bearer,
        )
        assert rejected_post.status_code == 401

    # CSRF token required on restore with cookie session.
    no_csrf = await client.post(
        "/api/v1/restore/full",
        files={"file": ("backup.zip", archive_bytes, "application/zip")},
        data={"confirmation": "REPLACE", "password": PASSWORD},
    )
    assert no_csrf.status_code == 403
    wrong_csrf = await client.post(
        "/api/v1/restore/full",
        files={"file": ("backup.zip", archive_bytes, "application/zip")},
        data={"confirmation": "REPLACE", "password": PASSWORD},
        headers={"X-CSRF-Token": "wrong"},
    )
    assert wrong_csrf.status_code == 403

    # Owner role is required for both full backup endpoints.
    user = await session.get(User, signup["user"]["id"])
    assert user is not None
    user.role = "member"
    await session.commit()
    assert (await client.get("/api/v1/backup/full")).status_code == 403
    assert (await client.get("/api/v1/backup/full/config")).status_code == 403
    assert (await client.get("/api/v1/backup/full/status")).status_code == 403
    denied_restore = await restore_via_api(client, archive_bytes)
    assert denied_restore.status_code == 403
    user.role = "owner"
    await session.commit()

    # Missing confirmation form field returns sanitized 422 (password never echoed).
    missing = await client.post(
        "/api/v1/restore/full",
        files={"file": ("backup.zip", archive_bytes, "application/zip")},
        data={"password": PASSWORD},
        headers=csrf(client),
    )
    assert missing.status_code == 422
    assert PASSWORD not in missing.text

    # Wrong confirmation / wrong password are clear 400s and leave ledger/files untouched.
    snapshot = files_snapshot(uploads)
    lower = await restore_via_api(client, archive_bytes, confirmation="replace")
    assert lower.status_code == 400
    assert "Type REPLACE exactly" in lower.json()["detail"]
    bad_pw = await restore_via_api(client, archive_bytes, password=WRONG_PASSWORD)
    assert bad_pw.status_code == 400
    assert bad_pw.json()["detail"] == "Current password is incorrect"
    assert files_snapshot(uploads) == snapshot
    assets = (await client.get("/api/v1/assets?status=all")).json()
    assert [(row["id"], row["name"]) for row in assets] == [(asset["id"], "Keep Asset")]
    images = (await client.get(f"/api/v1/assets/{asset['id']}/images")).json()
    assert [row["id"] for row in images] == [image["id"]]


async def test_full_restore_password_attempts_are_rate_limited(client, tmp_path, monkeypatch):
    uploads = tmp_path / "uploads"
    monkeypatch.setenv("WT_UPLOADS_DIR", str(uploads))
    await register(client)
    await create_asset(client, "Rate limited asset")
    archive_bytes, _ = await download_full_backup(client)
    for _ in range(5):
        failed = await restore_via_api(client, archive_bytes, password=WRONG_PASSWORD)
        assert failed.status_code == 400
    blocked = await restore_via_api(client, archive_bytes, password=PASSWORD)
    assert blocked.status_code == 429
    assert "Too many full restore attempts" in blocked.json()["detail"]
    assert int(blocked.headers["retry-after"]) >= 1
    # Clearing the limiter lets the correct restore succeed and resets its key.
    from wealthtracker.auth.rate_limit import full_restore_rate_limiter

    full_restore_rate_limiter.clear_all()
    ok = await restore_via_api(client, archive_bytes)
    assert ok.status_code == 200, ok.text
    # One failed attempt after success is allowed again (success reset the bucket).
    assert (await restore_via_api(client, archive_bytes, password=WRONG_PASSWORD)).status_code == 400


@pytest.mark.parametrize(
    "mutator,expected_status,detail_fragment",
    [
        (lambda content: b"not a zip archive", 400, "not a valid ZIP"),
        (lambda content: b"", 400, "empty"),
    ],
)
async def test_full_restore_rejects_corrupt_archives_without_mutation(
    client, tmp_path, monkeypatch, mutator, expected_status, detail_fragment
):
    uploads = tmp_path / "uploads"
    monkeypatch.setenv("WT_UPLOADS_DIR", str(uploads))
    await register(client)
    asset = await create_asset(client, "Corrupt Check")
    await upload_image(client, asset["id"])
    snapshot = files_snapshot(uploads)
    bad = mutator(b"")
    response = await restore_via_api(client, bad)
    assert response.status_code == expected_status, response.text
    assert detail_fragment in response.json()["detail"]
    assert files_snapshot(uploads) == snapshot
    assets = (await client.get("/api/v1/assets?status=all")).json()
    assert [row["name"] for row in assets] == ["Corrupt Check"]


async def _valid_archive(client: httpx.AsyncClient, tmp_path: Path, monkeypatch) -> bytes:
    uploads = tmp_path / "uploads"
    monkeypatch.setenv("WT_UPLOADS_DIR", str(uploads))
    if (await client.get("/api/v1/auth/me")).status_code != 200:
        await register(client)
    asset = await create_asset(client, "Archive Fixture")
    await upload_image(client, asset["id"], "fixture.png")
    archive_bytes, _ = await download_full_backup(client)
    return archive_bytes


async def test_full_restore_recovers_payment_with_stale_explicit_split_marker(
    client, tmp_path, monkeypatch
):
    uploads = tmp_path / "uploads"
    monkeypatch.setenv("WT_UPLOADS_DIR", str(uploads))
    await register(client)
    asset = await create_asset(client, "Backup media")
    original_images = await upload_image(client, asset["id"], "backup.png")
    loan = await create_loan(client, "Split recovery loan")
    payment = await client.post(
        f"/api/v1/loans/{loan['id']}/payments",
        json={
            "amount_paise": 100_000,
            "on": "2026-01-05",
            "principal_paise": 80_000,
            "interest_paise": 20_000,
        },
        headers=csrf(client),
    )
    assert payment.status_code == 200, payment.text

    archive_bytes, _ = await download_full_backup(client)
    entries = zip_entries(archive_bytes)
    backup = json.loads(entries["backup.json"])
    archived_payment = backup["loans"][0]["payments"][0]
    # Simulate a legacy/stale database row included by an older full backup.
    archived_payment["amount_paise"] += 1
    entries["backup.json"] = json.dumps(backup).encode("utf-8")
    resign_manifest(entries)

    restored = await restore_via_api(client, make_zip(entries))
    assert restored.status_code == 200, restored.text
    loans = (await client.get("/api/v1/loans?status=all")).json()
    restored_loan = next(item for item in loans if item["name"] == "Split recovery loan")
    payments = (await client.get(f"/api/v1/loans/{restored_loan['id']}/payments")).json()
    assert payments[0]["amount_paise"] == 100_001
    assert payments[0]["principal_paise"] == 80_000
    assert payments[0]["interest_paise"] == 20_000
    assert payments[0]["split_explicit"] is False
    restored_asset = next(
        item
        for item in (await client.get("/api/v1/assets?status=all")).json()
        if item["name"] == "Backup media"
    )
    images = (await client.get(f"/api/v1/assets/{restored_asset['id']}/images")).json()
    assert [item["original_name"] for item in images] == [
        item["original_name"] for item in original_images
    ]


async def test_full_restore_rejects_manifest_checksum_and_media_mismatches(client, tmp_path, monkeypatch):
    uploads = tmp_path / "uploads"
    archive_bytes = await _valid_archive(client, tmp_path, monkeypatch)
    base_entries = zip_entries(archive_bytes)
    image_path = next(path for path in base_entries if path.startswith("uploads/"))
    snapshot = files_snapshot(uploads)
    original_assets = (await client.get("/api/v1/assets?status=all")).json()

    async def expect_rejected(bad: bytes, status: int, fragment: str) -> httpx.Response:
        clear_restore_limiter()
        response = await restore_via_api(client, bad)
        assert response.status_code == status, response.text
        assert fragment.lower() in response.json()["detail"].lower(), response.text
        assert files_snapshot(uploads) == snapshot
        assert (await client.get("/api/v1/assets?status=all")).json() == original_assets
        return response

    # Missing manifest, bad JSON, wrong format/version.
    missing_manifest = {k: v for k, v in base_entries.items() if k != "manifest.json"}
    await expect_rejected(make_zip(missing_manifest), 400, "manifest.json")
    bad_manifest = dict(base_entries)
    bad_manifest["manifest.json"] = b"{not json"
    await expect_rejected(make_zip(bad_manifest), 400, "valid JSON")
    wrong_format = dict(base_entries)
    manifest = json.loads(wrong_format["manifest.json"])
    manifest["format"] = "other.format"
    wrong_format["manifest.json"] = json.dumps(manifest).encode()
    await expect_rejected(make_zip(wrong_format), 400, "unsupported full backup format")
    wrong_version = dict(base_entries)
    manifest = json.loads(wrong_version["manifest.json"])
    manifest["version"] = 2
    wrong_version["manifest.json"] = json.dumps(manifest).encode()
    await expect_rejected(make_zip(wrong_version), 400, "unsupported full backup version")

    # Missing media file / extra unlisted file / checksum mismatch.
    missing_media = {k: v for k, v in base_entries.items() if k != image_path}
    await expect_rejected(make_zip(missing_media), 400, "missing manifest entry")
    extra_path = "uploads/" + "a" * 32 + ".png"
    extra_media = dict(base_entries)
    extra_media[extra_path] = PNG_BYTES
    extra_response = await expect_rejected(
        make_zip(extra_media), 400, "unexpected archive entries"
    )
    assert extra_path in extra_response.json()["detail"]
    checksum_bad = dict(base_entries)
    checksum_bad[image_path] = PNG_BYTES + b"tampered"
    await expect_rejected(make_zip(checksum_bad), 400, "size mismatch")
    checksum_bad2 = {**base_entries, image_path: PNG_BYTES[:-1] + bytes([PNG_BYTES[-1] ^ 0xFF])}
    assert len(checksum_bad2[image_path]) == len(PNG_BYTES)
    await expect_rejected(make_zip(checksum_bad2), 400, "checksum")

    # Manifest entry removed along with its media -> backup.json still references it.
    missing_mapping = dict(base_entries)
    manifest = json.loads(missing_mapping["manifest.json"])
    manifest["entries"] = [e for e in manifest["entries"] if e["path"] != image_path]
    manifest["media"] = [m for m in manifest["media"] if m["path"] != image_path]
    del missing_mapping[image_path]
    missing_mapping["manifest.json"] = json.dumps(manifest).encode()
    await expect_rejected(make_zip(missing_mapping), 400, "missing media")

    # Extra mapping referencing nonexistent export metadata.
    extra_mapping = dict(base_entries)
    manifest = json.loads(extra_mapping["manifest.json"])
    extra_image_path = "uploads/" + "b" * 32 + ".png"
    extra_mapping[extra_image_path] = PNG_BYTES
    manifest["entries"].append(
        {
            "path": extra_image_path,
            "kind": "asset_image",
            "size_bytes": len(PNG_BYTES),
            "sha256": hashlib.sha256(PNG_BYTES).hexdigest(),
        }
    )
    manifest["media"].append(
        {
            "kind": "asset_image",
            "path": extra_image_path,
            "asset_index": 99,
            "image_index": 0,
        }
    )
    extra_mapping["manifest.json"] = json.dumps(manifest).encode()
    await expect_rejected(make_zip(extra_mapping), 400, "not present in backup.json")

    # Metadata mismatch: content type and size in backup.json disagree with actual file.
    async def mutate_backup(mutator) -> bytes:
        entries = dict(base_entries)
        backup = json.loads(entries["backup.json"])
        mutator(backup)
        entries["backup.json"] = json.dumps(backup).encode()
        resign_manifest(entries)
        return make_zip(entries)

    def wrong_type(backup: dict) -> None:
        backup["assets"][0]["images"][0]["content_type"] = "image/jpeg"

    await expect_rejected(await mutate_backup(wrong_type), 400, "invalid asset image")

    def wrong_size(backup: dict) -> None:
        backup["assets"][0]["images"][0]["size_bytes"] = len(PNG_BYTES) + 1

    await expect_rejected(await mutate_backup(wrong_size), 400, "size")

    # Replace image bytes with non-PNG content and update checksums -> validator rejects.
    bad_content = dict(base_entries)
    bad_content[image_path] = b"not an image at all" * 2
    bad_backup = json.loads(bad_content["backup.json"])
    bad_backup["assets"][0]["images"][0]["size_bytes"] = len(bad_content[image_path])
    bad_content["backup.json"] = json.dumps(bad_backup).encode()
    resign_manifest(bad_content)
    await expect_rejected(make_zip(bad_content), 415, "only JPEG, PNG and WebP images")

    # Backup JSON schema error -> 422.
    entries = dict(base_entries)
    entries["backup.json"] = b'{"format": "wealthtracker.export", "version": 1}'
    resign_manifest(entries)
    await expect_rejected(make_zip(entries), 422, "not a valid Wealth Tracker export")

    # JSON export metadata-only import still skips images (existing semantics preserved).
    merged = await client.post(
        "/api/v1/import?mode=merge", json=json.loads(base_entries["backup.json"]), headers=csrf(client)
    )
    assert merged.status_code == 200, merged.text
    assert merged.json()["skipped"]["asset_images"] == 1


async def test_full_backup_rejects_unsafe_zip_entries_without_mutation(client, tmp_path, monkeypatch):
    uploads = tmp_path / "uploads"
    archive_bytes = await _valid_archive(client, tmp_path, monkeypatch)
    base_entries = zip_entries(archive_bytes)
    snapshot = files_snapshot(uploads)
    original_assets = (await client.get("/api/v1/assets?status=all")).json()

    async def expect_rejected(bad: bytes) -> None:
        clear_restore_limiter()
        response = await restore_via_api(client, bad)
        assert response.status_code == 400, response.text
        assert files_snapshot(uploads) == snapshot
        assert (await client.get("/api/v1/assets?status=all")).json() == original_assets

    unsafe_names = [
        "../evil.png",
        "/abs.png",
        "uploads\\evil.png",
        "C:/evil.png",
        "uploads/.restore-evil.png",
        "uploads/../evil.png",
        "uploads//evil.png",
    ]
    for index, name in enumerate(unsafe_names):
        entries = dict(base_entries)
        entries[name] = b"evil" + bytes([index])
        await expect_rejected(make_zip(entries))

    # Archive with only unsafe entry (no valid manifest) is rejected too.
    await expect_rejected(make_zip({"../evil.png": b"evil"}))

    # Duplicate entry names.
    buffer = io.BytesIO()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            for name, data in base_entries.items():
                archive.writestr(name, data)
            archive.writestr("manifest.json", base_entries["manifest.json"])
    await expect_rejected(buffer.getvalue())

    # Symlink / device / directory entries.
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in base_entries.items():
            archive.writestr(name, data)
        link = zipfile.ZipInfo("uploads/" + "c" * 32 + ".png")
        link.create_system = 3
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        archive.writestr(link, b"/etc/passwd")
    await expect_rejected(buffer.getvalue())

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in base_entries.items():
            archive.writestr(name, data)
        device = zipfile.ZipInfo("uploads/" + "d" * 32 + ".pkg")
        device.create_system = 3
        device.external_attr = (stat.S_IFCHR | 0o600) << 16
        archive.writestr(device, b"")
    await expect_rejected(buffer.getvalue())

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in base_entries.items():
            archive.writestr(name, data)
        archive.writestr("uploads/", b"")
    await expect_rejected(buffer.getvalue())


async def test_full_backup_configurable_limits_and_zip_bomb_ratio(client, tmp_path, monkeypatch):
    uploads = tmp_path / "uploads"
    archive_bytes = await _valid_archive(client, tmp_path, monkeypatch)
    entries = zip_entries(archive_bytes)
    snapshot = files_snapshot(uploads)
    original_assets = (await client.get("/api/v1/assets?status=all")).json()
    assert len(archive_bytes) > 1024

    # Archive max bytes applies to download and restore.
    monkeypatch.setenv("WT_FULL_BACKUP_MAX_BYTES", "1024")
    too_small_download = await client.get("/api/v1/backup/full")
    assert too_small_download.status_code == 413
    assert "archive size limit" in too_small_download.json()["detail"]
    clear_restore_limiter()
    too_small_restore = await restore_via_api(client, archive_bytes)
    assert too_small_restore.status_code == 413
    assert files_snapshot(uploads) == snapshot
    assert (await client.get("/api/v1/assets?status=all")).json() == original_assets
    monkeypatch.delenv("WT_FULL_BACKUP_MAX_BYTES")

    # Uncompressed cap applies to download and restore.
    monkeypatch.setenv("WT_FULL_BACKUP_MAX_UNCOMPRESSED_BYTES", "1024")
    too_small_uncompressed_download = await client.get("/api/v1/backup/full")
    assert too_small_uncompressed_download.status_code == 413
    clear_restore_limiter()
    too_small_uncompressed = await restore_via_api(client, archive_bytes)
    assert too_small_uncompressed.status_code == 413
    assert files_snapshot(uploads) == snapshot
    monkeypatch.delenv("WT_FULL_BACKUP_MAX_UNCOMPRESSED_BYTES")

    # File count limit (archive has manifest + backup + image = 3 files).
    monkeypatch.setenv("WT_FULL_BACKUP_MAX_FILES", "2")
    too_many_files_download = await client.get("/api/v1/backup/full")
    assert too_many_files_download.status_code == 413
    clear_restore_limiter()
    too_many_files_restore = await restore_via_api(client, archive_bytes)
    assert too_many_files_restore.status_code == 413
    monkeypatch.delenv("WT_FULL_BACKUP_MAX_FILES")

    # Compression ratio limit rejects zip-bomb style deflated entries.
    image_path = next(path for path in entries if path.startswith("uploads/"))
    bomb_entries = dict(entries)
    bomb_entries[image_path] = b"\x00" * (2 * 1024 * 1024)
    bomb_buffer = io.BytesIO()
    with zipfile.ZipFile(bomb_buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in bomb_entries.items():
            archive.writestr(name, data)
    monkeypatch.setenv("WT_FULL_BACKUP_MAX_COMPRESSION_RATIO", "5")
    clear_restore_limiter()
    ratio_rejected = await restore_via_api(client, bomb_buffer.getvalue())
    assert ratio_rejected.status_code == 413
    assert "compression ratio" in ratio_rejected.json()["detail"]
    assert files_snapshot(uploads) == snapshot
    monkeypatch.delenv("WT_FULL_BACKUP_MAX_COMPRESSION_RATIO")

    # Restore request body middleware cap returns 413 before parsing.
    monkeypatch.setenv("WT_FULL_BACKUP_MAX_BYTES", "1024")
    oversized_body = b"x" * (1024 + 1024 * 1024 + 32)
    body_rejected = await client.post(
        "/api/v1/restore/full",
        content=oversized_body,
        headers={
            **csrf(client),
            "Content-Type": "multipart/form-data; boundary=oversized",
        },
    )
    assert body_rejected.status_code == 413
    assert body_rejected.json()["detail"] == "Request body too large"
    monkeypatch.delenv("WT_FULL_BACKUP_MAX_BYTES")

    # Missing stored upload file on download is reported clearly without mutation.
    image_file = uploads / Path(image_path).name
    image_file.unlink()
    missing_download = await client.get("/api/v1/backup/full")
    assert missing_download.status_code == 400
    assert "missing" in missing_download.json()["detail"].lower()
    assert (await client.get("/api/v1/assets?status=all")).json() == original_assets


async def test_full_restore_rolls_back_db_and_files_on_file_install_failure(
    client, session, tmp_path, monkeypatch
):
    uploads = tmp_path / "uploads"
    monkeypatch.setenv("WT_UPLOADS_DIR", str(uploads))
    await register(client)
    asset = await create_asset(client, "Original Asset")
    image = (await upload_image(client, asset["id"], "original.png"))[0]
    doc = (
        await upload_document(client, "asset", asset["id"], "original.pdf", "application/pdf", PDF_BYTES)
    )[0]
    archive_bytes, _ = await download_full_backup(client)
    marker = await create_asset(client, "Current Marker")
    old_files = files_snapshot(uploads)
    old_asset_ids = sorted(row["id"] for row in (await client.get("/api/v1/assets?status=all")).json())

    staging_paths: list[Path] = []
    original_mkdtemp = full_backup_service.tempfile.mkdtemp

    def tracking_mkdtemp(*args, **kwargs):
        path = original_mkdtemp(*args, **kwargs)
        staging_paths.append(Path(path))
        return path

    monkeypatch.setattr(full_backup_service.tempfile, "mkdtemp", tracking_mkdtemp)
    original_install = MediaRestorePlan.install

    def failing_install(self):
        original_install(self)
        raise OSError("simulated file install failure")

    monkeypatch.setattr(MediaRestorePlan, "install", failing_install)
    response = await restore_via_api(client, archive_bytes)
    assert response.status_code == 400, response.text
    assert "could not store restored upload files" in response.json()["detail"]

    # Both DB rows and uploads are exactly the pre-restore state; no new files/orphans.
    assert files_snapshot(uploads) == old_files
    assert sorted(row["id"] for row in (await client.get("/api/v1/assets?status=all")).json()) == old_asset_ids
    assert (
        await client.get(f"/api/v1/assets/{asset['id']}/images")
    ).json()[0]["id"] == image["id"]
    assert (
        await client.get(f"/api/v1/assets/{asset['id']}/documents")
    ).json()[0]["id"] == doc["id"]
    assert (await client.get(f"/api/v1/assets/{marker['id']}")).status_code == 200
    image_rows = (await session.execute(select(AssetImage))).scalars().all()
    assert [row.id for row in image_rows] == [image["id"]]
    doc_rows = (await session.execute(select(EntityDocument))).scalars().all()
    assert [row.id for row in doc_rows] == [doc["id"]]
    assert "household.full_restore_failed" in await activity_actions(client)
    assert staging_paths and all(not path.exists() for path in staging_paths)


async def test_full_restore_commit_failure_preserves_files_for_reconciliation(
    client, session, tmp_path, monkeypatch
):
    uploads = tmp_path / "uploads"
    monkeypatch.setenv("WT_UPLOADS_DIR", str(uploads))
    await register(client)
    asset = await create_asset(client, "Commit Original")
    image = (await upload_image(client, asset["id"], "commit.png"))[0]
    doc = (
        await upload_document(client, "asset", asset["id"], "commit.pdf", "application/pdf", PDF_BYTES)
    )[0]
    archive_bytes, _ = await download_full_backup(client)
    await create_asset(client, "Commit Marker")
    old_files = files_snapshot(uploads)
    old_assets = (await client.get("/api/v1/assets?status=all")).json()

    staging_paths: list[Path] = []
    original_mkdtemp = full_backup_service.tempfile.mkdtemp

    def tracking_mkdtemp(*args, **kwargs):
        path = original_mkdtemp(*args, **kwargs)
        staging_paths.append(Path(path))
        return path

    monkeypatch.setattr(full_backup_service.tempfile, "mkdtemp", tracking_mkdtemp)

    original_commit = AsyncSession.commit
    state = {"failed": False}

    async def flaky_commit(self):
        if not state["failed"]:
            state["failed"] = True
            raise RuntimeError("simulated commit failure")
        return await original_commit(self)

    monkeypatch.setattr(AsyncSession, "commit", flaky_commit)
    try:
        response = await restore_via_api(client, archive_bytes)
    finally:
        monkeypatch.setattr(AsyncSession, "commit", original_commit)
    assert response.status_code == 400, response.text
    detail = response.json()["detail"]
    assert "outcome unconfirmed" in detail
    assert "manual verification" in detail
    assert "no changes were saved" not in detail

    # Commit did not persist, but newly installed files are preserved conservatively for
    # reconciliation; old DB rows/files remain intact and staging is cleaned.
    assert (await client.get("/api/v1/assets?status=all")).json() == old_assets
    assert (
        await client.get(f"/api/v1/assets/{asset['id']}/images")
    ).json()[0]["id"] == image["id"]
    assert (
        await client.get(f"/api/v1/assets/{asset['id']}/documents")
    ).json()[0]["id"] == doc["id"]
    image_rows = (await session.execute(select(AssetImage))).scalars().all()
    assert [row.id for row in image_rows] == [image["id"]]
    doc_rows = (await session.execute(select(EntityDocument))).scalars().all()
    assert [row.id for row in doc_rows] == [doc["id"]]
    current_files = files_snapshot(uploads)
    assert len(current_files) == len(old_files) + 2
    for name, data in old_files.items():
        assert current_files[name] == data
    failed_rows = (await client.get("/api/v1/activity?limit=100")).json()
    failed = [row for row in failed_rows if row["action"] == "household.full_restore_failed"]
    assert failed
    assert failed[-1]["summary"] == (
        "Full household backup restore outcome unconfirmed; manual verification is needed "
        "before retrying"
    )
    assert staging_paths and all(not path.exists() for path in staging_paths)


def test_full_backup_settings_bounds_and_conftest_isolation():
    for field_name, value in [
        ("full_backup_max_bytes", 1023),
        ("full_backup_max_bytes", 4 * 1024 * 1024 * 1024 + 1),
        ("full_backup_max_uncompressed_bytes", 1023),
        ("full_backup_max_uncompressed_bytes", 8 * 1024 * 1024 * 1024 + 1),
        ("full_backup_max_files", 1),
        ("full_backup_max_files", 100_001),
        ("full_backup_max_compression_ratio", 0.5),
        ("full_backup_max_compression_ratio", 1001.0),
    ]:
        with pytest.raises(ValueError):
            Settings(_env_file=None, **{field_name: value})


def _multipart_body() -> tuple[str, bytes]:
    boundary = "reviewbodyboundary"
    body = (
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="confirmation"\r\n\r\n'
        "REPLACE\r\n"
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="password"\r\n\r\n'
        f"{PASSWORD}\r\n"
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="file"; filename="backup.zip"\r\n'
        "Content-Type: application/zip\r\n\r\n"
        "not-actually-read\r\n"
        f"--{boundary}--\r\n"
    ).encode()
    return boundary, body


async def _direct_asgi_post(
    path: str, headers: dict[str, str], body: bytes
) -> tuple[int, int]:
    """Invoke app ASGI directly and count receive() calls to prove body non-consumption."""
    receive_calls = 0
    body_sent = False
    sent_messages: list[dict] = []

    async def receive():
        nonlocal receive_calls, body_sent
        receive_calls += 1
        if not body_sent:
            body_sent = True
            return {"type": "http.request", "body": body, "more_body": False}
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        sent_messages.append(message)

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode("ascii"),
        "query_string": b"",
        "root_path": "",
        "headers": [
            (key.lower().encode("latin-1"), value.encode("latin-1"))
            for key, value in headers.items()
        ],
        "client": ("127.0.0.1", 50000),
        "server": ("test", 80),
    }
    await app(scope, receive, send)
    status = next(
        (int(msg["status"]) for msg in sent_messages if msg["type"] == "http.response.start"),
        0,
    )
    return status, receive_calls


async def test_restore_auth_owner_rate_limit_reject_before_body_read(
    client, session, tmp_path, monkeypatch
):
    monkeypatch.setenv("WT_UPLOADS_DIR", str(tmp_path / "uploads"))
    boundary, body = _multipart_body()
    base_headers = {
        "host": "test",
        "content-type": f"multipart/form-data; boundary={boundary}",
        "content-length": str(len(body)),
    }
    status, receive_calls = await _direct_asgi_post(
        "/api/v1/restore/full", base_headers, body
    )
    assert status == 401
    assert receive_calls == 0

    signup = await register(client)
    user = await session.get(User, signup["user"]["id"])
    assert user is not None
    user.role = "member"
    await session.commit()
    cookie_header = "; ".join(f"{key}={value}" for key, value in client.cookies.items())
    csrf_token = client.cookies.get("wt_csrf")
    assert csrf_token
    owner_headers = {
        **base_headers,
        "cookie": cookie_header,
        "x-csrf-token": csrf_token,
    }
    status, receive_calls = await _direct_asgi_post(
        "/api/v1/restore/full", owner_headers, body
    )
    assert status == 403
    assert receive_calls == 0

    user.role = "owner"
    await session.commit()
    from wealthtracker.auth.rate_limit import full_restore_rate_limiter

    limiter_key = "127.0.0.1|fullbackup@example.com"
    for _ in range(5):
        decision = await full_restore_rate_limiter.hit(
            limiter_key, max_requests=5, window_seconds=300
        )
        assert decision.allowed
    blocked = await full_restore_rate_limiter.hit(
        limiter_key, max_requests=5, window_seconds=300
    )
    assert not blocked.allowed
    status, receive_calls = await _direct_asgi_post(
        "/api/v1/restore/full", owner_headers, body
    )
    assert status == 429
    assert receive_calls == 0

    # Invalid content type is rejected after auth/rate-limit but before reading the body.
    full_restore_rate_limiter.clear_all()
    json_body = b'{"confirmation":"REPLACE"}'
    json_headers = {
        "host": "test",
        "content-type": "application/json",
        "content-length": str(len(json_body)),
        "cookie": cookie_header,
        "x-csrf-token": csrf_token,
    }
    status, receive_calls = await _direct_asgi_post(
        "/api/v1/restore/full", json_headers, json_body
    )
    assert status == 400
    assert receive_calls == 0


def _eocd_offset(content: bytes) -> int:
    pos = content.rfind(b"PK\x05\x06")
    assert pos >= 0
    return pos


async def test_full_restore_prescan_rejects_entry_count_and_central_directory_tricks(
    client, tmp_path, monkeypatch
):
    uploads = tmp_path / "uploads"
    archive_bytes = await _valid_archive(client, tmp_path, monkeypatch)
    snapshot = files_snapshot(uploads)
    original_assets = (await client.get("/api/v1/assets?status=all")).json()

    # EOCD declares more entries than allowed (max_files default 10,000).
    patched = bytearray(archive_bytes)
    eocd = _eocd_offset(archive_bytes)
    struct.pack_into("<HH", patched, eocd + 8, 10001, 10001)
    clear_restore_limiter()
    response = await restore_via_api(client, bytes(patched))
    assert response.status_code == 413, response.text
    assert "declares" in response.json()["detail"]
    assert files_snapshot(uploads) == snapshot
    assert (await client.get("/api/v1/assets?status=all")).json() == original_assets

    # Zip64 EOCD trick with 20 million declared entries is rejected from metadata only.
    (disk_no, cd_disk, entries_disk, entries_total, cd_size, cd_offset, _) = (
        struct.unpack_from("<HHHHIIH", archive_bytes, eocd + 4)
    )
    assert entries_disk == entries_total
    zip64_offset = eocd
    zip64_record = bytearray(56)
    struct.pack_into("<4sQ", zip64_record, 0, b"PK\x06\x06", 44)
    struct.pack_into(
        "<HHIIQQQQ",
        zip64_record,
        12,
        45,
        45,
        0,
        0,
        20_000_000,
        20_000_000,
        cd_size,
        cd_offset,
    )
    locator = struct.pack("<4sIQI", b"PK\x06\x07", 0, zip64_offset, 1)
    zip64_eocd = bytearray(22)
    struct.pack_into("<4sHHHHIIH", zip64_eocd, 0, b"PK\x05\x06", 0, 0, 0xFFFF, 0xFFFF, 0xFFFFFFFF, 0xFFFFFFFF, 0)
    wrapped = archive_bytes[:eocd] + bytes(zip64_record) + locator + bytes(zip64_eocd)
    clear_restore_limiter()
    response = await restore_via_api(client, wrapped)
    assert response.status_code == 413, response.text
    assert "20000000" in response.json()["detail"]
    assert files_snapshot(uploads) == snapshot

    # Oversized central directory metadata (within file bounds) is rejected pre-infolist.
    fake_eocd_offset = 71681
    fake_archive = bytearray(fake_eocd_offset + 22)
    struct.pack_into(
        "<4sHHHHIIH",
        fake_archive,
        fake_eocd_offset,
        b"PK\x05\x06",
        0,
        0,
        1,
        1,
        71681,
        0,
        0,
    )
    clear_restore_limiter()
    response = await restore_via_api(client, bytes(fake_archive))
    assert response.status_code == 413, response.text
    assert "central directory" in response.json()["detail"]
    assert files_snapshot(uploads) == snapshot
    assert (await client.get("/api/v1/assets?status=all")).json() == original_assets


async def test_full_backup_caps_metadata_backup_json_at_import_limit(
    client, tmp_path, monkeypatch
):
    uploads = tmp_path / "uploads"
    archive_bytes = await _valid_archive(client, tmp_path, monkeypatch)
    snapshot = files_snapshot(uploads)
    original_assets = (await client.get("/api/v1/assets?status=all")).json()
    backup_json = zip_entries(archive_bytes)["backup.json"]
    assert len(backup_json) > 512
    monkeypatch.setenv("WT_IMPORT_MAX_BYTES", "512")

    download = await client.get("/api/v1/backup/full")
    assert download.status_code == 413
    assert "JSON import limit" in download.json()["detail"]
    clear_restore_limiter()
    restore = await restore_via_api(client, archive_bytes)
    assert restore.status_code == 413
    detail = restore.json()["detail"]
    assert "backup.json exceeds" in detail and "JSON import limit" in detail
    assert files_snapshot(uploads) == snapshot
    assert (await client.get("/api/v1/assets?status=all")).json() == original_assets


async def test_full_backup_build_validates_media_content_and_wraps_read_errors(
    client, tmp_path, monkeypatch
):
    uploads = tmp_path / "uploads"
    monkeypatch.setenv("WT_UPLOADS_DIR", str(uploads))
    await register(client)
    asset = await create_asset(client, "Validated Asset")
    await upload_image(client, asset["id"], "valid.png")
    await upload_document(client, "asset", asset["id"], "valid.pdf", "application/pdf", PDF_BYTES)
    snapshot = files_snapshot(uploads)
    image_file = next(path for path in uploads.iterdir() if path.is_file())
    original_image = image_file.read_bytes()
    image_file.write_bytes(b"X" * len(original_image))
    invalid_image = await client.get("/api/v1/backup/full")
    assert invalid_image.status_code == 415
    assert "invalid stored asset image" in invalid_image.json()["detail"]
    image_file.write_bytes(original_image)

    doc_file = next((uploads / "documents").iterdir())
    original_doc = doc_file.read_bytes()
    doc_file.write_bytes(b"Z" * len(original_doc))
    invalid_doc = await client.get("/api/v1/backup/full")
    assert invalid_doc.status_code == 415
    assert "invalid stored document" in invalid_doc.json()["detail"]
    doc_file.write_bytes(original_doc)

    def fail_open(_path):
        raise OSError("simulated read failure")

    monkeypatch.setattr(full_backup_service, "_open_media_source", fail_open)
    read_failure = await client.get("/api/v1/backup/full")
    assert read_failure.status_code == 400
    assert "could not read a stored media file" in read_failure.json()["detail"]
    assert files_snapshot(uploads) == snapshot


async def test_full_backup_low_compression_ratio_roundtrip(client, tmp_path, monkeypatch):
    uploads = tmp_path / "uploads"
    monkeypatch.setenv("WT_UPLOADS_DIR", str(uploads))
    monkeypatch.setenv("WT_FULL_BACKUP_MAX_COMPRESSION_RATIO", "1")
    await register(client)
    asset = await create_asset(client, "Ratio Asset")
    (await upload_image(client, asset["id"], "ratio.png"))[0]
    await upload_document(client, "asset", asset["id"], "ratio.pdf", "application/pdf", PDF_BYTES)
    archive_bytes, _ = await download_full_backup(client)
    with zipfile.ZipFile(io.BytesIO(archive_bytes)) as archive:
        assert {info.compress_type for info in archive.infolist()} == {zipfile.ZIP_STORED}
    old_files = set(files_snapshot(uploads))
    clear_restore_limiter()
    restored = await restore_via_api(client, archive_bytes)
    assert restored.status_code == 200, restored.text
    assets = (await client.get("/api/v1/assets?status=all")).json()
    restored_asset = next(row for row in assets if row["name"] == "Ratio Asset")
    images = (await client.get(f"/api/v1/assets/{restored_asset['id']}/images")).json()
    assert len(images) == 1
    assert (await client.get(images[0]["url"])).content == PNG_BYTES
    new_files = set(files_snapshot(uploads))
    assert len(new_files) == 2 and new_files.isdisjoint(old_files)


async def test_full_backup_manifest_cap_schema_and_deep_json(client, tmp_path, monkeypatch):
    uploads = tmp_path / "uploads"
    monkeypatch.setenv("WT_UPLOADS_DIR", str(uploads))
    await register(client)
    await create_asset(client, "No Media Asset")
    archive_bytes, _ = await download_full_backup(client)
    entries = zip_entries(archive_bytes)
    assert set(entries) == {"manifest.json", "backup.json"}
    snapshot = files_snapshot(uploads)
    original_assets = (await client.get("/api/v1/assets?status=all")).json()
    monkeypatch.setenv("WT_FULL_BACKUP_MAX_FILES", "2")
    manifest_cap = 65536 + 2 * 1024

    padded = dict(entries)
    padding = manifest_cap + 100 - len(padded["manifest.json"])
    assert padding > 0
    padded["manifest.json"] = padded["manifest.json"] + b" " * padding
    clear_restore_limiter()
    too_big_manifest = await restore_via_api(
        client, make_zip(padded, compression=zipfile.ZIP_STORED)
    )
    assert too_big_manifest.status_code == 413, too_big_manifest.text
    assert "manifest.json exceeds" in too_big_manifest.json()["detail"]
    assert files_snapshot(uploads) == snapshot
    assert (await client.get("/api/v1/assets?status=all")).json() == original_assets

    schema_bad = dict(entries)
    schema_bad["manifest.json"] = json.dumps({"format": "wealthtracker.full_backup"}).encode()
    clear_restore_limiter()
    bad_schema = await restore_via_api(client, make_zip(schema_bad))
    assert bad_schema.status_code == 422, bad_schema.text
    assert "invalid full backup manifest" in bad_schema.json()["detail"]

    deep = b"[" * 1500 + b"]" * 1500
    deep_manifest = dict(entries)
    deep_manifest["manifest.json"] = deep
    clear_restore_limiter()
    nested_manifest = await restore_via_api(
        client, make_zip(deep_manifest, compression=zipfile.ZIP_STORED)
    )
    assert nested_manifest.status_code == 400, nested_manifest.text
    assert "too deeply nested" in nested_manifest.json()["detail"]

    deep_backup = dict(entries)
    deep_backup["backup.json"] = deep
    resign_manifest(deep_backup)
    clear_restore_limiter()
    nested_backup = await restore_via_api(
        client, make_zip(deep_backup, compression=zipfile.ZIP_STORED)
    )
    assert nested_backup.status_code == 400, nested_backup.text
    assert "backup.json" in nested_backup.json()["detail"]
    assert "too deeply nested" in nested_backup.json()["detail"]

    # The boundary configuration still restores a valid 2-entry/no-media archive.
    clear_restore_limiter()
    valid_restore = await restore_via_api(client, archive_bytes)
    assert valid_restore.status_code == 200, valid_restore.text


async def test_full_backup_reports_orphan_uploads_without_leaking_paths(
    client, tmp_path, monkeypatch
):
    uploads = tmp_path / "uploads"
    monkeypatch.setenv("WT_UPLOADS_DIR", str(uploads))
    await register(client)
    asset = await create_asset(client, "Orphan Asset")
    await upload_image(client, asset["id"], "kept.png")
    await upload_document(client, "asset", asset["id"], "kept.pdf", "application/pdf", PDF_BYTES)
    orphan_image = uploads / ("e" * 32 + ".png")
    orphan_image.write_bytes(b"orphan-image-bytes")
    orphan_document = uploads / "documents" / ("f" * 32 + ".pdf")
    orphan_document.write_bytes(b"orphan-document-bytes")

    config = await client.get("/api/v1/backup/full/config")
    assert config.status_code == 200
    assert config.json()["orphan_upload_files"] == 2
    status = await client.get("/api/v1/backup/full/status")
    assert status.status_code == 200
    assert status.json() == {
        "ready": True,
        "issues": [],
        "orphan_upload_files": 2,
    }
    response = await client.get("/api/v1/backup/full")
    assert response.status_code == 200
    assert response.headers["x-wealthtracker-omitted-orphan-files"] == "2"
    entries = zip_entries(response.content)
    manifest = json.loads(entries["manifest.json"])
    assert len(manifest["warnings"]) == 1
    assert "2 unreferenced upload file(s)" in manifest["warnings"][0]
    joined = b"".join(entries.values())
    assert orphan_image.name.encode() not in joined
    assert orphan_document.name.encode() not in joined
    assert b"orphan-image-bytes" not in joined
    assert b"orphan-document-bytes" not in joined
    assert len([name for name in entries if name.startswith("uploads/")]) == 2

    # WT_UPLOADS_DIR itself being a symlink is resolved like upload services; counts stay
    # path-private and referenced media still downloads/restores normally.
    uploads_link = tmp_path / "uploads-link"
    uploads_link.symlink_to(uploads, target_is_directory=True)
    monkeypatch.setenv("WT_UPLOADS_DIR", str(uploads_link))
    symlink_config = await client.get("/api/v1/backup/full/config")
    assert symlink_config.status_code == 200
    assert symlink_config.json()["orphan_upload_files"] == 2
    symlink_status = await client.get("/api/v1/backup/full/status")
    assert symlink_status.status_code == 200
    assert symlink_status.json()["orphan_upload_files"] == 2
    symlink_download = await client.get("/api/v1/backup/full")
    assert symlink_download.status_code == 200
    assert symlink_download.headers["x-wealthtracker-omitted-orphan-files"] == "2"
    symlink_entries = zip_entries(symlink_download.content)
    symlink_joined = b"".join(symlink_entries.values())
    assert str(uploads_link).encode() not in symlink_joined
    assert str(uploads).encode() not in symlink_joined
    assert orphan_image.name.encode() not in symlink_joined
    assert orphan_document.name.encode() not in symlink_joined


async def test_full_restore_ambiguous_commit_preserves_committed_files(
    client, tmp_path, monkeypatch
):
    uploads = tmp_path / "uploads"
    monkeypatch.setenv("WT_UPLOADS_DIR", str(uploads))
    await register(client)
    asset = await create_asset(client, "Ambiguous Original")
    (await upload_image(client, asset["id"], "ambig.png"))[0]
    await upload_document(client, "asset", asset["id"], "ambig.pdf", "application/pdf", PDF_BYTES)
    archive_bytes, _ = await download_full_backup(client)
    await create_asset(client, "Ambiguous Marker")
    old_files = set(files_snapshot(uploads))

    original_commit = AsyncSession.commit
    state = {"raised": False}

    async def commit_then_drop(self):
        if not state["raised"]:
            state["raised"] = True
            await original_commit(self)
            raise RuntimeError("simulated connection drop after commit")
        return await original_commit(self)

    monkeypatch.setattr(AsyncSession, "commit", commit_then_drop)
    try:
        response = await restore_via_api(client, archive_bytes)
    finally:
        monkeypatch.setattr(AsyncSession, "commit", original_commit)
    assert state["raised"]
    assert response.status_code == 200, response.text
    assets = (await client.get("/api/v1/assets?status=all")).json()
    names = {row["name"] for row in assets}
    assert "Ambiguous Original" in names and "Ambiguous Marker" not in names
    restored_asset = next(row for row in assets if row["name"] == "Ambiguous Original")
    restored_images = (
        await client.get(f"/api/v1/assets/{restored_asset['id']}/images")
    ).json()
    assert len(restored_images) == 1
    assert (await client.get(restored_images[0]["url"])).content == PNG_BYTES
    restored_docs = (
        await client.get(f"/api/v1/assets/{restored_asset['id']}/documents")
    ).json()
    assert len(restored_docs) == 1
    assert (await client.get(restored_docs[0]["url"])).content == PDF_BYTES
    new_files = set(files_snapshot(uploads))
    assert len(new_files) == 2 and new_files.isdisjoint(old_files)


async def test_full_restore_rollback_failure_preserves_files_for_reconciliation(
    client, tmp_path, monkeypatch
):
    uploads = tmp_path / "uploads"
    monkeypatch.setenv("WT_UPLOADS_DIR", str(uploads))
    await register(client)
    asset = await create_asset(client, "Rollback Original")
    image = (await upload_image(client, asset["id"], "rb.png"))[0]
    await upload_document(client, "asset", asset["id"], "rb.pdf", "application/pdf", PDF_BYTES)
    archive_bytes, _ = await download_full_backup(client)
    await create_asset(client, "Rollback Marker")
    old_files = files_snapshot(uploads)
    old_assets = (await client.get("/api/v1/assets?status=all")).json()

    staging_paths: list[Path] = []
    original_mkdtemp = full_backup_service.tempfile.mkdtemp

    def tracking_mkdtemp(*args, **kwargs):
        path = original_mkdtemp(*args, **kwargs)
        staging_paths.append(Path(path))
        return path

    monkeypatch.setattr(full_backup_service.tempfile, "mkdtemp", tracking_mkdtemp)
    original_commit = AsyncSession.commit
    original_rollback = AsyncSession.rollback
    state = {"commit_failed": False}

    async def failing_commit(self):
        if not state["commit_failed"]:
            state["commit_failed"] = True
            raise RuntimeError("simulated commit failure")
        return await original_commit(self)

    async def failing_rollback(self):
        if state["commit_failed"]:
            raise RuntimeError("simulated rollback failure")
        return await original_rollback(self)

    monkeypatch.setattr(AsyncSession, "commit", failing_commit)
    monkeypatch.setattr(AsyncSession, "rollback", failing_rollback)
    try:
        response = await restore_via_api(client, archive_bytes)
    finally:
        monkeypatch.setattr(AsyncSession, "commit", original_commit)
        monkeypatch.setattr(AsyncSession, "rollback", original_rollback)

    assert response.status_code == 400, response.text
    detail = response.json()["detail"]
    assert "outcome unconfirmed" in detail
    assert "manual verification" in detail
    assert "no changes were saved" not in detail
    assert (await client.get("/api/v1/assets?status=all")).json() == old_assets
    assert (
        await client.get(f"/api/v1/assets/{asset['id']}/images")
    ).json()[0]["id"] == image["id"]
    current_files = files_snapshot(uploads)
    assert len(current_files) == len(old_files) + 2
    for name, data in old_files.items():
        assert current_files[name] == data
    failed_rows = (await client.get("/api/v1/activity?limit=100")).json()
    failed = [row for row in failed_rows if row["action"] == "household.full_restore_failed"]
    assert failed
    assert failed[-1]["summary"] == (
        "Full household backup restore outcome unconfirmed; manual verification is needed "
        "before retrying"
    )
    assert staging_paths and all(not path.exists() for path in staging_paths)


async def test_spool_upload_temp_cleaned_on_cancellation(tmp_path, monkeypatch):
    created: list[Path] = []
    original_mkstemp = full_backup_service.tempfile.mkstemp

    def tracking_mkstemp(*args, **kwargs):
        fd, name = original_mkstemp(*args, **kwargs)
        created.append(Path(name))
        return fd, name

    monkeypatch.setattr(full_backup_service.tempfile, "mkstemp", tracking_mkstemp)

    class CancelledUpload:
        async def read(self, _size: int) -> bytes:
            raise asyncio.CancelledError()

    with pytest.raises(asyncio.CancelledError):
        await full_backup_service.spool_upload_to_temp(
            CancelledUpload(), max_bytes=1024  # type: ignore[arg-type]
        )
    assert created and all(not path.exists() for path in created)


async def test_full_restore_commit_cancellation_preserves_committed_files(
    client, session, tmp_path, monkeypatch
):
    uploads = tmp_path / "uploads"
    monkeypatch.setenv("WT_UPLOADS_DIR", str(uploads))
    signup = await register(client)
    household_id = signup["user"]["household_id"]
    asset = await create_asset(client, "Cancel Commit Original")
    (await upload_image(client, asset["id"], "cancel.png"))[0]
    await upload_document(client, "asset", asset["id"], "cancel.pdf", "application/pdf", PDF_BYTES)
    archive_bytes, _ = await download_full_backup(client)
    await create_asset(client, "Cancel Commit Marker")
    old_files = set(files_snapshot(uploads))
    archive_path = tmp_path / "archive.zip"
    archive_path.write_bytes(archive_bytes)

    original_commit = AsyncSession.commit
    state = {"raised": False}

    async def commit_then_cancel(self):
        if not state["raised"]:
            state["raised"] = True
            await original_commit(self)
            raise asyncio.CancelledError()
        return await original_commit(self)

    monkeypatch.setattr(AsyncSession, "commit", commit_then_cancel)
    try:
        with pytest.raises(asyncio.CancelledError):
            await full_backup_service.restore_full_backup(
                session,
                household_id,
                archive_path,
                uploads_dir=uploads,
                settings=Settings(),
                actor="Asha",
            )
    finally:
        monkeypatch.setattr(AsyncSession, "commit", original_commit)
    assert state["raised"]
    assets = (await client.get("/api/v1/assets?status=all")).json()
    names = {row["name"] for row in assets}
    assert "Cancel Commit Original" in names and "Cancel Commit Marker" not in names
    restored_asset = next(row for row in assets if row["name"] == "Cancel Commit Original")
    restored_images = (
        await client.get(f"/api/v1/assets/{restored_asset['id']}/images")
    ).json()
    assert len(restored_images) == 1
    assert (await client.get(restored_images[0]["url"])).content == PNG_BYTES
    restored_docs = (
        await client.get(f"/api/v1/assets/{restored_asset['id']}/documents")
    ).json()
    assert len(restored_docs) == 1
    assert (await client.get(restored_docs[0]["url"])).content == PDF_BYTES
    new_files = set(files_snapshot(uploads))
    assert len(new_files) == 2 and new_files.isdisjoint(old_files)


async def test_full_restore_install_cancellation_cleans_new_files(
    client, session, tmp_path, monkeypatch
):
    uploads = tmp_path / "uploads"
    monkeypatch.setenv("WT_UPLOADS_DIR", str(uploads))
    signup = await register(client)
    household_id = signup["user"]["household_id"]
    asset = await create_asset(client, "Cancel Install Original")
    image = (await upload_image(client, asset["id"], "ci.png"))[0]
    await upload_document(client, "asset", asset["id"], "ci.pdf", "application/pdf", PDF_BYTES)
    archive_bytes, _ = await download_full_backup(client)
    await create_asset(client, "Cancel Install Marker")
    archive_path = tmp_path / "archive.zip"
    archive_path.write_bytes(archive_bytes)
    old_files = files_snapshot(uploads)
    old_assets = (await client.get("/api/v1/assets?status=all")).json()

    original_install = MediaRestorePlan.install

    def cancel_after_install(self):
        original_install(self)
        raise asyncio.CancelledError()

    monkeypatch.setattr(MediaRestorePlan, "install", cancel_after_install)
    with pytest.raises(asyncio.CancelledError):
        await full_backup_service.restore_full_backup(
            session,
            household_id,
            archive_path,
            uploads_dir=uploads,
            settings=Settings(),
            actor="Asha",
        )
    assert files_snapshot(uploads) == old_files
    assert (await client.get("/api/v1/assets?status=all")).json() == old_assets
    assert (
        await client.get(f"/api/v1/assets/{asset['id']}/images")
    ).json()[0]["id"] == image["id"]


async def test_full_backup_work_runs_off_event_loop_thread(
    client, tmp_path, monkeypatch
):
    uploads = tmp_path / "uploads"
    monkeypatch.setenv("WT_UPLOADS_DIR", str(uploads))
    await register(client)
    asset = await create_asset(client, "Thread Asset")
    await upload_image(client, asset["id"], "thread.png")
    await upload_document(client, "asset", asset["id"], "thread.pdf", "application/pdf", PDF_BYTES)
    main_thread = threading.get_ident()
    build_threads: list[int] = []
    validate_threads: list[int] = []
    original_write = full_backup_service._write_full_backup_zip
    original_validate = full_backup_service._validate_and_stage_archive

    def tracking_write(*args, **kwargs):
        build_threads.append(threading.get_ident())
        return original_write(*args, **kwargs)

    def tracking_validate(*args, **kwargs):
        validate_threads.append(threading.get_ident())
        return original_validate(*args, **kwargs)

    monkeypatch.setattr(full_backup_service, "_write_full_backup_zip", tracking_write)
    monkeypatch.setattr(full_backup_service, "_validate_and_stage_archive", tracking_validate)
    archive_bytes, _ = await download_full_backup(client)
    assert build_threads and all(thread != main_thread for thread in build_threads)
    clear_restore_limiter()
    restored = await restore_via_api(client, archive_bytes)
    assert restored.status_code == 200, restored.text
    assert validate_threads and all(thread != main_thread for thread in validate_threads)


async def test_full_restore_unknown_commit_state_preserves_new_files(
    client, tmp_path, monkeypatch
):
    uploads = tmp_path / "uploads"
    monkeypatch.setenv("WT_UPLOADS_DIR", str(uploads))
    await register(client)
    asset = await create_asset(client, "Unknown Original")
    image = (await upload_image(client, asset["id"], "unknown.png"))[0]
    doc = (
        await upload_document(client, "asset", asset["id"], "unknown.pdf", "application/pdf", PDF_BYTES)
    )[0]
    archive_bytes, _ = await download_full_backup(client)
    await create_asset(client, "Unknown Marker")
    old_files = files_snapshot(uploads)
    old_assets = (await client.get("/api/v1/assets?status=all")).json()

    original_commit = AsyncSession.commit
    state = {"failed": False}

    async def failing_commit(self):
        if not state["failed"]:
            state["failed"] = True
            raise RuntimeError("simulated commit failure")
        return await original_commit(self)

    def unavailable_probe():
        raise RuntimeError("simulated probe connection failure")

    original_probe = export_import_service.session_factory
    monkeypatch.setattr(AsyncSession, "commit", failing_commit)
    monkeypatch.setattr(export_import_service, "session_factory", unavailable_probe)
    try:
        response = await restore_via_api(client, archive_bytes)
    finally:
        monkeypatch.setattr(AsyncSession, "commit", original_commit)
        monkeypatch.setattr(export_import_service, "session_factory", original_probe)
    assert response.status_code == 400, response.text
    assert "restore completion could not be confirmed" in response.json()["detail"]
    assert (await client.get("/api/v1/assets?status=all")).json() == old_assets
    assert (
        await client.get(f"/api/v1/assets/{asset['id']}/images")
    ).json()[0]["id"] == image["id"]
    assert (
        await client.get(f"/api/v1/assets/{asset['id']}/documents")
    ).json()[0]["id"] == doc["id"]
    current_files = files_snapshot(uploads)
    assert len(current_files) == len(old_files) + 2
    for name, data in old_files.items():
        assert current_files[name] == data
    failed_rows = (await client.get("/api/v1/activity?limit=100")).json()
    failed = [row for row in failed_rows if row["action"] == "household.full_restore_failed"]
    assert failed
    assert failed[-1]["summary"] == (
        "Full household backup restore outcome unconfirmed; manual verification is needed "
        "before retrying"
    )
    assert "no changes were saved" not in failed[-1]["summary"]


async def test_full_restore_retries_commit_probe_until_late_commit_is_visible(
    client, tmp_path, monkeypatch
):
    uploads = tmp_path / "uploads"
    monkeypatch.setenv("WT_UPLOADS_DIR", str(uploads))
    await register(client)
    asset = await create_asset(client, "Late Commit Original")
    (await upload_image(client, asset["id"], "late.png"))[0]
    await upload_document(client, "asset", asset["id"], "late.pdf", "application/pdf", PDF_BYTES)
    archive_bytes, _ = await download_full_backup(client)
    await create_asset(client, "Late Commit Marker")
    old_files = set(files_snapshot(uploads))

    original_commit = AsyncSession.commit
    state = {"raised": False}

    async def commit_then_drop(self):
        if not state["raised"]:
            state["raised"] = True
            await original_commit(self)
            raise RuntimeError("simulated late commit acknowledgement failure")
        return await original_commit(self)

    original_probe = export_import_service._probe_restore_commit_once
    probe_calls = {"count": 0}

    async def first_probe_misses(*args, **kwargs):
        probe_calls["count"] += 1
        if probe_calls["count"] == 1:
            return False
        return await original_probe(*args, **kwargs)

    monkeypatch.setattr(AsyncSession, "commit", commit_then_drop)
    monkeypatch.setattr(
        export_import_service, "_probe_restore_commit_once", first_probe_misses
    )
    monkeypatch.setattr(export_import_service, "_COMMIT_PROBE_DELAY_SECONDS", 0.001)
    try:
        response = await restore_via_api(client, archive_bytes)
    finally:
        monkeypatch.setattr(AsyncSession, "commit", original_commit)
        monkeypatch.setattr(
            export_import_service, "_probe_restore_commit_once", original_probe
        )
    assert state["raised"]
    assert response.status_code == 200, response.text
    assert probe_calls["count"] >= 2
    assets = (await client.get("/api/v1/assets?status=all")).json()
    names = {row["name"] for row in assets}
    assert "Late Commit Original" in names and "Late Commit Marker" not in names
    restored_asset = next(row for row in assets if row["name"] == "Late Commit Original")
    restored_images = (
        await client.get(f"/api/v1/assets/{restored_asset['id']}/images")
    ).json()
    assert len(restored_images) == 1
    assert (await client.get(restored_images[0]["url"])).content == PNG_BYTES
    new_files = set(files_snapshot(uploads))
    assert len(new_files) == 2 and new_files.isdisjoint(old_files)
    actions = await activity_actions(client)
    assert "household.full_restore_completed" in actions
    assert "household.full_restore_failed" not in actions


async def test_full_restore_probe_never_confirms_preserves_files_with_unconfirmed_audit(
    client, tmp_path, monkeypatch
):
    uploads = tmp_path / "uploads"
    monkeypatch.setenv("WT_UPLOADS_DIR", str(uploads))
    await register(client)
    asset = await create_asset(client, "Never Confirmed Original")
    await upload_image(client, asset["id"], "never.png")
    await upload_document(
        client, "asset", asset["id"], "never.pdf", "application/pdf", PDF_BYTES
    )
    archive_bytes, _ = await download_full_backup(client)
    await create_asset(client, "Never Confirmed Marker")
    old_files = files_snapshot(uploads)

    original_commit = AsyncSession.commit
    state = {"raised": False}

    async def commit_then_drop(self):
        if not state["raised"]:
            state["raised"] = True
            await original_commit(self)
            raise RuntimeError("simulated lost commit acknowledgement")
        return await original_commit(self)

    async def probe_never_visible(*args, **kwargs):
        # A false-negative fresh-session probe must not delete files for a commit that
        # actually persisted: the ended transaction marks the outcome unconfirmed.
        return False

    original_probe = export_import_service._probe_restore_commit_once
    monkeypatch.setattr(AsyncSession, "commit", commit_then_drop)
    monkeypatch.setattr(
        export_import_service, "_probe_restore_commit_once", probe_never_visible
    )
    monkeypatch.setattr(export_import_service, "_COMMIT_PROBE_DELAY_SECONDS", 0.001)
    try:
        response = await restore_via_api(client, archive_bytes)
    finally:
        monkeypatch.setattr(AsyncSession, "commit", original_commit)
        monkeypatch.setattr(
            export_import_service, "_probe_restore_commit_once", original_probe
        )
    assert state["raised"]
    assert response.status_code == 400, response.text
    assert "outcome unconfirmed" in response.json()["detail"]
    assert "manual verification" in response.json()["detail"]

    # The commit did persist; every committed row still has its installed file (no dangling
    # rows) and both old and new files were preserved for reconciliation.
    assets = (await client.get("/api/v1/assets?status=all")).json()
    names = {row["name"] for row in assets}
    assert "Never Confirmed Original" in names and "Never Confirmed Marker" not in names
    restored_asset = next(row for row in assets if row["name"] == "Never Confirmed Original")
    restored_images = (
        await client.get(f"/api/v1/assets/{restored_asset['id']}/images")
    ).json()
    restored_docs = (
        await client.get(f"/api/v1/assets/{restored_asset['id']}/documents")
    ).json()
    assert len(restored_images) == 1 and len(restored_docs) == 1
    assert (await client.get(restored_images[0]["url"])).content == PNG_BYTES
    assert (await client.get(restored_docs[0]["url"])).content == PDF_BYTES
    current_files = files_snapshot(uploads)
    assert len(current_files) == len(old_files) + 2
    for name, data in old_files.items():
        assert current_files[name] == data
    failed_rows = (await client.get("/api/v1/activity?limit=100")).json()
    failed = [row for row in failed_rows if row["action"] == "household.full_restore_failed"]
    assert failed
    assert failed[-1]["summary"] == (
        "Full household backup restore outcome unconfirmed; manual verification is needed "
        "before retrying"
    )
    assert "no changes were saved" not in failed[-1]["summary"]


async def test_full_backup_workers_run_without_open_request_transaction(
    client, tmp_path, monkeypatch
):
    uploads = tmp_path / "uploads"
    monkeypatch.setenv("WT_UPLOADS_DIR", str(uploads))
    await register(client)
    asset = await create_asset(client, "No Open Transaction Asset")
    await upload_image(client, asset["id"], "txn.png")
    await upload_document(client, "asset", asset["id"], "txn.pdf", "application/pdf", PDF_BYTES)
    archive_bytes, _ = await download_full_backup(client)

    tracked_sessions: list[AsyncSession] = []

    async def tracked_get_session():
        async with session_factory()() as tracked:
            tracked_sessions.append(tracked)
            yield tracked

    preflight_transactions: list[bool] = []
    build_transactions: list[bool] = []
    validate_transactions: list[bool] = []
    install_transactions: list[bool] = []

    original_preflight = full_backup_service._preflight_backup_inputs
    original_write = full_backup_service._write_full_backup_zip
    original_validate = full_backup_service._validate_and_stage_archive
    original_install = MediaRestorePlan.install

    def tracking_preflight(*args, **kwargs):
        assert tracked_sessions
        preflight_transactions.append(tracked_sessions[-1].in_transaction())
        return original_preflight(*args, **kwargs)

    def tracking_write(*args, **kwargs):
        assert tracked_sessions
        build_transactions.append(tracked_sessions[-1].in_transaction())
        return original_write(*args, **kwargs)

    def tracking_validate(*args, **kwargs):
        assert tracked_sessions
        validate_transactions.append(tracked_sessions[-1].in_transaction())
        return original_validate(*args, **kwargs)

    def tracking_install(self):
        assert tracked_sessions
        install_transactions.append(tracked_sessions[-1].in_transaction())
        return original_install(self)

    monkeypatch.setattr(full_backup_service, "_preflight_backup_inputs", tracking_preflight)
    monkeypatch.setattr(full_backup_service, "_write_full_backup_zip", tracking_write)
    monkeypatch.setattr(full_backup_service, "_validate_and_stage_archive", tracking_validate)
    monkeypatch.setattr(MediaRestorePlan, "install", tracking_install)
    app.dependency_overrides[get_session] = tracked_get_session
    try:
        status_response = await client.get("/api/v1/backup/full/status")
        assert status_response.status_code == 200, status_response.text
        assert status_response.json()["ready"] is True
        download_response = await client.get("/api/v1/backup/full")
        assert download_response.status_code == 200, download_response.text
        assert download_response.headers["x-wealthtracker-omitted-orphan-files"] == "0"
        restored = await restore_via_api(client, archive_bytes)
        assert restored.status_code == 200, restored.text
    finally:
        app.dependency_overrides.pop(get_session, None)

    assert preflight_transactions and all(value is False for value in preflight_transactions)
    assert build_transactions and all(value is False for value in build_transactions)
    assert validate_transactions and all(value is False for value in validate_transactions)
    assert install_transactions and all(value is False for value in install_transactions)


async def test_full_backup_build_and_preflight_reject_too_deeply_nested_ledger_json(
    client, session, tmp_path, monkeypatch
):
    uploads = tmp_path / "uploads"
    monkeypatch.setenv("WT_UPLOADS_DIR", str(uploads))
    await register(client)
    await create_asset(client, "Deep Details Asset")
    asset_row = await session.scalar(select(Asset).where(Asset.name == "Deep Details Asset"))
    assert asset_row is not None
    nested: dict = {}
    current = nested
    for _ in range(500):
        child: dict = {}
        current["child"] = child
        current = child
    asset_row.details = nested
    await session.commit()

    status_response = await client.get("/api/v1/backup/full/status")
    assert status_response.status_code == 200
    status_body = status_response.json()
    assert status_body["ready"] is False
    assert status_body["issues"]
    assert "too deeply nested" in status_body["issues"][0]
    assert "64" in status_body["issues"][0]

    download = await client.get("/api/v1/backup/full")
    assert download.status_code == 400, download.text
    detail = download.json()["detail"]
    assert "too deeply nested" in detail and "64" in detail

    # Normal shallow data still builds and round-trips.
    asset_row.details = {}
    await session.commit()
    archive_bytes, _ = await download_full_backup(client)
    clear_restore_limiter()
    restored = await restore_via_api(client, archive_bytes)
    assert restored.status_code == 200, restored.text


async def test_full_backup_prescan_accepts_literal_65535_eocd_entries_without_zip64(
    client, tmp_path, monkeypatch
):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_STORED, allowZip64=True) as archive:
        for index in range(65_535):
            archive.writestr(f"entry-{index:05d}", b"")
    raw = buffer.getvalue()
    eocd = raw.rfind(b"PK\x05\x06")
    assert eocd >= 0
    entries_disk, entries_total = struct.unpack_from("<HH", raw, eocd + 8)
    assert (entries_disk, entries_total) == (0xFFFF, 0xFFFF)
    assert raw[eocd - 20 : eocd - 16] != b"PK\x06\x07"

    archive_file = tmp_path / "literal-65535.zip"
    archive_file.write_bytes(raw)
    settings = Settings(_env_file=None, full_backup_max_files=70_000)
    assert (
        full_backup_service._prescan_zip_central_directory(archive_file, settings) == 65_535
    )
    lower_settings = Settings(_env_file=None, full_backup_max_files=65_534)
    with pytest.raises(full_backup_service.FullBackupLimitError):
        full_backup_service._prescan_zip_central_directory(archive_file, lower_settings)

    # Through the API the same Python-zipfile archive passes the EOCD/Zip64 pre-scan and is
    # rejected only by normal entry/manifest validation (never invalid Zip64 metadata).
    monkeypatch.setenv("WT_FULL_BACKUP_MAX_FILES", "70000")
    await register(client)
    clear_restore_limiter()
    response = await restore_via_api(client, raw)
    assert response.status_code == 400, response.text
    detail = response.json()["detail"]
    assert "Zip64" not in detail
    assert "unexpected archive entry" in detail


async def test_restore_full_openapi_documents_multipart_schema_and_error_responses():
    schema = app.openapi()
    operation = schema["paths"]["/api/v1/restore/full"]["post"]
    request_body = operation["requestBody"]
    assert request_body["required"] is True
    multipart = request_body["content"]["multipart/form-data"]["schema"]
    assert multipart["required"] == ["file", "confirmation", "password"]
    assert multipart["properties"]["file"]["type"] == "string"
    assert multipart["properties"]["file"]["format"] == "binary"
    assert multipart["properties"]["confirmation"]["type"] == "string"
    assert multipart["properties"]["confirmation"]["enum"] == ["REPLACE"]
    assert multipart["properties"]["password"]["type"] == "string"
    assert multipart["properties"]["password"]["format"] == "password"
    for status_code in ("400", "401", "403", "413", "415", "422", "429"):
        assert status_code in operation["responses"]


async def test_full_backup_download_path_has_same_origin_frame_headers_for_success_and_errors(
    client, tmp_path, monkeypatch
):
    uploads = tmp_path / "uploads"
    monkeypatch.setenv("WT_UPLOADS_DIR", str(uploads))

    anonymous = await client.get("/api/v1/backup/full")
    assert anonymous.status_code == 401
    assert anonymous.headers["x-frame-options"] == "SAMEORIGIN"
    assert anonymous.headers["cache-control"] == "no-store"

    # Only the download endpoint itself is frame-allowed; sibling/other paths stay DENY.
    sibling = await client.get("/api/v1/backup/full/config")
    assert sibling.status_code == 401
    assert sibling.headers["x-frame-options"] == "DENY"
    other = await client.get("/api/v1/networth")
    assert other.status_code == 401
    assert other.headers["x-frame-options"] == "DENY"

    await register(client)
    asset = await create_asset(client, "Framed Download Asset")
    await upload_image(client, asset["id"], "framed.png")
    success = await client.get("/api/v1/backup/full")
    assert success.status_code == 200
    assert success.headers["x-frame-options"] == "SAMEORIGIN"

    # Route-generated 413 still gets the same framing exception.
    monkeypatch.setenv("WT_FULL_BACKUP_MAX_FILES", "2")
    limited = await client.get("/api/v1/backup/full")
    assert limited.status_code == 413, limited.text
    assert limited.headers["x-frame-options"] == "SAMEORIGIN"
    monkeypatch.delenv("WT_FULL_BACKUP_MAX_FILES")

    # Unhandled 500 is converted by the security middleware with headers intact.
    async def boom(*args, **kwargs):
        raise RuntimeError("simulated full backup route failure")

    monkeypatch.setattr(full_backup_service, "build_full_backup", boom)
    failed = await client.get("/api/v1/backup/full")
    assert failed.status_code == 500
    error_body = failed.json()
    assert error_body["error"]["code"] == "internal_error"
    assert error_body["error"]["message"] == "Internal server error"
    assert error_body["detail"] == "Internal server error"
    assert error_body["error"]["request_id"] == failed.headers["x-request-id"]
    assert "RuntimeError" not in failed.text and "simulated" not in failed.text
    assert failed.headers["x-frame-options"] == "SAMEORIGIN"
    assert failed.headers["cache-control"] == "no-store"

    # Restore path (and CSRF 403) remains unframeable.
    restore_denied = await client.post("/api/v1/restore/full")
    assert restore_denied.status_code == 403
    assert restore_denied.headers["x-frame-options"] == "DENY"


def _synthetic_zip_with_central_dir(cd: bytes, declared_entries: int) -> bytes:
    eocd = struct.pack(
        "<4sHHHHIIH",
        b"PK\x05\x06",
        0,
        0,
        declared_entries,
        declared_entries,
        len(cd),
        0,
        0,
    )
    return cd + eocd


async def test_full_backup_prescan_scans_actual_central_directory_records(
    client, tmp_path, monkeypatch
):
    uploads = tmp_path / "uploads"
    monkeypatch.setenv("WT_UPLOADS_DIR", str(uploads))
    await register(client)
    snapshot = files_snapshot(uploads)

    record_header = bytearray(46)
    record_header[0:4] = b"PK\x01\x02"
    struct.pack_into("<H", record_header, 28, 1)  # one-byte non-empty filename
    record = bytes(record_header) + b"a"
    crafted = _synthetic_zip_with_central_dir(record * 50_000, declared_entries=10_000)

    original_zipfile = full_backup_service.zipfile.ZipFile
    zipfile_calls: list[object] = []

    def tracking_zipfile(*args, **kwargs):
        zipfile_calls.append((args, kwargs))
        return original_zipfile(*args, **kwargs)

    monkeypatch.setattr(full_backup_service.zipfile, "ZipFile", tracking_zipfile)

    clear_restore_limiter()
    response = await restore_via_api(client, crafted)
    assert response.status_code == 400, response.text
    assert "central directory" in response.json()["detail"]
    assert "more entries than declared" in response.json()["detail"]
    assert zipfile_calls == []
    assert files_snapshot(uploads) == snapshot

    # A high configured file limit still rejects actual CD records beyond declared count.
    monkeypatch.setenv("WT_FULL_BACKUP_MAX_FILES", "100000")
    clear_restore_limiter()
    high_limit = await restore_via_api(client, crafted)
    assert high_limit.status_code == 400, high_limit.text
    assert "central directory" in high_limit.json()["detail"]
    assert zipfile_calls == []
    assert files_snapshot(uploads) == snapshot

    # Malformed signature, truncated/extra record length and trailing bytes are rejected
    # pre-ZipFile as malformed central directory data.
    bad_signature = _synthetic_zip_with_central_dir(b"BAD!" + b"\x00" * 42, 1)
    too_long_record = bytearray(b"PK\x01\x02" + b"\x00" * 42)
    struct.pack_into("<H", too_long_record, 28, 200)
    truncated = _synthetic_zip_with_central_dir(bytes(too_long_record), 1)
    trailing = _synthetic_zip_with_central_dir(record + b"\x00", 1)
    for bad in (bad_signature, truncated, trailing):
        clear_restore_limiter()
        rejected = await restore_via_api(client, bad)
        assert rejected.status_code == 400, rejected.text
        assert "central directory" in rejected.json()["detail"]
        assert files_snapshot(uploads) == snapshot
    assert zipfile_calls == []


async def test_full_backup_prescan_accepts_valid_zip64_archive(
    client, tmp_path, monkeypatch
):
    uploads = tmp_path / "uploads"
    monkeypatch.setenv("WT_UPLOADS_DIR", str(uploads))
    archive_bytes = await _valid_archive(client, tmp_path, monkeypatch)
    eocd = _eocd_offset(archive_bytes)
    (disk_no, cd_disk, entries_disk, entries_total, cd_size, cd_offset, _) = (
        struct.unpack_from("<HHHHIIH", archive_bytes, eocd + 4)
    )
    assert disk_no == 0 and cd_disk == 0 and entries_disk == entries_total

    zip64_record = bytearray(56)
    struct.pack_into("<4sQ", zip64_record, 0, b"PK\x06\x06", 44)
    struct.pack_into(
        "<HHIIQQQQ",
        zip64_record,
        12,
        45,
        45,
        0,
        0,
        entries_total,
        entries_total,
        cd_size,
        cd_offset,
    )
    locator = struct.pack("<4sIQI", b"PK\x06\x07", 0, eocd, 1)
    sentinel_eocd = bytearray(22)
    struct.pack_into(
        "<4sHHHHIIH",
        sentinel_eocd,
        0,
        b"PK\x05\x06",
        0,
        0,
        0xFFFF,
        0xFFFF,
        0xFFFFFFFF,
        0xFFFFFFFF,
        0,
    )
    wrapped = archive_bytes[:eocd] + bytes(zip64_record) + locator + bytes(sentinel_eocd)
    path = tmp_path / "valid-zip64.zip"
    path.write_bytes(wrapped)
    assert (
        full_backup_service._prescan_zip_central_directory(path, Settings(_env_file=None))
        == entries_total
    )
    clear_restore_limiter()
    restored = await restore_via_api(client, wrapped)
    assert restored.status_code == 200, restored.text


async def test_full_restore_dbapi_commit_failure_after_real_commit_preserves_files(
    client, tmp_path, monkeypatch
):
    uploads = tmp_path / "uploads"
    monkeypatch.setenv("WT_UPLOADS_DIR", str(uploads))
    await register(client)
    asset = await create_asset(client, "DBAPI Commit Original")
    await upload_image(client, asset["id"], "dbapi.png")
    await upload_document(
        client, "asset", asset["id"], "dbapi.pdf", "application/pdf", PDF_BYTES
    )
    archive_bytes, _ = await download_full_backup(client)
    await create_asset(client, "DBAPI Commit Marker")
    old_files = files_snapshot(uploads)

    original_do_commit = DefaultDialect.do_commit
    state = {"raised": False}

    def do_commit_then_raise(self, dbapi_connection):
        # Perform the real DBAPI commit and then fail, leaving SQLAlchemy believing the
        # transaction may still be active (the exact ambiguity the handler must not trust).
        original_do_commit(self, dbapi_connection)
        if not state["raised"]:
            state["raised"] = True
            raise RuntimeError("simulated DBAPI commit failure after real commit")

    async def probe_initially_and_later_false(*args, **kwargs):
        return False

    original_probe = export_import_service._probe_restore_commit_once
    monkeypatch.setattr(SQLiteDialect_aiosqlite, "do_commit", do_commit_then_raise)
    monkeypatch.setattr(
        export_import_service, "_probe_restore_commit_once", probe_initially_and_later_false
    )
    monkeypatch.setattr(export_import_service, "_COMMIT_PROBE_DELAY_SECONDS", 0.001)
    try:
        response = await restore_via_api(client, archive_bytes)
    finally:
        monkeypatch.setattr(
            export_import_service, "_probe_restore_commit_once", original_probe
        )
        monkeypatch.setattr(SQLiteDialect_aiosqlite, "do_commit", original_do_commit)
    assert state["raised"]
    assert response.status_code == 400, response.text
    detail = response.json()["detail"]
    assert "outcome unconfirmed" in detail
    assert "manual verification" in detail

    # The DBAPI commit persisted restored rows; files were preserved so no row dangles.
    assets = (await client.get("/api/v1/assets?status=all")).json()
    names = {row["name"] for row in assets}
    assert "DBAPI Commit Original" in names and "DBAPI Commit Marker" not in names
    restored_asset = next(row for row in assets if row["name"] == "DBAPI Commit Original")
    restored_images = (
        await client.get(f"/api/v1/assets/{restored_asset['id']}/images")
    ).json()
    restored_docs = (
        await client.get(f"/api/v1/assets/{restored_asset['id']}/documents")
    ).json()
    assert len(restored_images) == 1 and len(restored_docs) == 1
    assert (await client.get(restored_images[0]["url"])).content == PNG_BYTES
    assert (await client.get(restored_docs[0]["url"])).content == PDF_BYTES
    current_files = files_snapshot(uploads)
    assert len(current_files) == len(old_files) + 2
    for name, data in old_files.items():
        assert current_files[name] == data

    failed_rows = (await client.get("/api/v1/activity?limit=100")).json()
    failed = [row for row in failed_rows if row["action"] == "household.full_restore_failed"]
    assert failed
    assert failed[-1]["summary"] == (
        "Full household backup restore outcome unconfirmed; manual verification is needed "
        "before retrying"
    )
    assert "no changes were saved" not in failed[-1]["summary"]
