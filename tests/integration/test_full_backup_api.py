"""Full household ZIP backup/restore (ledger JSON + uploaded images/documents) tests."""

from __future__ import annotations

import hashlib
import io
import json
import re
import stat
import warnings
import zipfile
from pathlib import Path

import httpx
import pytest
from httpx import ASGITransport
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.auth.passwords import hash_password
from wealthtracker.config import Settings
from wealthtracker.main import app
from wealthtracker.models import (
    AssetImage,
    EntityDocument,
    Household,
    Owner,
    User,
)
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
        json={"name": "Backup Reader", "scopes": ["wealth:read"]},
        headers=csrf(client),
    )
    assert created_token.status_code == 200, created_token.text
    agent_secret = created_token.json()["token"]
    session_cookie = client.cookies.get("wt_session")
    assert session_cookie

    asset = await create_asset(client, "Backup Ring")
    image = (await upload_image(client, asset["id"], "ring.png"))[0]
    asset_doc = (
        await upload_document(client, "asset", asset["id"], "deed.pdf", "application/pdf", PDF_BYTES)
    )[0]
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
        assert (await client.get(restored_images[0]["url"])).content == PNG_BYTES

        restored_docs = (
            await client.get(f"/api/v1/assets/{restored_asset['id']}/documents")
        ).json()
        assert len(restored_docs) == 1
        assert restored_docs[0]["id"] != asset_doc["id"]
        assert restored_docs[0]["original_name"] == "deed.pdf"
        assert restored_docs[0]["content_type"] == "application/pdf"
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


async def test_full_restore_rejects_manifest_checksum_and_media_mismatches(client, tmp_path, monkeypatch):
    uploads = tmp_path / "uploads"
    archive_bytes = await _valid_archive(client, tmp_path, monkeypatch)
    base_entries = zip_entries(archive_bytes)
    image_path = next(path for path in base_entries if path.startswith("uploads/"))
    snapshot = files_snapshot(uploads)
    original_assets = (await client.get("/api/v1/assets?status=all")).json()

    async def expect_rejected(bad: bytes, status: int, fragment: str) -> None:
        clear_restore_limiter()
        response = await restore_via_api(client, bad)
        assert response.status_code == status, response.text
        assert fragment.lower() in response.json()["detail"].lower(), response.text
        assert files_snapshot(uploads) == snapshot
        assert (await client.get("/api/v1/assets?status=all")).json() == original_assets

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
    await expect_rejected(make_zip(extra_media), 400, "do not match the manifest entry")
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


async def test_full_restore_rolls_back_db_and_files_on_commit_failure(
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
        assert response.status_code == 400, response.text
        assert "import failed; no changes were saved" in response.json()["detail"]
    finally:
        monkeypatch.setattr(AsyncSession, "commit", original_commit)

    assert files_snapshot(uploads) == old_files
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
    assert "household.full_restore_failed" in await activity_actions(client)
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
