"""Upload external f13.tech media items into Supabase Storage ('media' bucket).

Organizes files by category/page folder, skips already-uploaded items,
preserves original filenames and alt text, and updates public.media URLs
while keeping original source_url intact.

Usage (from cms/):
    .venv\\Scripts\\python.exe scripts\\upload_media_to_storage.py

Authentication (in order):
1. SUPABASE_SERVICE_ROLE_KEY in .env (server-side only), OR
2. Interactive sign-in with an Admin account email/password.
"""

from __future__ import annotations

import getpass
import mimetypes
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote, urlparse

import httpx

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from config import settings  # noqa: E402
from db import get_authenticated_client, sign_in_admin  # noqa: E402
from supabase import create_client  # noqa: E402

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"
    )
}


def safe_filename(url: str, fallback: str = "asset") -> str:
    path = unquote(urlparse(url).path)
    name = Path(path).name or fallback
    name = re.sub(r"[^A-Za-z0-9._-]", "_", name)
    return name[:120] or fallback


def get_client():
    if settings.has_service_role:
        print("Using SUPABASE_SERVICE_ROLE_KEY from .env...")
        return create_client(settings.supabase_url, settings.supabase_service_role_key)
    email = input("Enter your Supabase Admin email: ").strip()
    password = getpass.getpass("Enter your Supabase Admin password (hidden): ")
    session = sign_in_admin(email, password)
    return get_authenticated_client(session.access_token)


def main() -> None:
    if not settings.is_configured:
        print("ERROR: SUPABASE_URL or SUPABASE_KEY missing in cms/.env.")
        sys.exit(1)

    client = get_client()
    bucket = settings.storage_bucket
    rows = (
        client.table("media")
        .select("id,file_name,file_url,source_url,media_type,category,storage_path,import_status")
        .execute()
    ).data or []

    print(f"Found {len(rows)} media records in database.")
    uploaded = skipped = failed = 0
    errors: list[dict[str, str]] = []

    with httpx.Client(headers=HEADERS, follow_redirects=True, timeout=30) as http:
        for row in rows:
            src_url = row.get("source_url") or row.get("file_url") or ""
            if not src_url.startswith("http"):
                skipped += 1
                continue
            if row.get("import_status") == "uploaded" and row.get("storage_path"):
                skipped += 1
                continue

            folder = re.sub(r"[^a-z0-9_-]", "", (row.get("category") or "general").lower()) or "general"
            fname = safe_filename(src_url)
            storage_path = f"f13-migration/{folder}/{fname}"

            try:
                resp = http.get(src_url)
                resp.raise_for_status()
                content = resp.content
                ctype = (
                    resp.headers.get("content-type", "").split(";")[0].strip()
                    or mimetypes.guess_type(fname)[0]
                    or "application/octet-stream"
                )
                client.storage.from_(bucket).upload(
                    path=storage_path,
                    file=content,
                    file_options={"content-type": ctype, "upsert": "true"},
                )
                public_url = client.storage.from_(bucket).get_public_url(storage_path)
                client.table("media").update(
                    {
                        "file_url": public_url,
                        "source_url": src_url,
                        "storage_path": storage_path,
                        "mime_type": ctype,
                        "is_external": False,
                        "import_status": "uploaded",
                        "imported_at": datetime.now(timezone.utc).isoformat(),
                    }
                ).eq("id", row["id"]).execute()

                # Also update matching content_blocks and posts referencing the old external URL
                client.table("content_blocks").update({"media_url": public_url}).eq(
                    "media_url", src_url
                ).execute()
                client.table("posts").update({"featured_image_url": public_url}).eq(
                    "featured_image_url", src_url
                ).execute()

                uploaded += 1
                print(f"  [OK] {storage_path} ({len(content):,} bytes)")
            except Exception as exc:
                failed += 1
                errors.append({"id": str(row["id"]), "url": src_url, "error": str(exc)})
                client.table("media").update({"import_status": "failed"}).eq("id", row["id"]).execute()
                print(f"  [FAIL] {src_url} -> {exc}")

    # Log import run
    try:
        client.table("import_runs").insert(
            {
                "source": "https://www.f13.tech (storage upload)",
                "status": "completed" if failed == 0 else "partial",
                "summary": {
                    "uploaded": uploaded,
                    "skipped": skipped,
                    "failed": failed,
                    "total_media": len(rows),
                },
                "errors": errors,
                "finished_at": datetime.now(timezone.utc).isoformat(),
            }
        ).execute()
    except Exception:
        pass

    print(f"\nDone: uploaded={uploaded}, skipped={skipped}, failed={failed}")


if __name__ == "__main__":
    main()
