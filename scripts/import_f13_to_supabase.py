"""Directly import scraped https://www.f13.tech/ data into live Supabase via PulseCMS repo.

Avoids Supabase web SQL Editor paste/size limits completely!
Run from project root:
    .venv\\Scripts\\python.exe scripts\\import_f13_to_supabase.py
"""

from __future__ import annotations

import getpass
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from config import settings  # noqa: E402
from db import CMSRepository, get_authenticated_client, sign_in_admin  # noqa: E402


def main() -> None:
    json_path = ROOT / "supabase" / "f13_scraped.json"
    if not json_path.exists():
        print("ERROR: supabase/f13_scraped.json not found. Run scripts/scrape_f13.py first.")
        sys.exit(1)

    if not settings.is_configured:
        print("ERROR: SUPABASE_URL or SUPABASE_KEY missing in .env.")
        sys.exit(1)

    data = json.loads(json_path.read_text(encoding="utf-8"))
    print(f"Loaded scraped data from {data['summary']['source']}:")
    print(
        f"  Categories: {len(data['categories'])} | Pages: {len(data['pages'])} "
        f"| Posts: {len(data['posts'])} | Media: {len(data['media'])}"
    )
    print()

    email = input("Enter your Supabase Admin email: ").strip()
    password = getpass.getpass("Enter your Supabase Admin password (hidden): ")
    print("Signing in to Supabase...")
    session = sign_in_admin(email, password)
    client = get_authenticated_client(session.access_token)
    repo = CMSRepository(client)

    role, perms, ready = repo.get_user_access(session.email)
    print(f"Signed in as {session.email} (role={role}, roles_table_ready={ready})")
    if ready and not perms.get("can_manage_categories"):
        print("ERROR: Please sign in with your main ADMIN account (not the draft-only testing account).")
        sys.exit(1)

    # 1. Categories
    print("\n[1/5] Upserting categories...")
    cat_payloads = [
        {
            "name": c["name"],
            "slug": c["slug"],
            "description": c["description"],
            "section_type": c["section_type"],
            "sort_order": c["sort_order"],
        }
        for c in data["categories"]
    ]
    client.table("categories").upsert(cat_payloads, on_conflict="slug").execute()
    print(f"  OK — {len(cat_payloads)} categories ready.")

    # 2. Pages
    print("[2/5] Upserting pages...")
    page_payloads = [
        {
            "title": pg["title"],
            "slug": pg["slug"],
            "description": pg["description"],
            "category": pg["category"],
            "status": "published",
            "seo_title": f"{pg['title']} | F13 Technologies",
            "seo_description": pg["description"],
            "sort_order": idx,
        }
        for idx, pg in enumerate(data["pages"], start=1)
    ]
    client.table("pages").upsert(page_payloads, on_conflict="slug").execute()
    pages_rows = client.table("pages").select("id,slug").execute().data or []
    page_id_by_slug = {r["slug"]: r["id"] for r in pages_rows}
    print(f"  OK — {len(page_payloads)} pages ready.")

    # 3. Content Blocks (clear previous f13.tech import first so re-runs stay clean)
    print("[3/5] Importing content blocks (text, headings, images, contact info)...")
    try:
        client.table("content_blocks").delete().eq("metadata->>source", "f13.tech").execute()
    except Exception:
        pass

    blocks_to_insert: list[dict] = []
    for pg in data["pages"]:
        ext = pg["extracted"]
        page_id = page_id_by_slug.get(pg["slug"])
        cat_slug = pg["category"]
        order = 1

        for sec in ext["sections"][:30]:
            heading = sec["heading"] or pg["title"]
            body_text = "\n\n".join(sec["items"]).strip()
            if not body_text and not sec["heading"]:
                continue
            if len(body_text) > 5000:
                body_text = body_text[:5000] + "\n\n..."
            btype = "heading" if not body_text else "text"
            blocks_to_insert.append(
                {
                    "page_id": page_id,
                    "category": cat_slug,
                    "block_type": btype,
                    "title": heading[:180],
                    "subtitle": pg["title"][:120],
                    "content": body_text,
                    "metadata": {"source": "f13.tech", "source_url": pg["url"], "badge": pg["title"]},
                    "sort_order": order,
                    "status": "published",
                }
            )
            order += 1

        for img in ext["images"][:15]:
            alt = img["alt"] or f"{pg['title']} Image"
            blocks_to_insert.append(
                {
                    "page_id": page_id,
                    "category": cat_slug,
                    "block_type": "image",
                    "title": alt[:180],
                    "subtitle": pg["title"][:120],
                    "content": "",
                    "media_url": img["url"],
                    "metadata": {"source": "f13.tech", "source_url": pg["url"]},
                    "sort_order": order,
                    "status": "published",
                }
            )
            order += 1

        for vid in ext["videos"]:
            blocks_to_insert.append(
                {
                    "page_id": page_id,
                    "category": cat_slug,
                    "block_type": "video",
                    "title": vid["title"][:180],
                    "subtitle": pg["title"][:120],
                    "content": "",
                    "media_url": vid["url"],
                    "metadata": {"source": "f13.tech", "source_url": pg["url"]},
                    "sort_order": order,
                    "status": "published",
                }
            )
            order += 1

    # Official Contact block
    cg = data["summary"].get("contact_global") or {}
    all_emails = sorted(set(cg.get("emails") or []))
    all_phones = sorted(set(cg.get("phones") or []))
    all_socials = sorted(set(cg.get("socials") or []))
    if all_emails or all_phones or all_socials:
        lines = []
        if all_emails:
            lines.append("**Emails:** " + ", ".join(all_emails))
        if all_phones:
            lines.append("**Phones:** " + ", ".join(all_phones))
        if all_socials:
            lines.append("**Social Links:**\n" + "\n".join(f"- {s}" for s in all_socials))
        blocks_to_insert.append(
            {
                "page_id": page_id_by_slug.get("contact-us"),
                "category": "contact",
                "block_type": "contact_info",
                "title": "F13 Technologies Contact Channels",
                "subtitle": "Official Directory",
                "content": "\n".join(lines),
                "metadata": {
                    "source": "f13.tech",
                    "email": all_emails[0] if all_emails else "",
                    "phone": all_phones[0] if all_phones else "",
                    "location": "New Delhi, India",
                    "badge": "Official Contact",
                },
                "sort_order": 1,
                "status": "published",
            }
        )

    # Insert in batches of 50
    for start in range(0, len(blocks_to_insert), 50):
        chunk = blocks_to_insert[start : start + 50]
        client.table("content_blocks").insert(chunk).execute()
    print(f"  OK — {len(blocks_to_insert)} content blocks imported.")

    # 4. Posts
    print("[4/5] Upserting blog posts...")
    post_payloads = [
        {
            "title": p["title"],
            "slug": p["slug"],
            "content": p["content"],
            "author": p["author"],
            "status": "published",
            "category": p["category"],
            "featured_image_url": p.get("featured_image_url"),
        }
        for p in data["posts"]
    ]
    client.table("posts").upsert(post_payloads, on_conflict="slug").execute()
    print(f"  OK — {len(post_payloads)} blog posts imported.")

    # 5. Media
    print("[5/5] Importing media library (images & videos)...")
    try:
        client.table("media").delete().eq("caption", "Scraped from f13.tech").execute()
    except Exception:
        pass
    media_payloads = [
        {
            "file_name": m["name"][:160],
            "file_url": m["url"],
            "media_type": m["type"],
            "category": m["category"],
            "alt_text": m["name"][:160],
            "caption": "Scraped from f13.tech",
            "is_external": True,
        }
        for m in data["media"]
    ]
    if media_payloads:
        client.table("media").insert(media_payloads).execute()
    print(f"  OK — {len(media_payloads)} media items imported.")

    print("\nALL DONE! Refresh http://127.0.0.1:8080 (or your Vercel URL) to see all f13.tech data!")


if __name__ == "__main__":
    main()
