"""
Premium + broadcast user store, backed by MongoDB Atlas (see database.py).

  - Premium users are saved in MongoDB, so they survive restarts / redeploys.
  - Every user who ever talked to the bot is saved in MongoDB (used by /broadcast).
  - Config.AUTH_USERS (env / hardcoded list) are always premium (permanent), as before.

Pyrogram filters are synchronous, so the premium list is cached in memory. The cache is
loaded from MongoDB at startup (init) and updated together with every database write.
"""

import asyncio
import logging
from datetime import datetime, timedelta, timezone

from pyrogram import filters as Filters

from .config import Config
from .database import db, utcnow

log = logging.getLogger(__name__)

_STATIC = set(Config.AUTH_USERS)      # permanent premium from config / env
_premium: dict = {}                   # {user_id: {"start": dt, "expiry": dt | None}}
_broadcast: set = set()
_seen: set = set()                    # registered during this run (saves DB writes)
_modes: dict = {}                     # {user_id: "unlisted" | "public" | "private"}

UPLOAD_MODES = ("unlisted", "public", "private")


def _aware(dt):
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


async def init(retries: int = 5, delay: int = 5) -> None:
    """Connect to MongoDB and load premium + broadcast users. Called once at bot start."""
    for attempt in range(1, retries + 1):
        try:
            await db.init()
            rows = await db.load_premium()
            ids = await db.broadcast_ids()
            modes = await db.load_upload_modes()
            break
        except Exception as e:
            log.error("MongoDB startup attempt %s/%s failed: %s", attempt, retries, e)
            if attempt == retries:
                raise
            await asyncio.sleep(delay)

    _premium.clear()
    for d in rows:
        _premium[int(d["id"])] = {
            "start": _aware(d.get("premium_start")),
            "expiry": _aware(d.get("premium_expiry")),
        }
    _broadcast.clear()
    _broadcast.update(int(i) for i in ids)
    _seen.update(_broadcast)
    _modes.clear()
    _modes.update({u: m for u, m in modes.items() if m in UPLOAD_MODES})
    log.info("Loaded %s premium user(s) and %s broadcast user(s) from MongoDB", len(_premium), len(_broadcast))


# ── premium ──────────────────────────────────────────────────────────────
def is_auth(user_id: int) -> bool:
    """True = premium (config list, or an active premium saved in MongoDB)."""
    if user_id in _STATIC:
        return True
    meta = _premium.get(user_id)
    if not meta:
        return False
    expiry = meta.get("expiry")
    return expiry is None or datetime.now(timezone.utc) < expiry


async def add_auth(user_id: int, days: int = 0) -> None:
    """days > 0 = premium for that many days, days == 0 = permanent."""
    now = utcnow()
    expiry = now + timedelta(days=days) if days and days > 0 else None
    await db.set_premium(user_id, now, expiry)        # database first, then the cache
    _premium[user_id] = {"start": now, "expiry": expiry}


async def remove_auth(user_id: int) -> None:
    await db.clear_premium(user_id)
    _premium.pop(user_id, None)


def get_auth_info(user_id: int):
    """(start, expiry) as aware UTC datetimes; either can be None."""
    meta = _premium.get(user_id) or {}
    return meta.get("start"), meta.get("expiry")


def get_auth_users() -> set:
    return {u for u in set(_premium) | _STATIC if is_auth(u)}


# ── upload mode (saved in MongoDB per user, cached globally in memory) ────
def default_upload_mode() -> str:
    m = (Config.UPLOAD_MODE or "").lower()
    return m if m in UPLOAD_MODES else "unlisted"


def get_upload_mode(user_id) -> str:
    """The user's saved mode, or the default (unlisted)."""
    return _modes.get(user_id) or default_upload_mode()


async def set_upload_mode(user_id: int, mode: str) -> None:
    if mode not in UPLOAD_MODES:
        raise ValueError(f"invalid upload mode: {mode}")
    await db.set_upload_mode(user_id, mode)           # database first, then the cache
    _modes[user_id] = mode


# ── broadcast / user store ───────────────────────────────────────────────
async def register_user(user) -> None:
    """Save the user (first contact) so /broadcast can reach them after restarts."""
    if user is None or user.id in _seen:
        return
    name = getattr(user, "first_name", None) or ""
    username = getattr(user, "username", None)
    await db.register_user(user.id, name, username)
    _seen.add(user.id)
    _broadcast.add(user.id)


def get_broadcast_users() -> set:
    return _broadcast


# Dynamic replacement for `Filters.user(Config.AUTH_USERS)`: checks the live premium
# list on every message, so /add_premium and /remove_premium work instantly.
auth_filter = Filters.create(lambda _, __, m: is_auth(m.from_user.id) if m.from_user else False)

# Same idea, but for the Free plan users.
non_auth_filter = Filters.create(lambda _, __, m: not is_auth(m.from_user.id) if m.from_user else False)
