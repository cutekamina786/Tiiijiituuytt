"""
Server side Google OAuth for /login.

Flow:
  1. /login -> bot sends a "Connect YouTube" button (Google consent URL with a signed `state`)
  2. user picks their Google account and approves
  3. Google redirects to  BASE_URL/oauth/callback?code=...&state=...  (this file, Flask)
  4. we exchange the code for tokens, save the refresh token in MongoDB
  5. the bot messages the user "YouTube Account Connected"

The user never copies / pastes a code.
"""

import asyncio
import hashlib
import html
import logging
from urllib.parse import urlencode

import requests
from flask import request, Response
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from .config import Config
from .database import db

log = logging.getLogger(__name__)

AUTH_URI = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URI = "https://oauth2.googleapis.com/token"
REVOKE_URI = "https://oauth2.googleapis.com/revoke"
SCOPE = "https://www.googleapis.com/auth/youtube.upload"

_bot = {"client": None, "loop": None, "username": None}


def set_bot(client, loop, username=None) -> None:
    """Called from UtubeBot.start() so the web thread can reach the bot."""
    _bot.update(client=client, loop=loop, username=username)


def base_url() -> str:
    """BASE_URL cleaned up: https:// added if missing, no trailing slash, no pasted callback path."""
    b = (Config.BASE_URL or "").strip().rstrip("/")
    if b.endswith(Config.OAUTH_CALLBACK_PATH):
        b = b[: -len(Config.OAUTH_CALLBACK_PATH)].rstrip("/")
    if b and "://" not in b:
        b = ("http://" if b.startswith(("localhost", "127.0.0.1")) else "https://") + b
    return b


def redirect_uri() -> str:
    return base_url() + Config.OAUTH_CALLBACK_PATH


def is_configured() -> bool:
    b = base_url()
    return bool(b) and (
        b.startswith("https://")
        or b.startswith("http://localhost")
        or b.startswith("http://127.0.0.1")
    )


def _serializer() -> URLSafeTimedSerializer:
    secret = Config.OAUTH_STATE_SECRET or hashlib.sha256(
        f"{Config.BOT_TOKEN}:{Config.CLIENT_SECRET}".encode()
    ).hexdigest()
    return URLSafeTimedSerializer(secret, salt="yt-oauth-state")


def make_login_url(user_id: int) -> str:
    """Google consent URL for this Telegram user."""
    params = {
        "client_id": Config.CLIENT_ID,
        "redirect_uri": redirect_uri(),
        "response_type": "code",
        "scope": SCOPE,
        "access_type": "offline",   # we need a refresh token
        "prompt": "consent",        # ... and Google must always return it
        "state": _serializer().dumps({"u": int(user_id)}),
    }
    return AUTH_URI + "?" + urlencode(params)


def exchange_code(code: str) -> dict:
    """Authorization code -> tokens (blocking; runs in the web thread)."""
    r = requests.post(
        TOKEN_URI,
        data={
            "code": code,
            "client_id": Config.CLIENT_ID,
            "client_secret": Config.CLIENT_SECRET,
            "redirect_uri": redirect_uri(),
            "grant_type": "authorization_code",
        },
        timeout=30,
    )
    try:
        data = r.json()
    except Exception:
        data = {}
    if r.status_code != 200:
        raise ValueError(data.get("error_description") or data.get("error") or f"HTTP {r.status_code}")
    return data


def revoke_token(token: str) -> None:
    """Best effort: tell Google the token is no longer needed (blocking)."""
    try:
        requests.post(REVOKE_URI, params={"token": token}, timeout=15)
    except Exception as e:
        log.info("Token revoke failed: %s", e)


# ── result page shown in the user's browser ─────────────────────────────────
def _page(ok: bool, title: str, text: str, status: int = 200) -> Response:
    username = _bot.get("username")
    back = (
        f'<a class="btn" href="https://t.me/{html.escape(username)}">Back to Telegram</a>'
        if username
        else ""
    )
    color = "#188038" if ok else "#c5221f"
    icon = "✅" if ok else "⚠️"
    body = f"""<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="referrer" content="no-referrer"><title>{html.escape(title)}</title>
<style>body{{font-family:system-ui,sans-serif;background:#f6f7f9;margin:0;display:flex;
min-height:100vh;align-items:center;justify-content:center}}
.card{{background:#fff;border-radius:16px;padding:32px 28px;max-width:380px;margin:16px;
text-align:center;box-shadow:0 2px 16px rgba(0,0,0,.08)}}
h1{{font-size:22px;color:{color};margin:8px 0}}p{{color:#444;line-height:1.5}}
.btn{{display:inline-block;margin-top:12px;padding:12px 22px;border-radius:10px;
background:#229ed9;color:#fff;text-decoration:none;font-weight:600}}</style></head>
<body><div class="card"><div style="font-size:48px">{icon}</div><h1>{html.escape(title)}</h1>
<p>{html.escape(text)}</p>{back}</div></body></html>"""
    resp = Response(body, status=status, mimetype="text/html")
    resp.headers["Cache-Control"] = "no-store"
    resp.headers["Referrer-Policy"] = "no-referrer"
    return resp


def _run_on_bot(coro, timeout: int = 40):
    loop = _bot.get("loop")
    if loop is None or _bot.get("client") is None:
        coro.close()
        raise RuntimeError("bot is not ready yet")
    return asyncio.run_coroutine_threadsafe(coro, loop).result(timeout=timeout)


async def _dm(user_id: int, text: str) -> None:
    try:
        await _bot["client"].send_message(user_id, text)
    except Exception as e:
        log.info("Could not DM %s: %s", user_id, e)


async def _save_and_notify(user_id: int, refresh_token: str) -> None:
    from .translations import Messages as tr

    await db.set_youtube(user_id, refresh_token)
    await _dm(user_id, tr.AUTH_SUCCESS_MSG)


def oauth_callback():
    state = request.args.get("state", "")
    try:
        user_id = int(_serializer().loads(state, max_age=Config.OAUTH_STATE_TTL)["u"])
    except SignatureExpired:
        return _page(False, "Link expired", "This login link has expired. Go back to Telegram and send /login again.", 400)
    except Exception:
        return _page(False, "Invalid request", "This login link is not valid. Go back to Telegram and send /login.", 400)

    from .translations import Messages as tr

    if request.args.get("error"):
        try:
            _run_on_bot(_dm(user_id, tr.AUTH_CANCELLED_MSG))
        except Exception:
            pass
        return _page(False, "Cancelled", "Google authorization was cancelled. You can try again with /login in Telegram.")

    code = request.args.get("code")
    if not code:
        return _page(False, "Invalid request", "No authorization code received. Send /login again.", 400)

    try:
        tokens = exchange_code(code)
        if "youtube.upload" not in tokens.get("scope", ""):
            raise ValueError("The YouTube upload permission was not granted.")
        refresh = tokens.get("refresh_token")
        if not refresh:
            raise ValueError(
                "Google did not return a refresh token. Remove this app from "
                "https://myaccount.google.com/permissions and try /login again."
            )
    except Exception as e:
        log.warning("OAuth exchange failed for %s: %s", user_id, e)
        try:
            _run_on_bot(_dm(user_id, tr.AUTH_FAILED_MSG.format(e)))
        except Exception:
            pass
        return _page(False, "Login failed", str(e), 400)

    try:
        _run_on_bot(_save_and_notify(user_id, refresh))
    except Exception as e:
        log.error("Saving YouTube login for %s failed: %s", user_id, e, exc_info=True)
        return _page(False, "Could not save", "Something went wrong while saving your login. Please send /login again.", 500)

    log.info("YouTube account connected for user %s", user_id)
    return _page(True, "YouTube Account Connected!", "You can now upload videos directly. Return to Telegram.")


def register_routes(flask_app) -> None:
    flask_app.add_url_rule(Config.OAUTH_CALLBACK_PATH, "oauth_callback", oauth_callback)
    if is_configured():
        # must be added EXACTLY like this in Google Cloud Console -> Authorized redirect URIs
        log.info("[OAuth] redirect URI = %s", redirect_uri())
    else:
        log.warning("[OAuth] BASE_URL is not set - /login will not work")
