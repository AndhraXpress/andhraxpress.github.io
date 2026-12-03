#!/usr/bin/env python3
"""Content filter: keep news videos, paper clippings and data posts; drop tagged tweets.

Rules live in site.json under "filter" so they can be tuned without code changes.
Image judgements (clipping vs chart vs photo) are cached in data/media_cache.json
so CI only downloads and OCRs new images.
"""
from __future__ import annotations

import json, re, unicodedata, urllib.request, hashlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CACHE_PATH = ROOT / "data" / "media_cache.json"
REPORT_PATH = ROOT / "data" / "filter_report.json"
MEDIA_TMP = Path("/tmp/andhraxpress-media")

URL_RE = re.compile(r"https?://[^\s<>\"']+", re.I)
MENTION_RE = re.compile(r"(?<![A-Za-z0-9_])@([A-Za-z0-9_]{1,15})(?![A-Za-z0-9_])")
TELUGU_RE = re.compile(r"[\u0C00-\u0C7F]")
YEAR_RE = re.compile(r"^(?:19|20)\d{2}$")
NUM_RE = r"(?:(?:\d{1,3}(?:,\d{2,3})+|\d+)(?:\.\d+)?)"


def nfkc(text: str) -> str:
    """Normalize fancy Unicode digits / letters (e.g. 𝟮𝟵, Ｎ) to ASCII."""
    return unicodedata.normalize("NFKC", text or "")


def visible_text(text: str, mentions_in_urls_count: bool) -> str:
    """Text a reader sees. By default URLs are stripped so an @ inside a link is ignored."""
    if mentions_in_urls_count:
        return text or ""
    return URL_RE.sub(" ", text or "")


def find_mentions(text: str, cfg: dict) -> list[str]:
    vis = visible_text(text, cfg.get("mention_in_urls_counts", False))
    return MENTION_RE.findall(vis)


def _units(cfg: dict) -> list[str]:
    data = cfg.get("data") or {}
    units = list(data.get("units_en") or []) + list(data.get("units_te") or [])
    # longest first so "crores" wins over "cr"
    units.sort(key=len, reverse=True)
    return units


def find_stats(text: str, cfg: dict) -> list[str]:
    """Return distinct statistic mentions (number + unit) in visible text."""
    data = cfg.get("data") or {}
    units = _units(cfg)
    if not units:
        return []
    vis = nfkc(visible_text(text, False))
    # allow optional space / punctuation between number and unit
    unit_alt = "|".join(re.escape(u) for u in units)
    patterns = [
        re.compile(rf"({NUM_RE})\s*(?:[-–—+/])?\s*({unit_alt})", re.I),
        re.compile(rf"({unit_alt})\s*\.?\s*({NUM_RE})", re.I),
    ]
    found = []
    seen = set()
    for pat in patterns:
        for m in pat.finditer(vis):
            a, b = m.group(1), m.group(2)
            num, unit = (a, b) if re.match(NUM_RE, a) else (b, a)
            if YEAR_RE.match(num.replace(",", "")) and unit.isdigit():
                continue
            key = re.sub(r"\s+", "", m.group(0)).lower()
            if key not in seen:
                seen.add(key)
                found.append(m.group(0).strip())
    # tables: several large comma-formatted figures (13,208 / 10,330) even without a unit word
    comma_nums = re.findall(r"\d{1,3}(?:,\d{2,3})+(?:\.\d+)?", vis)
    comma_nums = [n for n in comma_nums if not YEAR_RE.match(n.replace(",", ""))]
    need = int((data.get("min_comma_numbers") or 2))
    if len(comma_nums) >= need:
        for n in comma_nums:
            key = "comma:" + n
            if key not in seen:
                seen.add(key)
                found.append(n)
    return found


# ------------------------------------------------------------------ images
def _pbs_large(url: str) -> str:
    if "pbs.twimg.com/media/" in url and "?" not in url and "." in url.rsplit("/", 1)[-1]:
        stem, ext = url.rsplit(".", 1)
        return f"{stem}?format={ext}&name=large"
    return url


def _download(url: str, dest: Path) -> bool:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists() and dest.stat().st_size > 500:
        return True
    req = urllib.request.Request(
        _pbs_large(url),
        headers={"User-Agent": "andhraxpress-site/1.0 (news archive; +https://andhraxpress.github.io)"},
    )
    try:
        with urllib.request.urlopen(req, timeout=25) as r:
            dest.write_bytes(r.read())
        return dest.stat().st_size > 500
    except Exception:
        return False


def _ocr_metrics(path: Path, min_conf: int) -> dict:
    from PIL import Image, ImageOps
    import pytesseract

    im = Image.open(path).convert("RGB")
    w, h = im.size
    if max(w, h) > 1400:
        s = 1400 / max(w, h)
        im = im.resize((int(w * s), int(h * s)), Image.Resampling.LANCZOS)
    gray = ImageOps.grayscale(im)
    data = pytesseract.image_to_data(gray, lang="tel+eng", config="--psm 6", output_type=pytesseract.Output.DICT)
    words = []
    for t, c, line_no in zip(data["text"], data["conf"], data["line_num"]):
        t = (t or "").strip()
        if not t:
            continue
        try:
            conf = float(c)
        except (TypeError, ValueError):
            conf = -1
        words.append((t, conf, line_no))
    good = [(t, c, ln) for t, c, ln in words if c >= min_conf]
    good_text = " ".join(t for t, _, _ in good)
    all_text = " ".join(t for t, _, _ in words)
    lines = {ln for _, _, ln in good}
    te = len(TELUGU_RE.findall(good_text))
    digits = sum(ch.isdigit() for ch in good_text)
    long_te = sum(1 for t, _, _ in good if len(TELUGU_RE.findall(t)) >= 5)
    avg = (sum(c for _, c, _ in words) / len(words)) if words else 0
    return {
        "width": w,
        "height": h,
        "good_chars": len(re.sub(r"\s+", "", good_text)),
        "good_words": len(good),
        "good_lines": len(lines),
        "telugu_chars": te,
        "digits": digits,
        "long_telugu_words": long_te,
        "avg_confidence": round(avg, 1),
        "preview": good_text[:400],
        "all_preview": all_text[:200],
    }


def _contains_any(text: str, needles: list[str]) -> str | None:
    low = text.lower()
    for n in needles or []:
        if n.lower() in low:
            return n
    return None


def classify_image(metrics: dict, ocr_text: str, cfg: dict, stats_in_ocr: list[str]) -> tuple[list[str], str]:
    """Return (categories, reason) for one photo. Categories subset of {clipping, data}."""
    cl = cfg.get("clipping") or {}
    dcfg = cfg.get("data") or {}
    cats, reasons = [], []

    tweet_ui = _contains_any(ocr_text, cl.get("tweet_ui_markers") or [])
    # A tweet screenshot often also has an @handle in the OCR
    looks_like_tweet = bool(tweet_ui) or (
        MENTION_RE.search(ocr_text) and re.search(r"\b(?:am|pm)\s*[-–·.]?\s*\d{1,2}", ocr_text, re.I)
    )

    masthead = _contains_any(ocr_text, cl.get("mastheads") or [])
    doc = _contains_any(ocr_text, cl.get("document_markers") or [])
    dense = metrics["good_chars"] >= int(cl.get("min_good_chars", 200)) and metrics["good_lines"] >= int(cl.get("min_good_lines", 8))
    short_clip = (
        metrics["good_chars"] >= int(cl.get("short_clip_min_good_chars", 80))
        and metrics["telugu_chars"] >= int(cl.get("short_clip_min_telugu_chars", 50))
        and metrics["long_telugu_words"] >= int(cl.get("short_clip_min_long_telugu_words", 8))
    )

    if not looks_like_tweet and (masthead or doc or dense or short_clip):
        cats.append("clipping")
        if masthead:
            reasons.append(f"masthead:{masthead}")
        elif doc:
            reasons.append(f"document:{doc}")
        elif dense:
            reasons.append(f"dense-text:{metrics['good_chars']}c/{metrics['good_lines']}l")
        else:
            reasons.append(f"short-telugu-clip:{metrics['telugu_chars']}te")

    # data image: tables, charts, infographics (may also be a clipping)
    enough_digits = metrics["digits"] >= int(dcfg.get("image_min_digits", 20)) and metrics["good_chars"] >= int(
        dcfg.get("image_min_good_chars", 120)
    )
    if stats_in_ocr or enough_digits:
        cats.append("data")
        if stats_in_ocr:
            reasons.append("ocr-stats:" + ",".join(stats_in_ocr[:4]))
        else:
            reasons.append(f"table-digits:{metrics['digits']}")

    return cats, "; ".join(reasons) or "photo"


def inspect_photo(url: str, cfg: dict, cache: dict) -> dict:
    if url in cache and cache[url].get("ok"):
        return cache[url]
    rec = {"url": url, "ok": False, "categories": [], "reason": "download-or-ocr-failed"}
    name = url.split("/")[-1].split("?")[0] or hashlib.sha1(url.encode()).hexdigest()[:16]
    dest = MEDIA_TMP / name
    if not _download(url, dest):
        cache[url] = rec
        return rec
    try:
        min_conf = int((cfg.get("clipping") or {}).get("min_word_confidence", 50))
        metrics = _ocr_metrics(dest, min_conf)
        ocr_text = metrics.get("preview") or ""
        stats = find_stats(ocr_text, cfg)
        cats, reason = classify_image(metrics, ocr_text, cfg, stats)
        rec = {"url": url, "ok": True, "categories": cats, "reason": reason, "metrics": {
            k: metrics[k] for k in ("width", "height", "good_chars", "good_lines", "telugu_chars", "digits", "long_telugu_words", "avg_confidence")
        }, "preview": ocr_text[:240]}
    except Exception as e:
        rec["reason"] = f"ocr-error:{type(e).__name__}"
    cache[url] = rec
    return rec


# ------------------------------------------------------------------ posts
def classify_post(post: dict, cfg: dict, cache: dict) -> dict:
    text = post.get("text") or ""
    mentions = find_mentions(text, cfg) if cfg.get("exclude_mentions", True) else []
    if mentions:
        return {
            "id": post["id"],
            "included": False,
            "categories": [],
            "reason": "tagged-tweet",
            "mentions": mentions,
        }

    categories: list[str] = []
    reasons: list[str] = []

    media_types = {m.get("type") for m in post.get("media") or []}
    video_types = set(cfg.get("video_media_types") or ["video"])
    if media_types & video_types:
        categories.append("video")
        reasons.append("native-video")

    for m in post.get("media") or []:
        if m.get("type") != "photo" or not m.get("url"):
            continue
        rec = inspect_photo(m["url"], cfg, cache)
        for c in rec.get("categories") or []:
            if c not in categories:
                categories.append(c)
        if rec.get("categories"):
            reasons.append(f"image:{rec.get('reason')}")

    stats = find_stats(text, cfg)
    min_hits = int((cfg.get("data") or {}).get("min_stat_hits", 1))
    if len(stats) >= min_hits:
        if "data" not in categories:
            categories.append("data")
        reasons.append("text-stats:" + ",".join(stats[:6]))

    if categories:
        return {
            "id": post["id"],
            "included": True,
            "categories": categories,
            "reason": "; ".join(reasons),
            "mentions": [],
            "stats": stats,
        }
    return {
        "id": post["id"],
        "included": False,
        "categories": [],
        "reason": "not-video-clipping-or-data",
        "mentions": [],
    }


def apply_filter(posts: list, site_cfg: dict, cache: dict | None = None) -> tuple[list, dict]:
    cfg = site_cfg.get("filter") or {}
    if cache is None:
        cache = json.loads(CACHE_PATH.read_text()) if CACHE_PATH.exists() else {}
    decisions = [classify_post(p, cfg, cache) for p in posts]
    by_id = {d["id"]: d for d in decisions}
    included = [p for p in posts if by_id[p["id"]]["included"]]
    for p in included:
        p["filter"] = {"categories": by_id[p["id"]]["categories"], "reason": by_id[p["id"]]["reason"]}

    def count(cat):
        return sum(1 for d in decisions if d["included"] and cat in d["categories"])

    summary = {
        "posts_in_data": len(posts),
        "included": len(included),
        "by_category": {"video": count("video"), "clipping": count("clipping"), "data": count("data")},
        "excluded_tagged": sum(1 for d in decisions if d["reason"] == "tagged-tweet"),
        "excluded_other": sum(1 for d in decisions if d["reason"] == "not-video-clipping-or-data"),
        "excluded_failed_image_only": 0,
        "posts": [
            {
                "id": d["id"],
                "included": d["included"],
                "categories": d["categories"],
                "reason": d["reason"],
                "mentions": d.get("mentions") or [],
                "text": next((p["text"][:180] for p in posts if p["id"] == d["id"]), ""),
            }
            for d in decisions
        ],
    }
    return included, summary, cache


def save_cache(cache: dict):
    CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    CACHE_PATH.write_text(json.dumps(cache, ensure_ascii=False, indent=1) + "\n")


def save_report(summary: dict):
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(json.dumps(summary, ensure_ascii=False, indent=1) + "\n")


if __name__ == "__main__":
    cfg = json.loads((ROOT / "site.json").read_text())
    posts = json.loads((ROOT / "data" / "posts.json").read_text())["posts"]
    included, summary, cache = apply_filter(posts, cfg)
    save_cache(cache)
    save_report(summary)
    print(json.dumps({k: summary[k] for k in summary if k != "posts"}, indent=2))
