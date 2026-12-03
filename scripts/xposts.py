"""Normalise X API v2 post payloads into the compact schema stored in data/posts.json."""
import re

TCO = re.compile(r"https?://t\.co/\w+")


def _clean_text(text, entities, media_keys_urls):
    """Replace t.co links with real URLs; drop links that only point at attached media."""
    urls = (entities or {}).get("urls", []) or []
    for u in urls:
        short = u.get("url")
        if not short:
            continue
        expanded = u.get("expanded_url") or short
        is_media = bool(u.get("media_key")) or "/photo/" in expanded or "/video/" in expanded
        # a link back to the post itself (quote/self reference) adds nothing
        text = text.replace(short, "" if is_media else expanded)
    # leftover t.co links (e.g. quoted posts) carry no information
    text = TCO.sub("", text)
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def normalize(post, media_index):
    """post: one item of `data[]`; media_index: media_key -> media object (includes.media)."""
    note = post.get("note_tweet") or {}
    text = note.get("text") or post.get("text") or ""
    entities = note.get("entities") or post.get("entities") or {}
    # urls for t.co replacement may live on the base post entities even for long posts
    merged = {"urls": list((post.get("entities") or {}).get("urls", [])) + list(entities.get("urls", []))}
    text = _clean_text(text, merged, None)
    media = []
    for key in (post.get("attachments") or {}).get("media_keys", []) or []:
        m = media_index.get(key)
        if not m:
            continue
        url = m.get("url") if m.get("type") == "photo" else m.get("preview_image_url")
        if not url:
            continue
        media.append({
            "type": m.get("type"),
            "url": url,
            "width": m.get("width"),
            "height": m.get("height"),
            "alt": (m.get("alt_text") or "") if not (m.get("alt_text") or "").startswith("http") else "",
        })
    pm = post.get("public_metrics") or {}
    return {
        "id": post["id"],
        "created_at": post["created_at"],
        "text": text,
        "lang": post.get("lang"),
        "media": media,
        "metrics": {
            "likes": pm.get("like_count", 0),
            "reposts": pm.get("retweet_count", 0),
            "replies": pm.get("reply_count", 0),
            "quotes": pm.get("quote_count", 0),
            "views": pm.get("impression_count", 0),
            "bookmarks": pm.get("bookmark_count", 0),
        },
        "url": "https://x.com/AndhraXpress/status/" + post["id"],
    }


def is_reply_or_retweet(post):
    for r in post.get("referenced_tweets") or []:
        if r.get("type") in ("retweeted", "replied_to"):
            return True
    return False
