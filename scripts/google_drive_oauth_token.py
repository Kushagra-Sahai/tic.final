from __future__ import annotations

import json
import os
import secrets
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse

import requests


ROOT_DIR = Path(__file__).resolve().parents[1]
ENV_FILE = ROOT_DIR / "backend" / ".env"
REDIRECT_URI = "http://127.0.0.1:8080/oauth2callback"
DRIVE_SCOPE = "https://www.googleapis.com/auth/drive.file"


def load_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.exists():
        return values

    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip()
    return values


def upsert_env_value(path: Path, key: str, value: str) -> None:
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    next_lines: list[str] = []
    replaced = False

    for line in lines:
        if line.strip().startswith(f"{key}="):
            next_lines.append(f"{key}={value}")
            replaced = True
        else:
            next_lines.append(line)

    if not replaced:
        next_lines.append(f"{key}={value}")

    path.write_text("\n".join(next_lines).rstrip() + "\n", encoding="utf-8")


class OAuthCallbackHandler(BaseHTTPRequestHandler):
    server: "OAuthCallbackServer"

    def log_message(self, _format: str, *_args) -> None:
        return

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        params = parse_qs(parsed.query)

        if parsed.path != "/oauth2callback":
            self.send_response(404)
            self.end_headers()
            return

        code = params.get("code", [""])[0]
        state = params.get("state", [""])[0]
        error = params.get("error", [""])[0]

        if error:
            self.server.error = error
        elif state != self.server.expected_state:
            self.server.error = "OAuth state did not match. Try again."
        elif not code:
            self.server.error = "Google did not return an authorization code."
        else:
            self.server.authorization_code = code

        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(
            b"<html><body><h1>Google Drive connected.</h1>"
            b"<p>You can close this tab and return to the terminal.</p></body></html>"
        )
        threading.Thread(target=self.server.shutdown, daemon=True).start()


class OAuthCallbackServer(HTTPServer):
    expected_state: str
    authorization_code: str = ""
    error: str = ""


def main() -> None:
    env = load_env_file(ENV_FILE)
    client_id = env.get("GOOGLE_DRIVE_CLIENT_ID") or os.environ.get("GOOGLE_DRIVE_CLIENT_ID", "")
    client_secret = env.get("GOOGLE_DRIVE_CLIENT_SECRET") or os.environ.get("GOOGLE_DRIVE_CLIENT_SECRET", "")

    if not client_id:
        raise SystemExit("GOOGLE_DRIVE_CLIENT_ID is missing in backend/.env.")
    if not client_secret:
        raise SystemExit("GOOGLE_DRIVE_CLIENT_SECRET is missing in backend/.env.")

    state = secrets.token_urlsafe(24)
    auth_url = "https://accounts.google.com/o/oauth2/v2/auth?" + urlencode(
        {
            "client_id": client_id,
            "redirect_uri": REDIRECT_URI,
            "response_type": "code",
            "scope": DRIVE_SCOPE,
            "access_type": "offline",
            "prompt": "consent",
            "state": state,
        }
    )

    server = OAuthCallbackServer(("127.0.0.1", 8080), OAuthCallbackHandler)
    server.expected_state = state

    print("Before continuing, add this Authorized redirect URI in Google Cloud:")
    print(f"  {REDIRECT_URI}")
    print()
    print("Opening Google authorization URL:")
    print(auth_url)
    print()

    try:
        webbrowser.open(auth_url)
    except Exception:
        pass

    server.serve_forever()

    if server.error:
        raise SystemExit(server.error)
    if not server.authorization_code:
        raise SystemExit("No authorization code received.")

    response = requests.post(
        "https://oauth2.googleapis.com/token",
        data={
            "client_id": client_id,
            "client_secret": client_secret,
            "code": server.authorization_code,
            "grant_type": "authorization_code",
            "redirect_uri": REDIRECT_URI,
        },
        timeout=30,
    )
    payload = response.json()
    if response.status_code >= 400:
        raise SystemExit(json.dumps(payload, indent=2))

    refresh_token = payload.get("refresh_token")
    if not refresh_token:
        raise SystemExit(
            "Google did not return a refresh token. Re-run the script and make sure you approve the consent screen."
        )

    upsert_env_value(ENV_FILE, "GOOGLE_DRIVE_REFRESH_TOKEN", refresh_token)
    upsert_env_value(ENV_FILE, "GOOGLE_DRIVE_BACKUP_ENABLED", "true")
    print("Saved GOOGLE_DRIVE_REFRESH_TOKEN to backend/.env")


if __name__ == "__main__":
    main()
