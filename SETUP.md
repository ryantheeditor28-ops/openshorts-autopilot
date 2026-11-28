# SETUP.md — from zero to a self-running clip pipeline

This guide gets **openshorts-autopilot** running fully in GitHub Actions:
every 3 hours it picks a trending/source video, cuts a vertical clip with
[OpenShorts](https://github.com/mutonby/openshorts), and posts it to
**YouTube Shorts**, **Instagram Reels** and **Facebook Page Reels** — no PC
needs to stay on.

---

## 0. How it works (30-second tour)

```
GitHub Actions (every 3 h)
  └─ cli.py --limit 1
       ├─ src/fetcher.py      picks next unseen video (config/sources.yaml + data/state.json)
       ├─ src/clipper.py      runs vendored OpenShorts (CPU whisper + x264) → 9:16 clips
       ├─ src/clipper.py      ffprobe + ffmpeg normalize → 1080×1920, H.264/AAC, faststart, 15–59 s
       ├─ src/captions.py     titles/captions/hashtags per platform (AI-written by OpenShorts)
       ├─ src/publishers/     youtube.py + instagram.py + facebook.py (isolated failures)
       ├─ src/state.py        records everything in data/state.json (committed back, [skip ci])
       └─ deletes all raw + rendered files before the job exits
```

You need **one AI key** (Gemini) for moment detection, plus posting
credentials for the platforms you want. Everything runs on free GitHub
`ubuntu-latest` runners.

> ⚠️ **Copyright reality check.** Re-posting other people's videos can earn
> strikes/takedowns on all three platforms. The default sources use trending
> podcast/interview search results — still not *your* content. Safest options:
> point `config/sources.yaml` at channels/playlists you own or CC-licensed
> content. You are responsible for what the pipeline posts.

---

## 1. Put this code in YOUR GitHub repo

1. Create a new **public or private** repository on GitHub (e.g.
   `openshorts-autopilot`). Do **not** initialize with a README.
2. From this project folder:

   ```bash
   git add .
   git commit -m "openshorts-autopilot: initial pipeline"
   git remote add origin https://github.com/YOUR_USERNAME/openshorts-autopilot.git
   git push -u origin main
   ```

> The workflow runs on `schedule` only from the **default branch** (`main`).
> GitHub may also ask you to enable Actions on the repo (Actions tab → enable).

---

## 2. Gemini API key (required, free)

OpenShorts' AI (moment picking, titles, hooks) calls Gemini.

1. Open <https://aistudio.google.com/app/apikey> and sign in.
2. **Create API key** → copy it.
3. GitHub repo → **Settings → Secrets and variables → Actions → New repository secret**
   - Name: `GEMINI_API_KEY`
   - Secret: the key you copied.

*Alternative:* if you prefer Groq/OpenRouter/Ollama, add `LLM_BASE_URL`,
`LLM_MODEL` and (if needed) `LLM_API_KEY` secrets instead — the moment picker
accepts any OpenAI-compatible endpoint. (Silent/music-only videos still need a
real Gemini key for the vision fallback.)

---

## 3. YouTube (Shorts) — OAuth2 with a non-expiring refresh token

### 3.1 Google Cloud project (one-time, ~10 min)

1. Go to <https://console.cloud.google.com/> → create a project (e.g. `my-autoshorts`).
2. **APIs & Services → Library** → search **YouTube Data API v3** → **Enable**.
3. **APIs & Services → OAuth consent screen**:
   - User type **External** → Create.
   - App name anything, your email as support email → **Save**.
   - **Audience → Add users**: add your own Google account as a *test user*.
     (While in "Testing", refresh tokens don't expire. Publishing the app
     also works and avoids the 100-user test cap — either is fine.)
4. **APIs & Services → Credentials → Create credentials → OAuth client ID**:
   - Application type: **Desktop app** → Create.
   - Copy the **Client ID** and **Client secret**.

### 3.2 Mint the refresh token (once)

On any machine with Python + a browser:

```bash
pip install requests
python scripts/get_youtube_token.py --client-id "YOUR_CLIENT_ID.apps.googleusercontent.com" --client-secret "YOUR_CLIENT_SECRET"
```

Your browser opens Google's consent screen → approve → the script prints:

```
YT_CLIENT_ID=...
YT_CLIENT_SECRET=...
YT_REFRESH_TOKEN=...
```

Add **three secrets** with exactly those names (Settings → Secrets → Actions):
`YT_CLIENT_ID`, `YT_CLIENT_SECRET`, `YT_REFRESH_TOKEN`.

> The refresh token is long-lived; it can be revoked from
> <https://myaccount.google.com/permissions> at any time. Default uploads are
> **public** — change `youtube_privacy` in `config/sources.yaml` (e.g. to
> `unlisted`) while testing.

---

## 4. Instagram Reels + Facebook Page Reels (Meta Graph API)

One Meta app + one long-lived Page token covers both. You need:

- A **Facebook Page** you manage (Reels post to it).
- An **Instagram professional account** (Business or Creator) **linked to
  that Page** (Instagram app → Settings → Business tools → connect a Page).

### 4.1 Create the Meta app

1. <https://developers.facebook.com/apps> → **Create app**.
2. Use case: pick **"Other"** → app type **Business** → name it → Create.
3. In the app dashboard, add the product **Facebook Login for Business**
   (needed for token generation). Note the **App ID** and **App secret**
   (Settings → Basic; you'll paste the secret into the token tool).

### 4.2 Get a long-lived (never-expiring) Page access token

Follow these steps in order — each one builds on the last:

1. **Short-lived user token:** open the
   [Graph API Explorer](https://developers.facebook.com/tools/explorer/),
   select your new app, and under *Permissions* tick:
   - `pages_show_list`
   - `pages_manage_posts`
   - `pages_read_engagement`
   - `instagram_basic`
   - `instagram_content_publish`

   Click **Generate Access Token**, log in, approve, and copy the token.

2. **Exchange for a 60-day long-lived user token** (paste in a terminal or
   browser, replacing `APP_ID`, `APP_SECRET`, `SHORT_TOKEN`):

   ```
   https://graph.facebook.com/v21.0/oauth/access_token?grant_type=fb_exchange_token&client_id=APP_ID&client_secret=APP_SECRET&fb_exchange_token=SHORT_TOKEN
   ```

   Copy the `access_token` from the JSON response.

3. **Get your Page's token + IDs.** Open
   [Graph API Explorer](https://developers.facebook.com/tools/explorer/) again,
   paste the **60-day token** into the *Access Token* box, and request:
   - `GET /me/accounts?fields=name,access_token,instagram_business_account`
     (paste that path into the API box, or the browser URL bar with `?access_token=...`).

   The response lists your pages. For the Page you want:
   - `access_token` → this is the **never-expiring Page token** (page tokens
     don't expire as long as the app/user keeps the grant).
   - `instagram_business_account.id` → this is your **IG user id**.
   - The page's `id` → this is your **FB Page ID**.

4. Add **three secrets**:

   | Secret | Value |
   |---|---|
   | `META_ACCESS_TOKEN` | the Page access token from step 3 |
   | `IG_USER_ID` | the `instagram_business_account.id` |
   | `FB_PAGE_ID` | the Page `id` |

   (Optional: if you want separate tokens per platform, `FB_PAGE_ACCESS_TOKEN`
   overrides `META_ACCESS_TOKEN` for Facebook only, and `META_GRAPH_VERSION`
   pins the Graph version, default `v21.0`.)

**Verify in 30 seconds** — in Graph API Explorer with the Page token:
`GET /{IG_USER_ID}?fields=username` should return your IG handle, and
`GET /{FB_PAGE_ID}?fields=name` your Page name. If either errors, re-check
step 1 permissions.

---

## 5. (Strongly recommended) YouTube cookies for the downloader

GitHub runners use datacenter IPs; YouTube frequently answers them with
"Sign in to confirm you're not a bot". OpenShorts supports session cookies to
bypass that:

1. In your browser (logged into YouTube), install a cookie exporter extension,
   e.g. **"Get cookies.txt LOCALLY"** (Chrome/Firefox).
2. Visit <https://www.youtube.com> and export cookies in **Netscape format**
   → you get a `cookies.txt` file.
3. Open the file in a text editor, copy **the entire content**, and create a
   GitHub secret:
   - Name: `YOUTUBE_COOKIES`
   - Secret: the full file content.

> Cookies expire when you log out or change your Google password — if runs
> start failing with bot-check errors, re-export. Optionally, `PROXY_URL`
> secret is also passed through for OpenShorts' proxy routing.

---

## 6. Choose your sources (`config/sources.yaml`)

```yaml
sources:
  - name: trending-podcasts
    type: trending          # most-viewed this week matching `query`
    query: "podcast interview"
    period: week            # week | month
    enabled: true

  - name: my-show           # e.g. your own uploads (recommended!)
    type: channel
    url: https://www.youtube.com/@YourChannel/videos
    enabled: true

  - name: one-video         # single specific video
    type: video
    url: https://www.youtube.com/watch?v=VIDEO_ID
    enabled: true
```

- `trending`: YouTube's Trending page was retired in 2025 — `type: trending`
  approximates it by searching your `query` and sorting recent uploads by
  view count (verified to work via yt-dlp). Change `query` to ride any niche.
- Sources are checked **in order**; the first video not yet in
  `data/state.json` wins. One video per 3-hour run.
- Useful knobs at the top of the file: `max_source_minutes` (long videos are
  cut to this before processing — keeps CPU runners fast), `min/max_video_duration`,
  `exclude_keywords` (filters "official music video" etc.), `hashtags`,
  `credit_source`, `youtube_privacy`.

Commit + push the change — the next scheduled run uses it.

---

## 7. First test run

### Dry run (no posting)

1. Repo → **Actions** tab → **Auto clip & post** → **Run workflow**.
2. Set **dry_run** = `true` → **Run workflow**.
3. Watch the log: it picks a video, downloads, transcribes (CPU, a few
   minutes), asks Gemini for the best moments, renders a 9:16 clip,
   normalizes it, and prints what it *would* post. Nothing goes online.

### Real run

Run the workflow again with **dry_run** = `false`. Check each platform:

- YouTube: your channel → **Shorts** section.
- Instagram: the professional account → Reels tab.
- Facebook: the Page → Reels.

`data/state.json` is committed back automatically (`[skip ci]`) with the
per-platform result + URL of every post. It also keeps the repo active so
GitHub never auto-disables the cron workflow.

### Retry / re-post a video

Everything is keyed by video id. To reprocess one, delete its entry from
`data/state.json` (or the whole file to start over) and commit.

---

## 8. Local runs (optional)

You don't need a PC for this pipeline, but you can rehearse locally:

```bash
# Python 3.11+, git, and ffmpeg must be on PATH
pip install -r requirements.txt
python scripts/bootstrap_openshorts.py     # fetches vendored OpenShorts (~3 MB)
copy .env.example .env                     # fill in your keys (never commit)

# the heavy ML stack (only needed to actually clip locally):
pip install --index-url https://download.pytorch.org/whl/cpu torch==2.11.0 torchvision==0.26.0
pip install --no-deps -r vendor/openshorts/requirements-cpu.lock
# pin the audio decoder the vendor's transcription expects (a newer av on
# PyPI breaks its `metadata_errors` call; CI gets this from the lock):
pip install av==18.1.0

python cli.py --dry-run --limit 1          # full rehearsal, no posting
python cli.py --limit 1                    # real run
pytest tests/ -v                           # 56 unit tests, no network
```

Notes for local runs:
- On Windows the bootstrap drops a tiny `fcntl` shim into `vendor/openshorts/`
  automatically (the vendored code uses a Unix-only module for advisory
  locks); CI on Linux always uses the real stdlib.
- Local clipping needs `ffmpeg`/`ffprobe` on PATH
  (`winget install ffmpeg` or https://www.gyan.dev/ffmpeg/builds/).

On Windows, a config-error run stops safely before consuming a video
(preflight), and state corruption is auto-recovered to `state.corrupt.json`.

---

## 9. All GitHub secrets (reference)

| Secret | Required for | Notes |
|---|---|---|
| `GEMINI_API_KEY` | clipping (AI moments/titles/hooks) | free at aistudio.google.com |
| `REDDIT_CLIENT_ID` + `REDDIT_CLIENT_SECRET` | Reddit source listing | free "script" app at reddit.com/prefs/apps |
| `YT_CLIENT_ID` | YouTube Shorts | from OAuth Desktop client |
| `YT_CLIENT_SECRET` | YouTube Shorts | from OAuth Desktop client |
| `YT_REFRESH_TOKEN` | YouTube Shorts | via `scripts/get_youtube_token.py` |
| `META_ACCESS_TOKEN` | Instagram + Facebook | long-lived **Page** token |
| `IG_USER_ID` | Instagram Reels | `instagram_business_account.id` |
| `FB_PAGE_ID` | Facebook Page Reels | numeric Page id |
| `FB_PAGE_ACCESS_TOKEN` | (optional) Facebook only | else `META_ACCESS_TOKEN` is used |
| `META_GRAPH_VERSION` | (optional) | default `v21.0` |
| `YOUTUBE_COOKIES` | (recommended) yt-dlp bot-check bypass | Netscape cookies.txt **content** |
| `PROXY_URL` | (optional) OpenShorts proxy routing | paid proxy services |
| `LLM_BASE_URL` / `LLM_MODEL` / `LLM_API_KEY` | (optional) instead of Gemini | any OpenAI-compatible endpoint |

Missing platform secrets don't crash runs: that platform is logged as
`skipped`, others still post, and the state records it.

---

## 10. Troubleshooting

| Symptom | Fix |
|---|---|
| Run log: *"Sign in to confirm you're not a bot"* | Add/refresh the `YOUTUBE_COOKIES` secret (section 5). |
| *"No AI provider configured"* | Set `GEMINI_API_KEY` (or `LLM_BASE_URL`+`LLM_MODEL`). Preflight stops before consuming a video. |
| A video fails repeatedly | Its entry sits in `data/state.json` with the error; the pipeline moves on. Delete the entry to retry. |
| YouTube upload error `quotaExceeded` | Default project quota is 6 uploads/day for new apps — our 8 posts/day fits; request more quota if you raise `--limit`. |
| Instagram: `media_publish` errors / container stuck | Usually token permissions or account not *professional*. Re-verify section 4; tokens must be Page tokens. |
| Facebook Reels: `PAGE_ACCESS_TOKEN` errors | The token must belong to the Page (section 4.2 step 3), not a user token. |
| Workflow stops running after a while | GitHub disables cron on repos with no activity for 60 days — our state commit step keeps it alive. Also check the **Actions** tab isn't paused. |
| Schedule drifts / runs delayed | Normal: GitHub schedules are best-effort under load. The `17 */3 * * *` offset reduces queue congestion. |
| Clip too long/short for Reels | Adjust `clip_min_seconds` / `clip_max_seconds` in `config/sources.yaml`. |

**Costs:** GitHub Actions public-repo minutes are free (private repos: ~30
run-minutes ≈ well inside the free tier at 8 runs/day). Gemini Flash-Lite is
fractions of a cent per video (free tier available). YouTube Data API and
Meta Graph API are free.
