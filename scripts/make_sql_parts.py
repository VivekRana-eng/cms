"""Generate small, single-line-per-statement SQL seed files for Supabase SQL Editor.

Zero raw newlines inside string literals (uses Postgres standard E'...' escaping).
"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
JSON_PATH = ROOT / "supabase" / "f13_scraped.json"
OUT_DIR = ROOT / "supabase" / "seed_parts"


def pg_str(value: str | None) -> str:
    """Return a single-line Postgres literal with zero raw newlines."""
    if value is None:
        return "NULL"
    s = str(value)
    if "\n" in s or "\r" in s or "\\" in s:
        escaped = (
            s.replace("\\", "\\\\")
            .replace("'", "''")
            .replace("\r\n", "\\n")
            .replace("\r", "\\n")
            .replace("\n", "\\n")
        )
        return f"E'{escaped}'"
    return "'" + s.replace("'", "''") + "'"


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    data = json.loads(JSON_PATH.read_text(encoding="utf-8"))

    # Part 1: Categories + Pages + Blog Posts + Media Library
    p1: list[str] = []
    for c in data["categories"]:
        p1.append(
            "INSERT INTO public.categories (name, slug, description, section_type, sort_order) VALUES "
            f"({pg_str(c['name'])}, {pg_str(c['slug'])}, {pg_str(c['description'])}, {pg_str(c['section_type'])}, {c['sort_order']}) "
            "ON CONFLICT (slug) DO UPDATE SET name=EXCLUDED.name, description=EXCLUDED.description, section_type=EXCLUDED.section_type, sort_order=EXCLUDED.sort_order;"
        )

    for idx, pg in enumerate(data["pages"], start=1):
        p1.append(
            "INSERT INTO public.pages (title, slug, description, category, status, seo_title, seo_description, sort_order) VALUES "
            f"({pg_str(pg['title'])}, {pg_str(pg['slug'])}, {pg_str(pg['description'])}, {pg_str(pg['category'])}, 'published', "
            f"{pg_str(pg['title'] + ' | F13 Technologies')}, {pg_str(pg['description'])}, {idx}) "
            "ON CONFLICT (slug) DO UPDATE SET title=EXCLUDED.title, description=EXCLUDED.description, category=EXCLUDED.category, status='published', sort_order=EXCLUDED.sort_order;"
        )

    for post in data["posts"]:
        p1.append(
            "INSERT INTO public.posts (title, slug, content, author, status, category, featured_image_url) VALUES "
            f"({pg_str(post['title'])}, {pg_str(post['slug'])}, {pg_str(post['content'])}, {pg_str(post['author'])}, 'published', "
            f"{pg_str(post['category'])}, {pg_str(post.get('featured_image_url'))}) "
            "ON CONFLICT (slug) DO UPDATE SET title=EXCLUDED.title, content=EXCLUDED.content, category=EXCLUDED.category, status='published';"
        )

    p1.append("DELETE FROM public.media WHERE caption = 'Scraped from f13.tech';")
    for m in data["media"]:
        p1.append(
            "INSERT INTO public.media (file_name, file_url, media_type, category, alt_text, caption, is_external) VALUES "
            f"({pg_str(m['name'][:160])}, {pg_str(m['url'])}, {pg_str(m['type'])}, {pg_str(m['category'])}, {pg_str(m['name'][:160])}, 'Scraped from f13.tech', true);"
        )

    (OUT_DIR / "part1_structure_posts_media.sql").write_text("\n".join(p1), encoding="utf-8")

    # Build all content_blocks statements
    blocks: list[str] = ["DELETE FROM public.content_blocks WHERE metadata->>'source' = 'f13.tech';"]
    for pg in data["pages"]:
        ext = pg["extracted"]
        page_slug = pg["slug"]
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
            meta = json.dumps({"source": "f13.tech", "source_url": pg["url"], "badge": pg["title"]})
            blocks.append(
                "INSERT INTO public.content_blocks (page_id, category, block_type, title, subtitle, content, metadata, sort_order, status) VALUES "
                f"((SELECT id FROM public.pages WHERE slug={pg_str(page_slug)} LIMIT 1), {pg_str(cat_slug)}, {pg_str(btype)}, "
                f"{pg_str(heading[:180])}, {pg_str(pg['title'][:120])}, {pg_str(body_text)}, {pg_str(meta)}::jsonb, {order}, 'published');"
            )
            order += 1

        for img in ext["images"][:15]:
            alt = img["alt"] or f"{pg['title']} Image"
            meta = json.dumps({"source": "f13.tech", "source_url": pg["url"]})
            blocks.append(
                "INSERT INTO public.content_blocks (page_id, category, block_type, title, subtitle, content, media_url, metadata, sort_order, status) VALUES "
                f"((SELECT id FROM public.pages WHERE slug={pg_str(page_slug)} LIMIT 1), {pg_str(cat_slug)}, 'image', "
                f"{pg_str(alt[:180])}, {pg_str(pg['title'][:120])}, '', {pg_str(img['url'])}, {pg_str(meta)}::jsonb, {order}, 'published');"
            )
            order += 1

    # Add contact info block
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
        contact_meta = json.dumps(
            {
                "source": "f13.tech",
                "email": all_emails[0] if all_emails else "",
                "phone": all_phones[0] if all_phones else "",
                "location": "New Delhi, India",
                "badge": "Official Contact",
            }
        )
        blocks.append(
            "INSERT INTO public.content_blocks (page_id, category, block_type, title, subtitle, content, metadata, sort_order, status) VALUES "
            "((SELECT id FROM public.pages WHERE slug='contact-us' LIMIT 1), 'contact', 'contact_info', "
            f"'F13 Technologies Contact Channels', 'Official Directory', {pg_str(chr(10).join(lines))}, {pg_str(contact_meta)}::jsonb, 1, 'published');"
        )

    # Split blocks evenly into 3 small parts (~145 lines each)
    n = len(blocks)
    chunk = (n + 2) // 3
    for idx in range(3):
        part_lines = blocks[idx * chunk : (idx + 1) * chunk]
        if idx == 2:
            part_lines.append("NOTIFY pgrst, 'reload schema';")
            part_lines.append(
                "SELECT (SELECT count(*) FROM public.categories) AS categories, "
                "(SELECT count(*) FROM public.pages) AS pages, "
                "(SELECT count(*) FROM public.content_blocks) AS content_blocks, "
                "(SELECT count(*) FROM public.posts) AS posts, "
                "(SELECT count(*) FROM public.media) AS media;"
            )
        fname = OUT_DIR / f"part{idx + 2}_blocks_{idx + 1}.sql"
        fname.write_text("\n".join(part_lines), encoding="utf-8")

    # Verify zero raw internal newlines inside any single statement file
    for f in sorted(OUT_DIR.glob("*.sql")):
        lines = f.read_text(encoding="utf-8").splitlines()
        bad = sum(1 for l in lines if l.strip() and not l.strip().endswith(";"))
        print(f"  {f.name:35s} lines={len(lines):3d} bytes={f.stat().st_size:7,d} bad_lines={bad}")


if __name__ == "__main__":
    main()
