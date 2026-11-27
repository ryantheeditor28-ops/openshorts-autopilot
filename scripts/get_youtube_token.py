#!/usr/bin/env python3
"""One-time helper: mint a YouTube OAuth2 REFRESH_TOKEN for API uploads.

Run ONCE on any machine with a browser:
    python scripts/get_youtube_token.py --client-id XXX --client-secret YYY

Steps it automates:
  1. Prints + opens Google's consent screen (scope: youtube.upload).
  2. Catches the redirect on http://localhost:8765 and extracts the code.
  3. Exchanges the code for tokens and prints your three secret values:
     YT_CLIENT_ID, YT_CLIENT_SECRET, YT_REFRESH_TOKEN.

Prerequisite: an OAuth "Desktop app" client in Google Cloud Console
(see SETUP.md for the full walkthrough).
"""
from __future__ import annotations

import argparse
import http.server
import urllib.parse
import webbrowser

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
SCOPE = "https://www.googleapis.com/auth/youtube.upload"
REDIRECT_PORT = 8765
REDIRECT_URI = f"http://localhost:{REDIRECT_PORT}"

captured: dict = {}


class _Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802 - stdlib naming
        query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        captured.update({k: v[0] for k, v in query.items()})
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        ok = "code" in captured
        self.wfile.write(
            b"<h2>Token helper</h2><p>"
            + (b"Authorization code captured - you can close this tab."
               if ok else b"No code found - check the console.")
            + b"</p>"
        )

    def log_message(self, *args):  # silence request logging
        pass


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--client-id", required=True)
    parser.add_argument("--client-secret", required=True)
    args = parser.parse_args()

    params = urllib.parse.urlencode({
        "client_id": args.client_id,
        "redirect_uri": REDIRECT_URI,
        "response_type": "code",
        "scope": SCOPE,
        "access_type": "offline",   # required to get a refresh token
        "prompt": "consent",        # force refresh token even on repeat runs
    })
    url = f"{AUTH_URL}?{params}"
    server = http.server.HTTPServer(("localhost", REDIRECT_PORT), _Handler)
    print(f"Opening browser for Google consent:\n{url}\n")
    print(f"Listening on {REDIRECT_URI} for the redirect...")
    webbrowser.open(url)
    server.handle_request()  # one request is all we need

    if "error" in captured:
        print(f"\nERROR from Google: {captured['error']}")
        return 1
    code = captured.get("code")
    if not code:
        print("\nNo authorization code captured. Try again.")
        return 1

    import requests

    response = requests.post(
        TOKEN_URL,
        data={
            "code": code,
            "client_id": args.client_id,
            "client_secret": args.client_secret,
            "redirect_uri": REDIRECT_URI,
            "grant_type": "authorization_code",
        },
        timeout=60,
    )
    payload = response.json()
    refresh_token = payload.get("refresh_token")
    if not refresh_token:
        print(f"\nNo refresh token in response: {payload}")
        print("Re-run with prompt=consent (already set) and make sure the app")
        print("is type 'Desktop app'.")
        return 1

    print("\n=== Add these three GitHub Repository Secrets ===")
    print(f"YT_CLIENT_ID={args.client_id}")
    print(f"YT_CLIENT_SECRET={args.client_secret}")
    print(f"YT_REFRESH_TOKEN={refresh_token}")
    print("\nDone. The refresh token does not expire as long as the OAuth")
    print("client stays in 'Testing' mode with this user as a test user, or")
    print("the app is published.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
