#!/usr/bin/env python3
"""Ping IndexNow (Bing, Yandex, Seznam, Naver) with the URLs that are new or changed since the last deploy.

Google does not support IndexNow; it discovers pages through sitemap.xml (submit it in Search Console).

  python scripts/indexnow.py --old /tmp/old_sitemap.xml --new site/sitemap.xml [--dry-run] [--all]

--old is the sitemap that was live BEFORE this deploy (missing/empty => every URL counts as new).
Always exits 0 so a failed ping can never break the site refresh; the result is printed.
"""
import argparse, json, re, sys, urllib.request, urllib.error
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENDPOINT = "https://api.indexnow.org/indexnow"
URL_RE = re.compile(r"<url>\s*<loc>(.*?)</loc>(?:\s*<lastmod>(.*?)</lastmod>)?", re.S)


def read_sitemap(path):
    try:
        text = Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return {}
    if "<urlset" not in text:
        return {}
    unesc = lambda s: s.replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">")
    return {unesc(m.group(1).strip()): (m.group(2) or "").strip() for m in URL_RE.finditer(text)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--old")
    ap.add_argument("--new", default=str(ROOT / "site" / "sitemap.xml"))
    ap.add_argument("--all", action="store_true", help="ping every URL in the new sitemap")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    cfg = json.loads((ROOT / "site.json").read_text(encoding="utf-8"))
    key, base = cfg.get("indexnow_key"), cfg["base_url"].rstrip("/")
    if not key:
        print("indexnow: no indexnow_key in site.json, skipping")
        return 0
    new = read_sitemap(args.new)
    old = {} if args.all or not args.old else read_sitemap(args.old)
    urls = [u for u, lm in new.items() if old.get(u) != lm]
    print(f"indexnow: {len(new)} URLs in sitemap, {len(old)} in previous, {len(urls)} new or changed")
    if not urls:
        print("indexnow: nothing to ping")
        return 0
    host = re.sub(r"^https?://", "", base).split("/")[0]
    payload = {"host": host, "key": key, "keyLocation": f"{base}/{key}.txt", "urlList": urls[:10000]}
    if args.dry_run:
        print(json.dumps(payload, ensure_ascii=False)[:1500])
        return 0
    req = urllib.request.Request(ENDPOINT, data=json.dumps(payload).encode(), method="POST",
                                 headers={"Content-Type": "application/json; charset=utf-8", "User-Agent": "andhranow-indexnow/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            print(f"indexnow: HTTP {r.status} ({len(payload['urlList'])} URLs submitted)")
    except urllib.error.HTTPError as e:
        # 200/202 = accepted; 202 also means key validation is pending. 4xx/429 are reported but never fatal.
        print(f"indexnow: HTTP {e.code} {e.reason} {e.read()[:200]!r}")
    except Exception as e:  # network trouble
        print(f"indexnow: ping failed: {e}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
