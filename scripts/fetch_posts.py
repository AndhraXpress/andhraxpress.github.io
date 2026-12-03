#!/usr/bin/env python3
"""Fetch new posts of the account via the X API v2 and merge them into data/posts.json.

Needs the env var X_BEARER_TOKEN (an app-only Bearer Token from the X developer portal).
Only original posts are kept (replies and retweets are excluded by the API call).
Run:  python scripts/fetch_posts.py [--max-pages 5]
"""
import argparse, json, os, sys, time, urllib.parse, urllib.request, urllib.error
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from xposts import normalize, is_reply_or_retweet  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
POSTS = ROOT / "data" / "posts.json"
CFG = json.loads((ROOT / "site.json").read_text())
API = "https://api.x.com/2"


def api_get(path, params, token):
    url = f"{API}{path}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}", "User-Agent": "andhraxpress-site/1.0"})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", "replace")[:300]
            if e.code == 429 and attempt < 2:
                reset = int(e.headers.get("x-rate-limit-reset", "0") or 0)
                time.sleep(min(max(reset - time.time(), 5), 60))
                continue
            if e.code >= 500 and attempt < 2:
                time.sleep(5 * (attempt + 1))
                continue
            raise SystemExit(f"X API error {e.code} on {path}: {body}")
    raise SystemExit("X API: too many retries")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-pages", type=int, default=5, help="pages of up to 100 posts per run")
    args = ap.parse_args()

    token = os.environ.get("X_BEARER_TOKEN", "").strip()
    if not token:
        print("X_BEARER_TOKEN is not set - nothing fetched.", file=sys.stderr)
        return 2

    data = json.loads(POSTS.read_text()) if POSTS.exists() else {"posts": []}
    existing = {p["id"]: p for p in data["posts"]}
    since_id = max(existing, key=int) if existing else None

    user_id = CFG.get("x_user_id") or api_get(f"/users/by/username/{CFG['x_username']}", {}, token)["data"]["id"]

    params = {
        "max_results": 100,
        "exclude": "retweets,replies",
        "tweet.fields": "created_at,public_metrics,lang,note_tweet,attachments,entities,referenced_tweets",
        "expansions": "attachments.media_keys",
        "media.fields": "type,url,preview_image_url,width,height,alt_text",
    }
    if since_id:
        params["since_id"] = since_id
    new = 0
    for _ in range(args.max_pages):
        res = api_get(f"/users/{user_id}/tweets", params, token)
        media_index = {m["media_key"]: m for m in res.get("includes", {}).get("media", [])}
        for p in res.get("data", []) or []:
            if is_reply_or_retweet(p):
                continue
            if p["id"] not in existing:
                new += 1
            existing[p["id"]] = normalize(p, media_index)
        nxt = (res.get("meta") or {}).get("next_token")
        if not nxt:
            break
        params["pagination_token"] = nxt

    # refresh metrics of recent posts is not attempted (keeps API usage low)
    posts = sorted(existing.values(), key=lambda p: int(p["id"]), reverse=True)
    out = {"account": CFG["x_username"], "post_count": len(posts), "posts": posts}
    POSTS.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n")
    print(f"fetched {new} new posts, {len(posts)} total")
    return 0


if __name__ == "__main__":
    sys.exit(main())
