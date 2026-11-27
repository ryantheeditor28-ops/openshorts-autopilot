#!/usr/bin/env python3
"""Write Meta credentials into .env from .meta_setup.json (never printed)."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
setup = json.load(open(ROOT / ".meta_setup.json", encoding="utf-8"))
page = next(p for p in setup["pages"] if p["page_name"] == "PaxiulClips")

env = f"""# Local secrets (gitignored - never commit). For GitHub Actions, add these
# same values as Repository Secrets (see SETUP.md).

# --- Meta Graph API: PaxiulClips -------------------------------------------
# Never-expiring PAGE access token (derived from a 60-day user token).
# Drives both Facebook Page Reels and Instagram Reels.
META_ACCESS_TOKEN={page['page_access_token']}
FB_PAGE_ID={page['page_id']}
IG_USER_ID={page['ig_user_id']}
META_GRAPH_VERSION=v21.0

# 60-day long-lived USER token (fallback only; expires ~2027-01-27)
META_USER_ACCESS_TOKEN_LONG_LIVED={setup['long_lived_user_token']}

# --- Meta app (for future token exchanges) ---------------------------------
FB_APP_ID={setup.get('app_id', '')}
FB_APP_SECRET={setup.get('app_secret', '')}

# --- Still needed -----------------------------------------------------------
# GEMINI_API_KEY=          (https://aistudio.google.com/app/apikey)
# YT_CLIENT_ID=            (scripts/get_youtube_token.py)
# YT_CLIENT_SECRET=
# YT_REFRESH_TOKEN=
# YOUTUBE_COOKIES=         (recommended - see SETUP.md section 5)
"""

(ROOT / ".env").write_text(env, encoding="utf-8")
print(".env written with real PaxiulClips credentials (values not printed)")
