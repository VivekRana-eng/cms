"""Scrape https://www.f13.tech/ section-wise & page-wise into PulseCMS JSON + SQL seed."""

from __future__ import annotations

import html
import json
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx

BASE_URL = "https://www.f13.tech"
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"
    )
}

# Skip empty/default WP placeholder pages
SKIP_SLUGS = {"sample-page", "create-your-website-with-blocks", "840-2", "9629-2", "blog", "contact"}

# Map each WP page slug -> CMS category slug
PAGE_CATEGORY_MAP = {
    "accountant-home": "home",
    "about-2": "about",
    "dg": "about",
    "industries": "industries",
    "services": "services",
    "cloud": "services",
    "digital-commerce": "services",
    "consulting": "services",
    "network-security": "services",
    "process-consulting": "services",
    "learning-development": "services",
    "accounting": "services",
    "financial": "services",
    "customer-communication-management": "services",
    "brand-communication-pr": "services",
    "sentiment-analysis-opinion-mining": "services",
    "bookkepping": "services",
    "outsourcing": "services",
    "payroll": "services",
    "tax-services": "services",
    "careers": "careers",
    "job-openings": "careers",
    "employee-referral-program": "careers",
    "social-media-manager": "careers",
    "news": "insights",
    "resources": "resources",
    "register": "resources",
    "onboarding": "resources",
    "completion": "resources",
    "validator": "resources",
    "faqs": "resources",
    "contact-2": "contact",
    "offices": "contact",
    "privacy-policy": "legal",
    "refund-policy": "legal",
}

# Nicer CMS slugs for pages where WP used legacy Avada slugs
SLUG_OVERRIDE = {
    "accountant-home": "home",
    "about-2": "about-us",
    "contact-2": "contact-us",
    "consulting": "ai-and-analytics",
    "accounting": "cyber-risk-advisory",
    "financial": "talent-resourcing-management",
    "bookkepping": "marketing-sales-consulting-strategy",
    "news": "insights-events",
}

CATEGORIES = [
    ("Home", "home", "Homepage hero, highlights, business pillars, images, and videos from f13.tech.", "general", 1),
    ("About the Company", "about", "About F13 Technologies — company story, mission, vision, values, and leadership.", "company", 2),
    ("Services", "services", "Cloud, Digital Commerce, AI & Analytics, Security, Consulting, L&D, PR, and more.", "services", 3),
    ("Industries", "industries", "Industry verticals and domain-specific solutions offered by F13 Technologies.", "general", 4),
    ("Projects", "projects", "Client engagements, analytics initiatives, and featured case studies.", "projects", 5),
    ("Staff", "staff", "Team members, leadership profiles, roles, bios, and portraits.", "staff", 6),
    ("Careers & Jobs", "careers", "Open positions, internships, referral programs, and culture.", "general", 7),
    ("Insights & Events", "insights", "Announcements, events, AWS alliances, and thought leadership.", "general", 8),
    ("Resources & Programs", "resources", "FAQs, Certificate Validator, Onboarding, Registration, and Resources.", "general", 9),
    ("Contact", "contact", "Office locations, email addresses, phone numbers, and social channels.", "contact", 10),
    ("Legal & Policies", "legal", "Privacy Policy, Refund Policy, and compliance documents.", "general", 11),
]

NOISE_TAGS = {"script", "style", "noscript", "svg", "template"}
SKIP_CLASSES = (
    "fusion-header-wrapper",
    "fusion-tb-header",
    "fusion-tb-footer",
    "fusion-footer",
    "fusion-mobile-nav",
    "fusion-secondary-header",
    "fusion-sliding-bar",
    "cookie",
    "wccp",
    "screen-reader-text",
    "fusion-page-title-bar",
    "to-top-container",
)


def clean_text(raw: str) -> str:
    txt = html.unescape(raw or "")
    txt = re.sub(r"\[[^\]]{1,120}\]", " ", txt)  # strip any leftover WP shortcodes
    txt = re.sub(r"\s+", " ", txt).strip()
    return txt


def is_valid_image_url(url: str) -> bool:
    if not url or url.startswith("data:") or url.startswith("blob:"):
        return False
    low = url.lower()
    if any(x in low for x in ("pixel", "blank.gif", "spacer", "gravatar", "s.w.org/images/core/emoji", "1x1")):
        return False
    if not (low.startswith("http://") or low.startswith("https://")):
        return False
    path = urlparse(low).path
    return path.endswith((".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg"))


def is_valid_video_url(url: str) -> bool:
    if not url or url.startswith("data:"):
        return False
    low = url.lower()
    if any(h in low for h in ("youtube.com/embed", "youtube.com/watch", "youtu.be/", "vimeo.com", "loom.com/embed", "loom.com/share")):
        return True
    path = urlparse(low).path
    return path.endswith((".mp4", ".webm", ".mov", ".m4v", ".ogv"))


class ContentExtractor(HTMLParser):
    """Lightweight HTML parser that extracts clean structured content, images, videos & links."""

    def __init__(self, base_url: str) -> None:
        super().__init__(convert_charrefs=True)
        self.base_url = base_url
        self.skip_depth = 0
        self.skip_tag_stack: list[str] = []
        self.in_main = False
        self.main_depth = 0
        self.cur_tag = ""
        self.cur_text: list[str] = []
        self.headings: list[str] = []
        self.paragraphs: list[str] = []
        self.list_items: list[str] = []
        self.sections: list[dict[str, Any]] = []
        self._current_heading: str = ""
        self._current_paras: list[str] = []
        self.images: list[dict[str, str]] = []
        self.videos: list[dict[str, str]] = []
        self.links: list[dict[str, str]] = []
        self._cur_href: str | None = None
        self._cur_link_text: list[str] = []
        self.seen_imgs: set[str] = set()
        self.seen_vids: set[str] = set()
        self.seen_texts: set[str] = set()

    def _is_noise_attrs(self, attrs_dict: dict[str, str]) -> bool:
        cls = (attrs_dict.get("class") or "").lower()
        el_id = (attrs_dict.get("id") or "").lower()
        combined = f"{cls} {el_id}"
        return any(k in combined for k in SKIP_CLASSES)

    def _record_image(self, src: str, alt: str = "") -> None:
        if not src:
            return
        full = urljoin(self.base_url, src.strip())
        if not is_valid_image_url(full):
            return
        # Skip WP responsive duplicate thumbnails when possible? Keep clean URL.
        if full in self.seen_imgs:
            return
        self.seen_imgs.add(full)
        self.images.append({"url": full, "alt": clean_text(alt)})

    def _record_video(self, src: str, title: str = "") -> None:
        if not src:
            return
        full = urljoin(self.base_url, src.strip())
        if not is_valid_video_url(full):
            return
        if full in self.seen_vids:
            return
        self.seen_vids.add(full)
        self.videos.append({"url": full, "title": clean_text(title) or "Video"})

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        ad = {k.lower(): (v or "") for k, v in attrs}

        if self.skip_depth > 0:
            if tag not in {"br", "hr", "img", "input", "meta", "link", "source"}:
                self.skip_depth += 1
            return

        if tag in NOISE_TAGS:
            self.skip_depth = 1
            return

        if tag in {"header", "footer", "nav"} or self._is_noise_attrs(ad):
            if tag not in {"br", "hr", "img", "input", "meta", "link", "source"}:
                self.skip_depth = 1
            return

        # Extract background-image URLs in style attributes
        style = ad.get("style") or ""
        if "url(" in style:
            for m in re.findall(r"""url\((['"]?)(.*?)\1\)""", style):
                self._record_image(m[1], ad.get("aria-label", ""))
        for bg_attr in ("data-bg", "data-background", "data-orig-src", "data-src"):
            if ad.get(bg_attr) and tag != "img":
                val = ad[bg_attr]
                if is_valid_image_url(urljoin(self.base_url, val)):
                    self._record_image(val)

        if tag == "img":
            src = (
                ad.get("data-orig-src")
                or ad.get("data-src")
                or ad.get("data-lazy-src")
                or ad.get("src")
                or ""
            )
            self._record_image(src, ad.get("alt", "") or ad.get("title", ""))
            return

        if tag in {"video", "source"}:
            src = ad.get("src") or ad.get("data-src") or ""
            self._record_video(src, ad.get("title", ""))
            poster = ad.get("poster") or ""
            if poster:
                self._record_image(poster, "Video thumbnail")
            return

        if tag == "iframe":
            src = ad.get("src") or ad.get("data-src") or ad.get("data-lazy-src") or ""
            self._record_video(src, ad.get("title", "Embedded Video"))
            return

        if tag == "a":
            href = ad.get("href") or ""
            if href and not href.startswith(("#", "javascript:")):
                self._cur_href = urljoin(self.base_url, href)
                self._cur_link_text = []

        if tag in {"h1", "h2", "h3", "h4", "p", "li"}:
            self.cur_tag = tag
            self.cur_text = []

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if self.skip_depth > 0:
            if tag not in {"br", "hr", "img", "input", "meta", "link", "source"}:
                self.skip_depth -= 1
            return

        if tag == "a" and self._cur_href:
            ltxt = clean_text(" ".join(self._cur_link_text))
            if ltxt and len(ltxt) < 60:
                self.links.append({"label": ltxt, "url": self._cur_href})
            self._cur_href = None
            self._cur_link_text = []

        if tag in {"h1", "h2", "h3", "h4", "p", "li"} and self.cur_tag == tag:
            txt = clean_text("".join(self.cur_text))
            self.cur_tag = ""
            self.cur_text = []
            if not txt or len(txt) < 2:
                return
            if txt in self.seen_texts:
                return
            self.seen_texts.add(txt)

            if tag in {"h1", "h2", "h3", "h4"}:
                if self._current_heading or self._current_paras:
                    self.sections.append(
                        {"heading": self._current_heading, "items": self._current_paras}
                    )
                self._current_heading = txt
                self._current_paras = []
                self.headings.append(txt)
            elif tag == "li":
                if len(txt) > 3:
                    self.list_items.append(txt)
                    self._current_paras.append(f"- {txt}")
            else:
                if len(txt) > 3:
                    self.paragraphs.append(txt)
                    self._current_paras.append(txt)

    def handle_data(self, data: str) -> None:
        if self.skip_depth > 0:
            return
        if self.cur_tag:
            self.cur_text.append(data)
        if self._cur_href is not None:
            self._cur_link_text.append(data)

    def finalize(self) -> dict[str, Any]:
        if self._current_heading or self._current_paras:
            self.sections.append(
                {"heading": self._current_heading, "items": self._current_paras}
            )
        return {
            "headings": self.headings,
            "paragraphs": self.paragraphs,
            "list_items": self.list_items,
            "sections": self.sections,
            "images": self.images,
            "videos": self.videos,
            "links": self.links,
        }


def extract_main_html(full_html: str) -> str:
    """Slice inside <main>...</main> to avoid nav/footer noise."""
    m = re.search(r"<main[^>]*>(.*?)</main>", full_html, re.S | re.I)
    if m:
        return m.group(1)
    m2 = re.search(r"<div[^>]+id=[\"']content[\"'][^>]*>(.*?)</div>\s*<!--\s*fusion-row", full_html, re.S | re.I)
    if m2:
        return m2.group(1)
    m3 = re.search(r"<body[^>]*>(.*?)</body>", full_html, re.S | re.I)
    return m3.group(1) if m3 else full_html


def extract_meta_description(full_html: str) -> str:
    m = re.search(
        r"""<meta[^>]+name=["']description["'][^>]+content=["'](.*?)["']""",
        full_html,
        re.S | re.I,
    )
    return clean_text(m.group(1)) if m else ""


def extract_contact_details(full_html: str) -> dict[str, Any]:
    emails = sorted(
        {
            e.lower()
            for e in re.findall(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}", full_html)
            if not e.lower().endswith((".png", ".jpg", ".jpeg", ".webp", ".svg", ".gif"))
        }
    )
    phones = sorted(
        {
            re.sub(r"\s+", " ", p).strip()
            for p in re.findall(r"(?:\+91[\s-]?)?[6-9]\d{4}[\s-]?\d{5}|\+\d{1,3}[\s-]?\d{3}[\s-]?\d{3}[\s-]?\d{4}", full_html)
            if len(set(re.sub(r"\D", "", p))) > 2  # filter dummy numbers like 6666666666
        }
    )
    socials = sorted(
        {
            u.rstrip('"').rstrip("'")
            for u in re.findall(
                r"""https?://(?:www\.)?(?:linkedin\.com|twitter\.com|x\.com|instagram\.com|facebook\.com|youtube\.com)/[^"'<>\s]+""",
                full_html,
            )
            if not any(bad in u.lower() for bad in ("share?", "sharer.php", "sharearticle", "{url}", "intent/tweet"))
        }
    )
    return {"emails": emails[:10], "phones": phones[:10], "socials": socials[:12]}


def fetch_page(client: httpx.Client, url: str) -> tuple[str, str]:
    r = client.get(url, follow_redirects=True, timeout=25)
    r.raise_for_status()
    return str(r.url), r.text


def sql_str(value: str | None) -> str:
    if value is None:
        return "NULL"
    return "'" + str(value).replace("'", "''") + "'"


def main() -> None:
    root = Path(__file__).resolve().parent.parent
    out_json = root / "supabase" / "f13_scraped.json"
    out_sql = root / "supabase" / "seed_f13_tech.sql"

    client = httpx.Client(headers=HEADERS, follow_redirects=True, timeout=25)

    # 1. Fetch WP Pages metadata
    wp_pages = client.get(
        f"{BASE_URL}/wp-json/wp/v2/pages?per_page=100&_fields=id,slug,title,link,status,modified"
    ).json()

    # 2. Fetch WP Posts (full rendered content)
    wp_posts = client.get(
        f"{BASE_URL}/wp-json/wp/v2/posts?per_page=50&_embed"
    ).json()

    # 3. Also grab job openings & events from sitemaps
    extra_urls: list[dict[str, str]] = []
    for sm, cat in [
        ("awsm_job_openings-sitemap.xml", "careers"),
        ("tribe_events-sitemap.xml", "insights"),
    ]:
        r = client.get(f"{BASE_URL}/{sm}")
        locs = re.findall(r"<loc>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</loc>", r.text)
        for loc in locs:
            slug = urlparse(loc).path.strip("/").split("/")[-1]
            extra_urls.append(
                {
                    "slug": slug,
                    "title": slug.replace("-", " ").title(),
                    "link": loc,
                    "category": cat,
                }
            )

    # Build target page list
    targets: list[dict[str, str]] = []
    for p in wp_pages:
        wp_slug = p.get("slug") or ""
        if wp_slug in SKIP_SLUGS or p.get("status") != "publish":
            continue
        title = clean_text(p.get("title", {}).get("rendered", "")) or wp_slug.replace("-", " ").title()
        targets.append(
            {
                "wp_slug": wp_slug,
                "slug": SLUG_OVERRIDE.get(wp_slug, wp_slug),
                "title": title,
                "link": p.get("link") or f"{BASE_URL}/{wp_slug}/",
                "category": PAGE_CATEGORY_MAP.get(wp_slug, "resources"),
            }
        )
    for ex in extra_urls:
        targets.append(
            {
                "wp_slug": ex["slug"],
                "slug": ex["slug"],
                "title": ex["title"],
                "link": ex["link"],
                "category": ex["category"],
            }
        )

    # Also grab global site logo & contact details from homepage + contact page
    _, home_html = fetch_page(client, f"{BASE_URL}/")
    logo_match = re.search(
        r"""<img[^>]+(?:class=["'][^"']*fusion-standard-logo[^"']*["']|alt=["'][^"']*F13[^"']*["'])[^>]+src=["']([^"']+)["']""",
        home_html,
        re.I,
    )
    site_logo = urljoin(BASE_URL, logo_match.group(1)) if logo_match else ""
    contact_global = extract_contact_details(home_html)

    # Also look for any videos/mp4 anywhere in homepage HTML (even outside <main>)
    home_extra_videos = sorted(
        set(re.findall(r"""https?://[^"'<>\s]+\.(?:mp4|webm|mov)(?:\?[^"'<>\s]*)?""", home_html, re.I))
    )
    home_extra_iframes = sorted(
        set(re.findall(r"""https?://(?:www\.)?(?:youtube\.com/embed|player\.vimeo\.com/video|loom\.com/embed)/[^"'<>\s]+""", home_html, re.I))
    )

    scraped_pages: list[dict[str, Any]] = []
    all_media: dict[str, dict[str, str]] = {}
    if site_logo and is_valid_image_url(site_logo):
        all_media[site_logo] = {"name": "F13 Technologies Logo", "type": "image", "category": "home", "url": site_logo}

    def process_target(t: dict[str, str]) -> dict[str, Any] | None:
        try:
            final_url, page_html = fetch_page(client, t["link"])
        except Exception as exc:
            print(f"  WARN failed {t['link']}: {exc}")
            return None
        main_html = extract_main_html(page_html)
        parser = ContentExtractor(final_url)
        parser.feed(main_html)
        extracted = parser.finalize()
        meta_desc = extract_meta_description(page_html)

        # Also catch any mp4 / youtube / vimeo links embedded in scripts/data-attrs on this page
        for v_url in re.findall(r"""https?://[^"'<>\s]+\.(?:mp4|webm|mov)""", page_html, re.I):
            if v_url not in {v["url"] for v in extracted["videos"]}:
                extracted["videos"].append({"url": v_url, "title": f"{t['title']} Video"})
        for v_url in re.findall(r"""https?://(?:www\.)?(?:youtube\.com/embed|player\.vimeo\.com/video)/[^"'<>\s]+""", page_html, re.I):
            if v_url not in {v["url"] for v in extracted["videos"]}:
                extracted["videos"].append({"url": v_url, "title": f"{t['title']} Video"})

        contacts = extract_contact_details(main_html) if t["category"] == "contact" else {}

        return {
            **t,
            "url": final_url,
            "description": meta_desc[:400],
            "extracted": extracted,
            "contacts": contacts,
        }

    print(f"Scraping {len(targets)} pages from {BASE_URL} ...")
    with ThreadPoolExecutor(max_workers=6) as pool:
        futs = [pool.submit(process_target, t) for t in targets]
        for fut in as_completed(futs):
            res = fut.result()
            if not res:
                continue
            ext = res["extracted"]
            # Filter truly empty pages
            if not ext["headings"] and not ext["paragraphs"] and not ext["images"] and not ext["videos"]:
                print(f"  SKIP empty page: {res['slug']}")
                continue
            scraped_pages.append(res)
            for img in ext["images"]:
                if img["url"] not in all_media:
                    name = img["alt"] or Path(urlparse(img["url"]).path).stem.replace("-", " ").replace("_", " ").title()
                    all_media[img["url"]] = {"name": name[:120], "type": "image", "category": res["category"], "url": img["url"]}
            for vid in ext["videos"]:
                if vid["url"] not in all_media:
                    all_media[vid["url"]] = {"name": vid["title"][:120], "type": "video", "category": res["category"], "url": vid["url"]}

    # Add homepage global videos if any
    for v in home_extra_videos + home_extra_iframes:
        if v not in all_media:
            all_media[v] = {"name": "Homepage Video", "type": "video", "category": "home", "url": v}

    # Sort pages by category order then title
    cat_order = {c[1]: c[4] for c in CATEGORIES}
    scraped_pages.sort(key=lambda p: (cat_order.get(p["category"], 99), 0 if p["slug"] in ("home", "about-us", "services", "contact-us") else 1, p["title"]))

    # Process blog posts
    scraped_posts: list[dict[str, Any]] = []
    for p in wp_posts:
        raw_html = p.get("content", {}).get("rendered", "") or ""
        parser = ContentExtractor(p.get("link") or BASE_URL)
        parser.feed(raw_html)
        ext = parser.finalize()
        md_lines: list[str] = []
        for sec in ext["sections"]:
            if sec["heading"]:
                md_lines.append(f"## {sec['heading']}")
                md_lines.append("")
            for item in sec["items"]:
                md_lines.append(item)
                md_lines.append("")
        featured = ""
        emb = p.get("_embedded", {})
        if isinstance(emb, dict):
            fm = emb.get("wp:featuredmedia") or []
            if fm and isinstance(fm[0], dict):
                featured = fm[0].get("source_url") or ""
        if not featured and ext["images"]:
            featured = ext["images"][0]["url"]
        if featured and is_valid_image_url(featured) and featured not in all_media:
            all_media[featured] = {"name": clean_text(p.get("title", {}).get("rendered", "")), "type": "image", "category": "insights", "url": featured}

        post_cat = "projects" if "meltwater" in (p.get("slug") or "") else "insights"
        scraped_posts.append(
            {
                "title": clean_text(p.get("title", {}).get("rendered", "")),
                "slug": p.get("slug") or "",
                "content": "\n".join(md_lines).strip() or clean_text(p.get("excerpt", {}).get("rendered", "")),
                "author": "F13 Technologies",
                "status": "published",
                "category": post_cat,
                "featured_image_url": featured or None,
                "date": p.get("date") or "",
            }
        )

    summary = {
        "source": BASE_URL,
        "site_logo": site_logo,
        "contact_global": contact_global,
        "categories": len(CATEGORIES),
        "pages": len(scraped_pages),
        "posts": len(scraped_posts),
        "images": sum(1 for m in all_media.values() if m["type"] == "image"),
        "videos": sum(1 for m in all_media.values() if m["type"] == "video"),
    }

    out_json.write_text(
        json.dumps(
            {
                "summary": summary,
                "categories": [
                    {"name": n, "slug": s, "description": d, "section_type": st, "sort_order": o}
                    for n, s, d, st, o in CATEGORIES
                ],
                "pages": scraped_pages,
                "posts": scraped_posts,
                "media": list(all_media.values()),
            },
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    # ------------------------------------------------------------------
    # Generate clean, idempotent SQL seed file for Supabase SQL Editor
    # ------------------------------------------------------------------
    sql: list[str] = [
        "-- ============================================================================",
        "-- PulseCMS Seed: Scraped from https://www.f13.tech/",
        f"-- Categories: {summary['categories']} | Pages: {summary['pages']} | Posts: {summary['posts']} | Images: {summary['images']} | Videos: {summary['videos']}",
        "-- Idempotent & safe to re-run (uses ON CONFLICT / cleanup of previous f13 blocks).",
        "-- Run AFTER supabase/migrations/20261229113000_dynamic_cms_upgrade.sql",
        "-- ============================================================================",
        "",
        "BEGIN;",
        "",
        "-- 1. Categories (existing + new sections found on f13.tech)",
    ]

    for name, slug, desc, sec_type, order in CATEGORIES:
        sql.append(
            "INSERT INTO public.categories (name, slug, description, section_type, sort_order) "
            f"VALUES ({sql_str(name)}, {sql_str(slug)}, {sql_str(desc)}, {sql_str(sec_type)}, {order}) "
            "ON CONFLICT (slug) DO UPDATE SET "
            "name = EXCLUDED.name, description = EXCLUDED.description, "
            "section_type = EXCLUDED.section_type, sort_order = EXCLUDED.sort_order;"
        )

    sql.append("")
    sql.append("-- 2. Pages (page-wise structure mapped to matching CMS categories)")
    for idx, pg in enumerate(scraped_pages, start=1):
        sql.append(
            "INSERT INTO public.pages (title, slug, description, category, status, seo_title, seo_description, sort_order) "
            f"VALUES ({sql_str(pg['title'])}, {sql_str(pg['slug'])}, {sql_str(pg['description'])}, "
            f"{sql_str(pg['category'])}, 'published', {sql_str(pg['title'] + ' | F13 Technologies')}, "
            f"{sql_str(pg['description'])}, {idx}) "
            "ON CONFLICT (slug) DO UPDATE SET "
            "title = EXCLUDED.title, description = EXCLUDED.description, category = EXCLUDED.category, "
            "status = 'published', seo_title = EXCLUDED.seo_title, seo_description = EXCLUDED.seo_description, "
            "sort_order = EXCLUDED.sort_order;"
        )

    sql.append("")
    sql.append("-- 3. Clear previously seeded f13 content_blocks for clean re-import")
    sql.append("DELETE FROM public.content_blocks WHERE metadata->>'source' = 'f13.tech';")
    sql.append("")
    sql.append("-- 4. Content Blocks (Text, Headings, Images, Videos, Contact Info)")

    block_count = 0
    for pg in scraped_pages:
        ext = pg["extracted"]
        page_slug = pg["slug"]
        cat_slug = pg["category"]
        order = 1

        # Add clean section text blocks (cap very long legal docs cleanly into readable blocks)
        for sec in ext["sections"][:30]:
            heading = sec["heading"] or pg["title"]
            body_text = "\n\n".join(sec["items"]).strip()
            if not body_text and not sec["heading"]:
                continue
            # Keep block body tidy and readable
            if len(body_text) > 5000:
                body_text = body_text[:5000] + "\n\n..."
            btype = "heading" if not body_text else "text"
            meta = json.dumps({"source": "f13.tech", "source_url": pg["url"], "badge": pg["title"]})
            sql.append(
                "INSERT INTO public.content_blocks (page_id, category, block_type, title, subtitle, content, metadata, sort_order, status) "
                f"VALUES ((SELECT id FROM public.pages WHERE slug = {sql_str(page_slug)} LIMIT 1), "
                f"{sql_str(cat_slug)}, {sql_str(btype)}, {sql_str(heading[:180])}, {sql_str(pg['title'][:120])}, "
                f"{sql_str(body_text)}, {sql_str(meta)}::jsonb, {order}, 'published');"
            )
            order += 1
            block_count += 1

        # Add Images (up to 15 unique images per page so dashboard stays snappy)
        for img in ext["images"][:15]:
            alt = img["alt"] or f"{pg['title']} Image"
            meta = json.dumps({"source": "f13.tech", "source_url": pg["url"]})
            sql.append(
                "INSERT INTO public.content_blocks (page_id, category, block_type, title, subtitle, content, media_url, metadata, sort_order, status) "
                f"VALUES ((SELECT id FROM public.pages WHERE slug = {sql_str(page_slug)} LIMIT 1), "
                f"{sql_str(cat_slug)}, 'image', {sql_str(alt[:180])}, {sql_str(pg['title'][:120])}, '', "
                f"{sql_str(img['url'])}, {sql_str(meta)}::jsonb, {order}, 'published');"
            )
            order += 1
            block_count += 1

        # Add ALL Videos found on this page
        for vid in ext["videos"]:
            meta = json.dumps({"source": "f13.tech", "source_url": pg["url"]})
            sql.append(
                "INSERT INTO public.content_blocks (page_id, category, block_type, title, subtitle, content, media_url, metadata, sort_order, status) "
                f"VALUES ((SELECT id FROM public.pages WHERE slug = {sql_str(page_slug)} LIMIT 1), "
                f"{sql_str(cat_slug)}, 'video', {sql_str(vid['title'][:180])}, {sql_str(pg['title'][:120])}, '', "
                f"{sql_str(vid['url'])}, {sql_str(meta)}::jsonb, {order}, 'published');"
            )
            order += 1
            block_count += 1

    # Add consolidated Contact Info block from scraped site
    all_emails = sorted(set(contact_global["emails"]) | {e for p in scraped_pages for e in (p.get("contacts") or {}).get("emails", [])})
    all_phones = sorted(set(contact_global["phones"]) | {ph for p in scraped_pages for ph in (p.get("contacts") or {}).get("phones", [])})
    all_socials = sorted(set(contact_global["socials"]) | {s for p in scraped_pages for s in (p.get("contacts") or {}).get("socials", [])})
    if all_emails or all_phones or all_socials:
        contact_meta = json.dumps(
            {
                "source": "f13.tech",
                "email": all_emails[0] if all_emails else "",
                "phone": all_phones[0] if all_phones else "",
                "location": "New Delhi, India",
                "badge": "Official Contact",
            }
        )
        lines = []
        if all_emails:
            lines.append("**Emails:** " + ", ".join(all_emails))
        if all_phones:
            lines.append("**Phones:** " + ", ".join(all_phones))
        if all_socials:
            lines.append("**Social Links:**\n" + "\n".join(f"- {s}" for s in all_socials))
        sql.append(
            "INSERT INTO public.content_blocks (page_id, category, block_type, title, subtitle, content, metadata, sort_order, status) "
            f"VALUES ((SELECT id FROM public.pages WHERE slug = 'contact-us' LIMIT 1), "
            f"'contact', 'contact_info', 'F13 Technologies Contact Channels', 'Official Directory', "
            f"{sql_str(chr(10).join(lines))}, {sql_str(contact_meta)}::jsonb, 1, 'published');"
        )
        block_count += 1

    # Also add Meltwater case study into Projects section if present
    sql.append("")
    sql.append("-- 5. Blog Posts / Insights (from f13.tech)")
    for post in scraped_posts:
        sql.append(
            "INSERT INTO public.posts (title, slug, content, author, status, category, featured_image_url) "
            f"VALUES ({sql_str(post['title'])}, {sql_str(post['slug'])}, {sql_str(post['content'])}, "
            f"{sql_str(post['author'])}, 'published', {sql_str(post['category'])}, {sql_str(post['featured_image_url'])}) "
            "ON CONFLICT (slug) DO UPDATE SET "
            "title = EXCLUDED.title, content = EXCLUDED.content, category = EXCLUDED.category, "
            "featured_image_url = COALESCE(EXCLUDED.featured_image_url, public.posts.featured_image_url), "
            "status = 'published';"
        )

    sql.append("")
    sql.append("-- 6. Media Library (unique images & videos)")
    sql.append("DELETE FROM public.media WHERE file_url LIKE 'https://www.f13.tech/%' OR caption = 'Scraped from f13.tech';")
    for item in all_media.values():
        sql.append(
            "INSERT INTO public.media (file_name, file_url, media_type, category, alt_text, caption, is_external) "
            f"VALUES ({sql_str(item['name'][:160])}, {sql_str(item['url'])}, {sql_str(item['type'])}, "
            f"{sql_str(item['category'])}, {sql_str(item['name'][:160])}, 'Scraped from f13.tech', true);"
        )

    sql.append("")
    sql.append("NOTIFY pgrst, 'reload schema';")
    sql.append("COMMIT;")
    sql.append("")
    sql.append(
        "SELECT "
        "(SELECT count(*) FROM public.categories) AS categories, "
        "(SELECT count(*) FROM public.pages) AS pages, "
        "(SELECT count(*) FROM public.content_blocks) AS content_blocks, "
        "(SELECT count(*) FROM public.posts) AS posts, "
        "(SELECT count(*) FROM public.media) AS media;"
    )

    out_sql.write_text("\n".join(sql), encoding="utf-8")
    summary["blocks"] = block_count
    print("DONE!", json.dumps(summary, indent=2))
    print(f"Wrote: {out_json}")
    print(f"Wrote: {out_sql} ({out_sql.stat().st_size:,} bytes)")


if __name__ == "__main__":
    main()
