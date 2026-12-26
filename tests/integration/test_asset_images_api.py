"""Asset image upload/validation/limits/tenant isolation/serving/export tests."""

from __future__ import annotations

import re
import stat

import httpx
import pytest
from httpx import ASGITransport
from sqlalchemy import select

from wealthtracker.auth.passwords import hash_password
from wealthtracker.config import Settings
from wealthtracker.main import app
from wealthtracker.models import AssetImage, Household, User
from wealthtracker.services import asset_images as image_service

PASSWORD = "WealthLedger#2026"
PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"fake-png-payload" * 4
JPEG_BYTES = b"\xff\xd8\xff\xe0" + b"fake-jpeg-payload" * 4
WEBP_BYTES = b"RIFF" + (24).to_bytes(4, "little") + b"WEBP" + b"VP8 " + b"payload" * 2
UUID_NAME = re.compile(r"^[0-9a-f]{32}\.(jpg|png|webp)$")


async def register(client: httpx.AsyncClient, email: str = "images@example.com") -> dict:
    response = await client.post(
        "/api/v1/auth/register",
        json={
            "household_name": "Image Household",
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
        json={
            "category": "jewellery",
            "name": name,
            "details": {"metal_type": "gold", "quality": "22K", "weight_gms": 5},
        },
        headers=csrf(client),
    )
    assert response.status_code == 200, response.text
    return response.json()


async def upload(
    client: httpx.AsyncClient,
    asset_id: int,
    files: list[tuple[str, str, str, bytes]],
    *,
    headers: dict[str, str] | None = None,
):
    multipart = [("files", (name, data, content_type)) for name, content_type, _, data in files]
    request_headers = csrf(client) if headers is None else headers
    return await client.post(
        f"/api/v1/assets/{asset_id}/images",
        files=multipart,
        headers=request_headers,
    )


async def test_image_upload_list_serve_delete_and_headers(client, tmp_path, monkeypatch):
    monkeypatch.setenv("WT_UPLOADS_DIR", str(tmp_path))
    await register(client)
    asset = await create_asset(client)
    config = await client.get("/api/v1/uploads/config")
    assert config.status_code == 200
    assert config.json() == {
        "upload_max_images_per_asset": 5,
        "upload_max_image_bytes": 5 * 1024 * 1024,
    }

    uploaded = await upload(
        client,
        asset["id"],
        [
            ("ring.png", "image/png", "ring.png", PNG_BYTES),
            ("ring.jpg", "image/jpeg", "ring.jpg", JPEG_BYTES),
        ],
    )
    assert uploaded.status_code == 200, uploaded.text
    rows = uploaded.json()
    assert len(rows) == 2
    assert [row["original_name"] for row in rows] == ["ring.png", "ring.jpg"]
    assert [row["content_type"] for row in rows] == ["image/png", "image/jpeg"]
    assert [row["size_bytes"] for row in rows] == [len(PNG_BYTES), len(JPEG_BYTES)]
    assert [row["sort_order"] for row in rows] == [1, 2]
    assert all(row["url"].startswith(f"/api/v1/assets/{asset['id']}/images/") for row in rows)
    assert all("filename" not in row for row in rows)
    stored = sorted(path.name for path in tmp_path.iterdir())
    assert len(stored) == 2
    assert all(UUID_NAME.fullmatch(name) for name in stored)
    assert PNG_BYTES in [path.read_bytes() for path in tmp_path.iterdir()]
    assert stat.S_IMODE(tmp_path.stat().st_mode) == 0o700
    assert all(stat.S_IMODE(path.stat().st_mode) == 0o600 for path in tmp_path.iterdir())

    listed = await client.get(f"/api/v1/assets/{asset['id']}/images")
    assert listed.status_code == 200
    assert [row["id"] for row in listed.json()] == [row["id"] for row in rows]

    served = await client.get(rows[0]["url"])
    assert served.status_code == 200
    assert served.content == PNG_BYTES
    assert served.headers["content-type"] == "image/png"
    assert served.headers["x-content-type-options"] == "nosniff"
    assert "no-store" in served.headers["cache-control"]
    assert "private" in served.headers["cache-control"] or "no-store" in served.headers["cache-control"]
    assert served.headers["content-disposition"].startswith("inline")

    deleted = await client.delete(
        f"/api/v1/assets/{asset['id']}/images/{rows[0]['id']}", headers=csrf(client)
    )
    assert deleted.status_code == 200, deleted.text
    assert deleted.json() == {"status": "removed"}
    assert len(list(tmp_path.iterdir())) == 1
    assert (await client.get(rows[0]["url"])).status_code == 404
    remaining = (await client.get(f"/api/v1/assets/{asset['id']}/images")).json()
    assert [row["id"] for row in remaining] == [rows[1]["id"]]

    activity = (await client.get("/api/v1/activity?limit=100")).json()
    assert any(item["action"] == "asset.image_uploaded" for item in activity)
    assert any(item["action"] == "asset.image_removed" for item in activity)


async def test_image_validation_limits_and_cleanup(client, session, tmp_path, monkeypatch):
    monkeypatch.setenv("WT_UPLOADS_DIR", str(tmp_path))
    await register(client)
    asset = await create_asset(client)

    cases = [
        (("bad.svg", "image/svg+xml", "bad.svg", b"<svg></svg>"), 415),
        (("fake.png", "image/png", "fake.png", b"<html>not an image</html>"), 415),
        (("wrong.jpg", "image/jpeg", "wrong.jpg", PNG_BYTES), 400),
        (("empty.png", "image/png", "empty.png", b""), 400),
    ]
    for file_info, status in cases:
        response = await upload(client, asset["id"], [file_info])
        assert response.status_code == status, (file_info[0], response.text)
    assert list(tmp_path.iterdir()) == []

    # Per-file size limit.
    monkeypatch.setenv("WT_UPLOAD_MAX_IMAGE_BYTES", "1024")
    too_big = await upload(
        client,
        asset["id"],
        [("big.png", "image/png", "big.png", b"\x89PNG\r\n\x1a\n" + b"x" * 2000)],
    )
    assert too_big.status_code == 413
    assert list(tmp_path.iterdir()) == []
    monkeypatch.delenv("WT_UPLOAD_MAX_IMAGE_BYTES")

    # Up to 5 images; a batch that would exceed the cap is rejected atomically.
    five = await upload(
        client,
        asset["id"],
        [(f"p{i}.webp", "image/webp", f"p{i}.webp", WEBP_BYTES) for i in range(5)],
    )
    assert five.status_code == 200, five.text
    assert len(list(tmp_path.iterdir())) == 5
    sixth = await upload(
        client,
        asset["id"],
        [("sixth.png", "image/png", "sixth.png", PNG_BYTES)],
    )
    assert sixth.status_code == 400
    assert len(list(tmp_path.iterdir())) == 5

    # Unsafe stored filenames never escape the uploads directory.
    row = await session.scalar(
        select(AssetImage).where(AssetImage.asset_id == asset["id"]).limit(1)
    )
    assert row is not None
    row.filename = "../escaped.png"
    await session.commit()
    escaped = await client.get(f"/api/v1/assets/{asset['id']}/images/{row.id}/content")
    assert escaped.status_code == 404

    # Orphan cleanup removes only app-named UUID files without metadata.
    stray = tmp_path / ("a" * 32 + ".png")
    keep = tmp_path / "notes.txt"
    stray.write_bytes(PNG_BYTES)
    keep.write_text("keep me")
    removed = await image_service.cleanup_orphan_files(session, uploads_dir=tmp_path)
    # The corrupted row's original UUID file is now also an orphan.
    assert removed == 2
    assert not stray.exists()
    assert keep.exists()
    assert len(list(tmp_path.iterdir())) == 5


async def test_image_auth_csrf_tenant_isolation_and_bearer(client, session, tmp_path, monkeypatch):
    monkeypatch.setenv("WT_UPLOADS_DIR", str(tmp_path))
    await register(client)
    asset = await create_asset(client)
    uploaded = await upload(
        client, asset["id"], [("ring.png", "image/png", "ring.png", PNG_BYTES)]
    )
    assert uploaded.status_code == 200
    image = uploaded.json()[0]

    # Cookie writes require CSRF; unauthenticated requests are rejected.
    no_csrf = await upload(
        client, asset["id"], [("x.png", "image/png", "x.png", PNG_BYTES)], headers={}
    )
    assert no_csrf.status_code == 403
    anonymous = httpx.AsyncClient(transport=ASGITransport(app=app), base_url="http://test")
    async with anonymous:
        assert (await anonymous.get(f"/api/v1/assets/{asset['id']}/images")).status_code == 401
        assert (await anonymous.get(image["url"])).status_code == 401

    # Another household cannot list, upload, fetch or delete the image or asset.
    other_household = Household(name="Other household")
    session.add(other_household)
    await session.flush()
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
    async with httpx.AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as other:
        login = await other.post(
            "/api/v1/auth/login", json={"email": "other@example.com", "password": PASSWORD}
        )
        assert login.status_code == 200, login.text
        assert (await other.get(f"/api/v1/assets/{asset['id']}/images")).status_code == 404
        assert (await other.get(image["url"])).status_code == 404
        assert (
            await upload(other, asset["id"], [("x.png", "image/png", "x.png", PNG_BYTES)])
        ).status_code == 404
        assert (
            await other.delete(
                f"/api/v1/assets/{asset['id']}/images/{image['id']}", headers=csrf(other)
            )
        ).status_code == 404

    # Bearer tokens work with scopes; read-only tokens cannot upload or delete.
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
    async with httpx.AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as agent:
        auth_read = {"Authorization": f"Bearer {read_token}"}
        auth_write = {"Authorization": f"Bearer {write_token}"}
        assert (await agent.get(f"/api/v1/assets/{asset['id']}/images", headers=auth_read)).status_code == 200
        assert (await agent.get(image["url"], headers=auth_read)).status_code == 200
        denied = await upload(
            agent,
            asset["id"],
            [("x.png", "image/png", "x.png", PNG_BYTES)],
            headers=auth_read,
        )
        assert denied.status_code == 403
        assert (
            await agent.delete(
                f"/api/v1/assets/{asset['id']}/images/{image['id']}", headers=auth_read
            )
        ).status_code == 403
        allowed = await upload(
            agent,
            asset["id"],
            [("agent.png", "image/png", "agent.png", PNG_BYTES)],
            headers=auth_write,
        )
        assert allowed.status_code == 200, allowed.text
        assert allowed.json()[0]["original_name"] == "agent.png"


async def test_image_export_metadata_import_and_replace_cleanup(client, session, tmp_path, monkeypatch):
    monkeypatch.setenv("WT_UPLOADS_DIR", str(tmp_path))
    await register(client)
    asset = await create_asset(client, "Exported Ring")
    uploaded = await upload(
        client, asset["id"], [("ring.png", "image/png", "ring.png", PNG_BYTES)]
    )
    assert uploaded.status_code == 200
    stored_files = list(tmp_path.iterdir())
    assert len(stored_files) == 1

    backup = (await client.get("/api/v1/export")).json()
    exported_asset = next(item for item in backup["assets"] if item["name"] == "Exported Ring")
    assert len(exported_asset["images"]) == 1
    exported_image = exported_asset["images"][0]
    assert exported_image["original_name"] == "ring.png"
    assert exported_image["content_type"] == "image/png"
    assert exported_image["size_bytes"] == len(PNG_BYTES)
    assert "filename" not in exported_image
    assert "data" not in exported_image
    assert "content" not in exported_image

    # Merge keeps existing images and skips imported metadata (no binaries in JSON).
    merged = await client.post("/api/v1/import?mode=merge", json=backup, headers=csrf(client))
    assert merged.status_code == 200, merged.text
    assert merged.json()["skipped"]["asset_images"] == 1
    copies = (await client.get("/api/v1/assets?category=jewellery")).json()
    assert len(copies) == 2
    copy = next(item for item in copies if item["id"] != asset["id"])
    assert (await client.get(f"/api/v1/assets/{copy['id']}/images")).json() == []
    assert len(list(tmp_path.iterdir())) == 1

    # Replace removes old asset image metadata and stored files; imported metadata is skipped.
    replaced = await client.post(
        "/api/v1/import?mode=replace&confirm=replace", json=backup, headers=csrf(client)
    )
    assert replaced.status_code == 200, replaced.text
    assert replaced.json()["skipped"]["asset_images"] == 1
    assert list(tmp_path.iterdir()) == []
    rows = (await session.execute(select(AssetImage))).scalars().all()
    assert rows == []


async def test_image_upload_body_cap_preflight_and_dir_validation(
    client, tmp_path, monkeypatch
):
    uploads = tmp_path / "uploads"
    monkeypatch.setenv("WT_UPLOADS_DIR", str(uploads))
    monkeypatch.setenv("WT_UPLOAD_MAX_IMAGE_BYTES", "1024")
    monkeypatch.setenv("WT_UPLOAD_MAX_IMAGES_PER_ASSET", "1")
    await register(client)
    config = await client.get("/api/v1/uploads/config")
    assert config.json() == {
        "upload_max_images_per_asset": 1,
        "upload_max_image_bytes": 1024,
    }
    asset = await create_asset(client)

    first = await upload(
        client, asset["id"], [("one.png", "image/png", "one.png", PNG_BYTES)]
    )
    assert first.status_code == 200, first.text
    assert len(list(uploads.iterdir())) == 1

    # Request-body cap: max_images * max_image_bytes + 1 MiB overhead.
    # Declared Content-Length over the cap is rejected with 413 before parsing.
    oversized = b"\x89PNG\r\n\x1a\n" + b"x" * (1024 * 1024 + 10_000)
    capped = await upload(
        client, asset["id"], [("huge.png", "image/png", "huge.png", oversized)]
    )
    assert capped.status_code == 413
    assert len(list(uploads.iterdir())) == 1

    # Streamed/chunked body without Content-Length is capped too.
    async def chunks():
        for _ in range(40):
            yield b"x" * (64 * 1024)

    stream_asset = await create_asset(client, "Stream target")
    streamed = await client.post(
        f"/api/v1/assets/{stream_asset['id']}/images",
        content=chunks(),
        headers={
            **csrf(client),
            "Content-Type": "multipart/form-data; boundary=streamed",
        },
    )
    assert streamed.status_code == 413
    assert len(list(uploads.iterdir())) == 1

    # Asset is already full: preflight rejects before parsing/handling the upload.
    full = await client.post(
        f"/api/v1/assets/{asset['id']}/images",
        headers=csrf(client),
    )
    assert full.status_code == 400
    assert "up to 1 images" in full.json()["detail"]
    assert len(list(uploads.iterdir())) == 1

    # WT_UPLOADS_DIR must not be a file.
    not_a_dir = tmp_path / "not-a-dir"
    not_a_dir.write_text("file")
    with pytest.raises(RuntimeError, match="WT_UPLOADS_DIR must be a directory"):
        Settings(_env_file=None, uploads_dir=str(not_a_dir)).validate_uploads_dir()
