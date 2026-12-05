#!/usr/bin/env python3
"""Static site generator: data/posts.json -> site/  (pages, tag pages, sitemaps, RSS, robots, 404)."""
import argparse, json, os, re, shutil, sys, unicodedata
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from pathlib import Path
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

from jinja2 import Environment, FileSystemLoader, select_autoescape
from markupsafe import Markup, escape

sys.path.insert(0, str(Path(__file__).parent))
from taxonomy import DISTRICTS, TOPICS, tag_post  # noqa: E402
from filter import apply_filter, save_cache, save_report  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "site"
URL_RE = re.compile(r"https?://[^\s<>\"']+")
HASH_RE = re.compile(r"(?<![\w&])#(\w+)", re.UNICODE)
MENTION_RE = re.compile(r"(?<![\w@])@(\w{1,15})")
TELUGU = re.compile(r"[\u0C00-\u0C7F]")
LATIN = re.compile(r"[A-Za-z]")


# ---------------------------------------------------------------- text helpers
def strip_noise(text):
    """Text without URLs, hashtags and @mentions - what a reader would call the 'words'."""
    t = URL_RE.sub(" ", text)
    t = HASH_RE.sub(" ", t)
    t = MENTION_RE.sub(" ", t)
    return re.sub(r"[ \t]+", " ", t)


def letters(text):
    return sum(1 for ch in text if ch.isalpha() or unicodedata.category(ch) in ("Mn", "Mc"))


def detect_lang(text):
    te, la = len(TELUGU.findall(text)), len(LATIN.findall(text))
    if te + la == 0:
        return "en"
    return "te" if te >= 0.3 * (te + la) else "en"


def trim(text, limit):
    """Cut at a word boundary (never inside a Telugu cluster) and add an ellipsis if cut."""
    text = text.strip()
    if len(text) <= limit:
        return text, False
    cut = text[: limit - 1]
    sp = cut.rfind(" ")
    if sp >= limit * 0.5:
        cut = cut[:sp]
    while cut and unicodedata.category(text[len(cut)] if len(cut) < len(text) else " ").startswith("M"):
        cut = cut[:-1]  # do not split a combining sequence
    cut = cut.rstrip(" ,.;:-–—…!?")
    return cut + "…", True


def lead_clean(s):
    s = s.strip()
    while s and not (s[0].isalnum() or s[0] in "₹\"'“‘(" or TELUGU.match(s[0])):
        s = s[1:].lstrip()
    return s


def make_title(text):
    """First meaningful line, <= 60 characters."""
    for line in strip_noise(text).split("\n"):
        line = lead_clean(re.sub(r"\s+", " ", line))
        if letters(line) >= 8:
            title, cut = trim(line, 60)
            return title, (not cut), line
    return "", False, ""


def ascii_slug(text, tags, dt):
    words = re.findall(r"[A-Za-z][A-Za-z0-9]{1,}", strip_noise(text))
    seen, out = set(), []
    for w in words:
        w = w.lower()
        if w in seen or w in {"the", "and", "for", "are", "with", "that", "this", "from"}:
            continue
        seen.add(w)
        out.append(w)
        if len(out) == 6:
            break
    if len(out) < 2:
        out = (tags[:2] or ["andhra", "news"]) + ["update", f"{dt:%d%b}".lower()]
        out = [re.sub(r"[^a-z0-9-]", "", o) for o in out]
    slug = "-".join(out)[:55].strip("-")
    return slug or "andhra-news"


# ----------------------------------------------------------------- build model
def build_model(cfg, posts, now):
    tz = ZoneInfo(cfg["timezone"])
    arts, skipped = [], 0
    for p in posts:
        dt = datetime.fromisoformat(p["created_at"].replace("Z", "+00:00")).astimezone(tz)
        text = p["text"]
        words = strip_noise(text)
        title, title_is_full, first_line = make_title(text)
        if not title:
            # Media-led posts (a video, a clipping) may have a short caption.
            seed = lead_clean(re.sub(r"\s+", " ", words)) or "Andhra Pradesh news update"
            title, title_is_full, first_line = trim(seed, 60)[0], False, seed
        dists, tops = tag_post(text)
        lang = detect_lang(words)
        # description: the rest of the text after the headline, else everything
        body_plain = re.sub(r"\s+", " ", words).strip()
        rest = body_plain
        if title_is_full and body_plain.startswith(first_line):
            rest = body_plain[len(first_line):].strip() or body_plain
        desc, _ = trim(rest, 155)
        body = text.strip()
        if title_is_full and body.startswith(first_line) and body[len(first_line):].strip():
            body = body[len(first_line):].strip()
        slug = ascii_slug(text, dists + tops, dt)
        path = f"/news/{dt:%Y}/{dt:%m}/{slug}-{p['id']}/"
        a = dict(p)
        a.update(
            dt=dt, title=title, title_is_full=title_is_full, first_line=first_line, desc=desc, lang=lang,
            path=path, body=body, districts=dists, topics=tops, plain=body_plain, slug=slug,
            image=(p["media"][0] if p.get("media") else None),
        )
        arts.append(a)
    arts.sort(key=lambda a: a["dt"], reverse=True)
    # Unique <title> and meta description per page: disambiguate repeats with the date (then time).
    for field, limit in (("title", None), ("desc", None)):
        counts = defaultdict(int)
        for a in arts:
            counts[a[field]] += 1
        for a in arts:
            if counts[a[field]] > 1:
                d = f"{a['dt'].day} {a['dt']:%b %Y}"
                a[field] = f"{a[field]} – {d}" if field == "title" else f"{d}: {a[field]}"
        counts = defaultdict(int)
        for a in arts:
            counts[a[field]] += 1
        for a in arts:
            if counts[a[field]] > 1:
                t = f"{a['dt']:%H:%M}"
                a[field] = f"{a[field]} {t}" if field == "title" else f"{t} {a[field]}"
    return arts, skipped


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--now", help="ISO time to treat as 'now' (default: current UTC)")
    ap.add_argument("--base-url", help="override base_url from site.json")
    ap.add_argument("--out", default=str(OUT))
    args = ap.parse_args()

    cfg = json.loads((ROOT / "site.json").read_text())
    base_url = (args.base_url or os.environ.get("SITE_BASE_URL") or cfg["base_url"]).rstrip("/")
    cfg["base_url"] = base_url
    base_path = urlparse(base_url).path.rstrip("/")
    now = datetime.fromisoformat(args.now) if args.now else datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    tz = ZoneInfo(cfg["timezone"])
    out = Path(args.out)

    data = json.loads((ROOT / "data" / "posts.json").read_text())
    included, report, cache = apply_filter(data["posts"], cfg)
    save_cache(cache)
    save_report(report)
    arts, skipped = build_model(cfg, included, now)

    # --- tag indexes
    by_dist, by_topic = defaultdict(list), defaultdict(list)
    for a in arts:
        for d in a["districts"]:
            by_dist[d].append(a)
        for t in a["topics"]:
            by_topic[t].append(a)
    min_tag = cfg["min_tag_posts"]
    dist_pages = {s: v for s, v in by_dist.items() if len(v) >= min_tag}
    topic_pages = {s: v for s, v in by_topic.items() if len(v) >= min_tag}

    def tag_url(kind, slug):
        return f"/{kind}/{slug}/"

    for a in arts:
        a["district_tags"] = [dict(slug=s, name=DISTRICTS[s][0], te=DISTRICTS[s][1], path=tag_url("district", s)) for s in a["districts"] if s in dist_pages]
        a["topic_tags"] = [dict(slug=s, name=TOPICS[s][0], te=TOPICS[s][1], path=tag_url("topic", s)) for s in a["topics"] if s in topic_pages]
        a["tags"] = a["topic_tags"] + a["district_tags"]

    months = defaultdict(list)
    for a in arts:
        months[(a["dt"].year, a["dt"].month)].append(a)

    # --- jinja
    env = Environment(loader=FileSystemLoader(ROOT / "templates"), autoescape=select_autoescape(["html", "xml"]), trim_blocks=True, lstrip_blocks=True)

    def u(path):  # internal link (respects a sub-path base URL)
        return base_path + path

    def abs_url(path):
        return base_url + path

    def pbs(url, size="large"):
        m = re.match(r"(https://pbs\.twimg\.com/media/[\w-]+)\.(\w+)$", url or "")
        return f"{m.group(1)}?format={m.group(2)}&name={size}" if m else url

    def render_text(text):
        parts = []
        for block in re.split(r"\n\s*\n", text.strip()):
            def link_url(m):
                raw = m.group(0)
                trail = ""
                while raw and raw[-1] in ".,;:!?)\u2026":
                    trail = raw[-1] + trail
                    raw = raw[:-1]
                label = re.sub(r"^https?://(www\.)?", "", raw)
                label = label if len(label) <= 48 else label[:47] + "…"
                return f'<a href="{escape(raw)}" rel="nofollow ugc noopener" target="_blank">{escape(label)}</a>{escape(trail)}'

            # escape first, then linkify on the placeholders
            tokens, last, html = [], 0, ""
            for m in URL_RE.finditer(block):
                html += str(escape(block[last:m.start()])) + link_url(m)
                last = m.end()
            html += str(escape(block[last:]))
            html = HASH_RE.sub(lambda m: f'<a class="tag" href="https://x.com/hashtag/{m.group(1)}" rel="nofollow noopener" target="_blank">#{m.group(1)}</a>', html)
            html = MENTION_RE.sub(lambda m: f'<a href="https://x.com/{m.group(1)}" rel="nofollow noopener" target="_blank">@{m.group(1)}</a>', html)
            parts.append("<p>" + html.replace("\n", "<br>") + "</p>")
        return Markup("\n".join(parts))

    def fmt_dt(dt):
        return f"{dt.day} {dt:%b %Y}, {dt:%I:%M %p}".replace(" 0", " ", 1) + " IST"

    def iso(dt):
        return dt.astimezone(tz).isoformat(timespec="seconds")

    def jsonld(obj):
        return Markup(json.dumps(obj, ensure_ascii=False, indent=None).replace("</", "<\\/"))

    env.globals.update(u=u, abs_url=abs_url, pbs=pbs, cfg=cfg, DISTRICTS=DISTRICTS, TOPICS=TOPICS, year=now.year)
    env.filters.update(render_text=render_text, fmt_dt=fmt_dt, iso=iso, jsonld=jsonld)

    css = (ROOT / "static" / "style.css").read_text()
    nav_topics = sorted(topic_pages, key=lambda s: -len(topic_pages[s]))
    nav_dists = sorted(dist_pages, key=lambda s: -len(dist_pages[s]))
    common = dict(
        css=css, build_time=now,
        nav_topics=[dict(slug=s, name=TOPICS[s][0], te=TOPICS[s][1], n=len(topic_pages[s]), path=tag_url("topic", s)) for s in nav_topics],
        nav_dists=[dict(slug=s, name=DISTRICTS[s][0], te=DISTRICTS[s][1], n=len(dist_pages[s]), path=tag_url("district", s)) for s in nav_dists],
        publisher_logo=abs_url("/static/logo.png"),
        default_image=abs_url("/static/og-default.png"),
    )

    # --- fresh output dir (never touches anything outside `out`)
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    shutil.copytree(ROOT / "static", out / "static", ignore=shutil.ignore_patterns("style.css"))
    shutil.copy(ROOT / "static" / "favicon.svg", out / "favicon.svg")

    sitemap_urls = []  # (path, lastmod, image)

    def write(path, html):
        target = out / path.lstrip("/")
        if path.endswith("/"):
            target = target / "index.html"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(html, encoding="utf-8")

    def render(tpl, **kw):
        return env.get_template(tpl).render(**common, **kw)

    # --- landing pages: pages/<slug>/page.json (+ assets/) -> /<slug>/ (static video/data pages, see README)
    featured, video_entries = [], []
    landing = [(pj, json.loads(pj.read_text(encoding="utf-8"))) for pj in sorted((ROOT / "pages").glob("*/page.json"))]
    common["featured"] = [dict(path=f"/{pg['slug']}/", title=pg["h1"], blurb=pg["blurb"]) for _, pg in landing]
    for pj, pg in landing:
        slug = pg["slug"]
        for i, r in enumerate(pg["industries"], 1):
            r["jsonld"] = {"@type": "ListItem", "position": i, "name": r["name"], "url": abs_url(f"/{slug}/#industry-{r['entry']}")}
        if (pj.parent / "assets").is_dir():
            shutil.copytree(pj.parent / "assets", out / slug, dirs_exist_ok=True)
        write(f"/{slug}/", render("video_page.html", p=pg, h1=pg["h1"], canonical=f"/{slug}/", page_title=pg["page_title"],
                                 description=pg["description"], lang="en"))
        pub = datetime.fromisoformat(pg["published"])
        sitemap_urls.append((f"/{slug}/", pub, dict(url=abs_url(f"/{slug}/og-andhra-investments-by-jagan.jpg"))))
        for v in pg.get("videos", []):
            video_entries.append(dict(page=f"/{slug}/", pub=pub, **v))

    latest = arts[: cfg["home_posts"]]
    newest = arts[0]["dt"] if arts else now

    # --- home
    write("/", render("home.html", posts=latest, total=len(arts), canonical="/", page_title=cfg["site_title"],
                       description=f"{cfg['tagline']}. Latest Andhra Pradesh news, politics and district updates from @{cfg['x_username']} on X.",
                       lang="en"))
    sitemap_urls.append(("/", newest, None))

    # --- articles
    for a in arts:
        rel = [r for r in arts if r["id"] != a["id"] and (set(r["topics"]) | set(r["districts"])) & (set(a["topics"]) | set(a["districts"]))][:5]
        if len(rel) < 5:
            rel += [r for r in arts if r["id"] != a["id"] and r not in rel][: 5 - len(rel)]
        write(a["path"], render("article.html", a=a, related=rel, canonical=a["path"], page_title=a["title"] + " | " + cfg["site_name"],
                                description=a["desc"], lang=a["lang"], og_type="article"))
        sitemap_urls.append((a["path"], a["dt"], a["image"]))

    # --- tag pages
    for kind, pages, meta in (("district", dist_pages, DISTRICTS), ("topic", topic_pages, TOPICS)):
        for slug, items in pages.items():
            name, te, _ = meta[slug]
            suffix = "District News" if kind == "district" else "News"
            title = f"{name} {suffix} – Andhra Pradesh | {cfg['site_name']}"
            desc = f"Latest {name} news and updates from Andhra Pradesh ({te}) by {cfg['site_name']} (@{cfg['x_username']}). {len(items)} stories."
            write(tag_url(kind, slug), render("tag.html", kind=kind, name=name, te=te, posts=items, canonical=tag_url(kind, slug),
                                              page_title=title, description=desc, lang="en", h1=f"{name} {suffix}"))
            sitemap_urls.append((tag_url(kind, slug), items[0]["dt"], None))

    # --- archives
    for (y, m), items in sorted(months.items(), reverse=True):
        path = f"/news/{y}/{m:02d}/"
        label = datetime(y, m, 1).strftime("%B %Y")
        write(path, render("archive.html", mode="month", label=label, posts=items, canonical=path,
                           page_title=f"Andhra Pradesh news – {label} | {cfg['site_name']}",
                           description=f"All Andhra Pradesh news and political updates from {label} by {cfg['site_name']} (@{cfg['x_username']}). {len(items)} stories.", lang="en"))
        sitemap_urls.append((path, items[0]["dt"], None))
    write("/news/", render("archive.html", mode="index", label="Archive", months=[dict(y=y, m=m, label=datetime(y, m, 1).strftime("%B %Y"), n=len(v), path=f"/news/{y}/{m:02d}/") for (y, m), v in sorted(months.items(), reverse=True)],
                           posts=arts[:50], canonical="/news/", page_title=f"News archive | {cfg['site_name']}",
                           description=f"Archive of Andhra Pradesh news, politics and updates by {cfg['site_name']} (@{cfg['x_username']}).", lang="en"))
    sitemap_urls.append(("/news/", newest, None))

    # --- about / 404
    write("/about/", render("about.html", canonical="/about/", page_title=f"About {cfg['site_name']} (@{cfg['x_username']})",
                            description=f"{cfg['site_name']} (@{cfg['x_username']}) publishes Andhra Pradesh news, politics and development updates in Telugu and English.", lang="en", total=len(arts)))
    sitemap_urls.append(("/about/", newest, None))
    write("/404.html", render("404.html", canonical="/404.html", page_title=f"Page not found | {cfg['site_name']}", description="Page not found.", lang="en", posts=latest[:8], noindex=True))

    # --- sitemap.xml
    def x(s):
        return str(escape(s))

    lines = ['<?xml version="1.0" encoding="UTF-8"?>',
             '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" xmlns:image="http://www.google.com/schemas/sitemap-image/1.1">']
    for path, lastmod, img in sitemap_urls:
        lines.append(f"<url><loc>{x(abs_url(path))}</loc><lastmod>{iso(lastmod)}</lastmod>")
        if img:
            lines.append(f"<image:image><image:loc>{x(pbs(img['url']))}</image:loc></image:image>")
        lines.append("</url>")
    lines.append("</urlset>")
    (out / "sitemap.xml").write_text("\n".join(lines) + "\n", encoding="utf-8")

    # --- Google News sitemap (last 48h)
    cutoff = now - timedelta(hours=cfg["news_sitemap_hours"])
    recent = [a for a in arts if a["dt"].astimezone(timezone.utc) >= cutoff]
    lines = ['<?xml version="1.0" encoding="UTF-8"?>',
             '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" xmlns:news="http://www.google.com/schemas/sitemap-news/0.9">']
    for a in recent[:1000]:
        lines.append(f"<url><loc>{x(abs_url(a['path']))}</loc><news:news><news:publication><news:name>{x(cfg['site_name'])}</news:name>"
                     f"<news:language>{a['lang']}</news:language></news:publication><news:publication_date>{iso(a['dt'])}</news:publication_date>"
                     f"<news:title>{x(a['title'])}</news:title></news:news></url>")
    lines.append("</urlset>")
    (out / "news_sitemap.xml").write_text("\n".join(lines) + "\n", encoding="utf-8")

    # --- RSS
    items = []
    for a in arts[: cfg["rss_posts"]]:
        cats = "".join(f"<category>{x(t['name'])}</category>" for t in a["tags"])
        items.append(f"<item><title>{x(a['title'])}</title><link>{x(abs_url(a['path']))}</link><guid isPermaLink=\"true\">{x(abs_url(a['path']))}</guid>"
                     f"<pubDate>{format_datetime(a['dt'].astimezone(timezone.utc))}</pubDate><description>{x(a['desc'])}</description>{cats}</item>")
    rss = ('<?xml version="1.0" encoding="UTF-8"?>\n<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom"><channel>'
           f"<title>{x(cfg['site_title'])}</title><link>{x(abs_url('/'))}</link><description>{x(cfg['tagline'])}</description>"
           f"<language>te-IN</language><lastBuildDate>{format_datetime(now.astimezone(timezone.utc))}</lastBuildDate>"
           f'<atom:link href="{x(abs_url("/feed.xml"))}" rel="self" type="application/rss+xml"/>' + "".join(items) + "</channel></rss>\n")
    (out / "feed.xml").write_text(rss, encoding="utf-8")

    # --- video sitemap (landing pages): one <url> per page, one <video:video> per video
    if video_entries:
        lines = ['<?xml version="1.0" encoding="UTF-8"?>',
                 '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" xmlns:video="http://www.google.com/schemas/sitemap-video/1.1">']
        for page in dict.fromkeys(v["page"] for v in video_entries):
            lines.append(f"<url><loc>{x(abs_url(page))}</loc>")
            for v in (e for e in video_entries if e["page"] == page):
                lines.append(f"<video:video><video:thumbnail_loc>{x(abs_url(page + v['cover']))}</video:thumbnail_loc>"
                             f"<video:title>{x(v['title'])}</video:title><video:description>{x(v['desc'])}</video:description>"
                             f"<video:content_loc>{x(abs_url(page + v['file']))}</video:content_loc><video:duration>{v['duration']}</video:duration>"
                             f"<video:publication_date>{iso(v['pub'])}</video:publication_date><video:family_friendly>yes</video:family_friendly></video:video>")
            lines.append("</url>")
        lines.append("</urlset>")
        (out / "video_sitemap.xml").write_text("\n".join(lines) + "\n", encoding="utf-8")

    # --- IndexNow key file (Bing/Yandex/Seznam/Naver): /<key>.txt containing the key
    if cfg.get("indexnow_key"):
        (out / f"{cfg['indexnow_key']}.txt").write_text(cfg["indexnow_key"], encoding="utf-8")

    # --- robots
    (out / "robots.txt").write_text(
        "User-agent: *\nAllow: /\n\n"
        f"Sitemap: {abs_url('/sitemap.xml')}\nSitemap: {abs_url('/news_sitemap.xml')}\n"
        + (f"Sitemap: {abs_url('/video_sitemap.xml')}\n" if video_entries else ""), encoding="utf-8")

    print(json.dumps(dict(posts_in_data=len(data["posts"]), included=report["included"],
                          by_category=report["by_category"],
                          excluded_tagged=report["excluded_tagged"], excluded_other=report["excluded_other"],
                          articles=len(arts), skipped_thin=skipped, district_pages=len(dist_pages),
                          topic_pages=len(topic_pages), month_pages=len(months), news_sitemap_items=len(recent),
                          sitemap_urls=len(sitemap_urls), base_url=base_url, out=str(out))))


if __name__ == "__main__":
    main()
