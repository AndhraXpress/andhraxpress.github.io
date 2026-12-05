# AndhraNow – Andhra Pradesh news site (@AndhraXpress)

A static, tracker-free news website generated from the posts of the X account
[@AndhraXpress](https://x.com/AndhraXpress). It is built for Google indexing: one
NewsArticle page per post, district and topic pages, Google News sitemap, RSS, and a
call-to-action on every page that sends readers back to X.

Hosted free on GitHub Pages at **https://andhraxpress.github.io/** (repo `AndhraXpress/andhraxpress.github.io`).
A GitHub Action refreshes it every hour.

## What gets generated (`site/`)

| URL | What |
| --- | --- |
| `/` | Homepage, latest 30 stories, topic and district chips |
| `/news/YYYY/MM/<slug>-<id>/` | One article per post: title ≤ 60 chars, meta description, canonical, Open Graph, Twitter card, `NewsArticle` + `BreadcrumbList` JSON-LD, `lang` te/en, "Read on X" and "Follow @AndhraXpress" buttons |
| `/news/`, `/news/YYYY/MM/` | Archive |
| `/district/<name>/`, `/topic/<name>/` | Auto-tagged by AP district and topic keywords (English and Telugu) – see `scripts/taxonomy.py` |
| `/about/` | About page with `NewsMediaOrganization` JSON-LD, `sameAs` the X profile |
| `/sitemap.xml`, `/news_sitemap.xml` | Full sitemap and Google News sitemap (last 48 h) |
| `/feed.xml`, `/robots.txt`, `/404.html` | RSS, robots, 404 |

Only three kinds of original posts are published (rules and keywords are in `site.json` under `filter`, so they can be tuned without editing code):

1. **News videos** – the post has native X video (reaction GIFs alone are not enough).
2. **Paper clippings** – a photo that looks like a newspaper / e-paper clipping or an official document (Telugu/English OCR, text density, mastheads such as Eenadu, Sakshi, Prajasakti, Andhra Jyothy).
3. **Data** – the caption or an image contains figures and units (%, ₹, crore, lakh, seats, votes, and the Telugu equivalents), or the image is a chart, table or infographic.

**Tagged tweets are excluded:** if the visible text contains an `@handle` of another account, the post is left off, even if it also has a video or a clipping. An `@` that appears only inside an expanded URL does not count. Replies and retweets are already excluded when posts are fetched.

`data/posts.json` stays complete (so a change to the rules can be replayed). Each run writes `data/filter_report.json` (per-post include/exclude reason) and `data/media_cache.json` (OCR judgements, so CI only downloads new images). Tesseract with the Telugu language pack is required in CI; the workflow installs it.

Very short captions on a video or a clipping still get a page. Change the thresholds and keyword lists in `site.json` to adjust.

## Files

```
site.json                 single config: base_url, names, X handle, thresholds
data/posts.json           the posts (id, created_at, text, media, metrics) — unfiltered
data/filter_report.json   per-post include/exclude reason (video / clipping / data / tagged)
data/media_cache.json     cached OCR judgements for photos
scripts/fetch_posts.py    pulls new posts from the X API v2 (needs X_BEARER_TOKEN)
scripts/generate.py       posts.json -> filter -> site/
scripts/filter.py         content filter (rules from site.json)
scripts/taxonomy.py       district / topic keywords
templates/, static/       Jinja templates, CSS (inlined into each page), logo, default share image
.github/workflows/update.yml   hourly fetch + build + deploy to GitHub Pages
```

## Landing pages (`pages/`)

`pages/<slug>/page.json` (+ optional `pages/<slug>/assets/`) is rendered by `scripts/generate.py` to `/<slug>/` with `templates/video_page.html`; the assets are copied next to it. Pages are listed in `sitemap.xml`, their videos in `video_sitemap.xml` (also in `robots.txt`), and linked from the homepage and footer. First page: `/jagan-investments/` (Andhra investments by Jagan, 2019–24: two videos, transcript, list of 36 industries, VideoObject / ItemList / FAQPage JSON-LD). The hourly refresh does not touch `pages/`.

## One-time setup

1. **Create the repo** `andhraxpress.github.io` under the `AndhraXpress` GitHub account (public).
   If you use another repo name or a custom domain, edit `base_url` in `site.json` (the only place it is set).
2. **Push this folder** to the `main` branch.
3. **Enable Pages:** repo → *Settings → Pages → Build and deployment → Source: **GitHub Actions***.
4. **Add the secret** `X_BEARER_TOKEN`: repo → *Settings → Secrets and variables → Actions → New repository secret*.
   Value: an app-only Bearer Token from <https://developer.x.com> (project/app with read access to posts).
   Without it the workflow still builds and deploys from the committed `data/posts.json`; it just doesn't pick up new posts.
5. **Run it once:** *Actions → Update news site → Run workflow*. After that it runs hourly.
6. **Google Search Console** (<https://search.google.com/search-console>):
   1. *Add property → URL prefix* → `https://andhraxpress.github.io/`
   2. Verify with the **HTML tag** method: paste the `<meta name="google-site-verification" ...>` into `templates/base.html` inside `<head>`, push, then click Verify.
   3. *Sitemaps* → submit `sitemap.xml` and `news_sitemap.xml`.
   4. Use *URL Inspection → Request indexing* on the homepage and a few articles.
7. Optional: apply to **Google Publisher Center** (<https://publishercenter.google.com>) to be eligible for Google News / Top stories, and add the site to Bing Webmaster Tools.

## Run locally

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python scripts/generate.py            # writes ./site
cd site && python3 -m http.server 8000          # open http://localhost:8000
X_BEARER_TOKEN=... .venv/bin/python scripts/fetch_posts.py   # optional: pull new posts first
```

`--base-url` / the `SITE_BASE_URL` env var override `base_url` for test builds.

## Notes and limits

- X API access: reading a user's posts needs a paid X API tier (or pay-per-use credits). The free tier cannot read posts.
  The fetch asks for original posts only (replies and retweets are excluded) and keeps full text for long posts (`note_tweet`).
- Images are hot-linked from X's CDN (`pbs.twimg.com`); videos show their preview image with a "watch on X" link.
- The first load of `data/posts.json` came from the most recent ~200 posts; the Action adds everything newer.
- X controls how x.com pages rank on Google; this site gives Google indexable pages of the same news that link to your X profile.
- The footer and About page link to the public repo `AndhraXpress/AndhraXpress-Archive` (e-paper archive).

## Search-engine indexing

- `site.json` -> `google_site_verification` / `bing_site_verification`: paste the code from Search Console / Bing Webmaster (the `content` value of the HTML tag); it is rendered as a `<meta>` tag on every page. Empty = no tag.
- `site.json` -> `indexnow_key`: IndexNow key; the file `/<key>.txt` is generated on every build. `scripts/indexnow.py` runs after each deploy (see workflow), diffs the new `sitemap.xml` against the previously live one and pings `api.indexnow.org` with new or changed URLs (Bing, Yandex, Seznam, Naver). Never fails the run. Google ignores IndexNow: submit `sitemap.xml`, `news_sitemap.xml`, `video_sitemap.xml` in Search Console.
- `site.json` -> `same_as`: profiles used as `sameAs` in the Organization/NewsArticle JSON-LD.
- Page titles and meta descriptions are made unique (repeats get the date appended).
