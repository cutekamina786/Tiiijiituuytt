"""
MongoDB (Atlas) layer - one collection: `users`.

One document per Telegram user:
  id, name, username, joined_at, last_seen        -> broadcast / user store
  is_premium, premium_start, premium_expiry       -> premium (None expiry = permanent)
  free_next_at                                    -> free plan: next upload allowed after this time
  yt_refresh_token, yt_linked_at                  -> the user's own YouTube login (server side OAuth)
  total_uploads

Everything here is async (motor). The client is created lazily inside the running
event loop, so it always belongs to the same loop as the bot.
"""

import base64
import hashlib
import logging
from datetime import datetime, timedelta, timezone

from .config import Config

log = logging.getLogger(__name__)

try:  # optional: encrypt the stored YouTube refresh tokens
    from cryptography.fernet import Fernet, InvalidToken
except Exception:  # pragma: no cover
    Fernet = None
    InvalidToken = Exception

_ENC_PREFIX = "enc1:"


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _fernet():
    if not Config.TOKEN_ENCRYPTION_KEY:
        return None
    if Fernet is None:
        log.warning("TOKEN_ENCRYPTION_KEY is set but `cryptography` is not installed - tokens stored in plain text")
        return None
    key = base64.urlsafe_b64encode(hashlib.sha256(Config.TOKEN_ENCRYPTION_KEY.encode()).digest())
    return Fernet(key)


def encrypt_token(token: str) -> str:
    f = _fernet()
    return _ENC_PREFIX + f.encrypt(token.encode()).decode() if f else token


def decrypt_token(stored):
    if not stored:
        return None
    if stored.startswith(_ENC_PREFIX):
        f = _fernet()
        if f is None:
            log.error("A stored token is encrypted but TOKEN_ENCRYPTION_KEY is missing")
            return None
        try:
            return f.decrypt(stored[len(_ENC_PREFIX):].encode()).decode()
        except InvalidToken:
            log.error("Could not decrypt a stored token (TOKEN_ENCRYPTION_KEY changed?)")
            return None
    return stored


class Database:
    def __init__(self):
        self._client = None
        self._col = None

    @property
    def col(self):
        if self._col is None:
            if not Config.DB_URI:
                raise RuntimeError("DB_URI is not set. Add your MongoDB Atlas connection string as the DB_URI env variable.")
            import motor.motor_asyncio as motor

            kwargs = {"tz_aware": True, "serverSelectionTimeoutMS": 20000}
            if Config.DB_URI.startswith("mongodb+srv://"):
                import certifi

                kwargs["tlsCAFile"] = certifi.where()
            self._client = motor.AsyncIOMotorClient(Config.DB_URI, **kwargs)
            self._col = self._client[Config.DB_NAME]["users"]
        return self._col

    async def init(self) -> None:
        await self.col.create_index("id", unique=True)
        await self._client.admin.command("ping")
        log.info("MongoDB connected (db=%s)", Config.DB_NAME)

    # ── users / broadcast ────────────────────────────────────────────────
    async def register_user(self, user_id: int, name: str, username) -> bool:
        """Create / refresh the user's record. True = brand new user."""
        now = utcnow()
        res = await self.col.update_one(
            {"id": user_id},
            {
                "$set": {"name": name, "username": username, "last_seen": now},
                "$setOnInsert": {"joined_at": now},
            },
            upsert=True,
        )
        return res.upserted_id is not None

    async def broadcast_ids(self) -> list:
        """Everyone who has ever talked to the bot."""
        return [d["id"] async for d in self.col.find({"last_seen": {"$exists": True}}, {"id": 1})]

    async def get_user(self, user_id: int) -> dict:
        return await self.col.find_one({"id": user_id}) or {}

    async def total_users(self) -> int:
        return await self.col.count_documents({"last_seen": {"$exists": True}})

    # ── premium ──────────────────────────────────────────────────────────
    async def set_premium(self, user_id: int, start: datetime, expiry) -> None:
        await self.col.update_one(
            {"id": user_id},
            {
                "$set": {"is_premium": True, "premium_start": start, "premium_expiry": expiry},
                "$setOnInsert": {"joined_at": start},
            },
            upsert=True,
        )

    async def clear_premium(self, user_id: int) -> None:
        await self.col.update_one(
            {"id": user_id}, {"$set": {"is_premium": False, "premium_expiry": None}}
        )

    async def load_premium(self) -> list:
        cur = self.col.find(
            {"is_premium": True}, {"id": 1, "premium_start": 1, "premium_expiry": 1}
        )
        return [d async for d in cur]

    # ── free plan: 1 upload / 24 hours ───────────────────────────────────
    async def claim_free_slot(self, user_id: int, window_hours: int):
        """
        Atomically reserve the free upload.
        Returns (True, None) when the user may upload now, or (False, next_allowed_datetime).
        Two uploads started at the same moment can never both pass.
        """
        from pymongo.errors import DuplicateKeyError

        now = utcnow()
        try:
            await self.col.update_one(
                {
                    "id": user_id,
                    "$or": [{"free_next_at": None}, {"free_next_at": {"$lte": now}}],
                },
                {
                    "$set": {"free_next_at": now + timedelta(hours=window_hours)},
                    "$setOnInsert": {"joined_at": now},
                },
                upsert=True,
            )
            return True, None
        except DuplicateKeyError:
            # the record exists but the filter did not match -> still inside the 24h window
            doc = await self.col.find_one({"id": user_id}, {"free_next_at": 1}) or {}
            nxt = doc.get("free_next_at")
            if nxt is not None and nxt.tzinfo is None:
                nxt = nxt.replace(tzinfo=timezone.utc)
            return False, nxt

    async def release_free_slot(self, user_id: int) -> None:
        """Upload failed / was cancelled -> give the free upload back."""
        await self.col.update_one({"id": user_id}, {"$set": {"free_next_at": None}})

    # ── YouTube login (per user) ─────────────────────────────────────────
    async def set_youtube(self, user_id: int, refresh_token: str) -> None:
        now = utcnow()
        await self.col.update_one(
            {"id": user_id},
            {
                "$set": {"yt_refresh_token": encrypt_token(refresh_token), "yt_linked_at": now},
                "$setOnInsert": {"joined_at": now},
            },
            upsert=True,
        )

    async def get_youtube(self, user_id: int):
        doc = await self.col.find_one({"id": user_id}, {"yt_refresh_token": 1}) or {}
        return decrypt_token(doc.get("yt_refresh_token"))

    async def clear_youtube(self, user_id: int) -> None:
        await self.col.update_one(
            {"id": user_id}, {"$unset": {"yt_refresh_token": "", "yt_linked_at": ""}}
        )

    # ── upload mode (unlisted / public / private) ────────────────────────
    async def set_upload_mode(self, user_id: int, mode: str) -> None:
        now = utcnow()
        await self.col.update_one(
            {"id": user_id},
            {"$set": {"upload_mode": mode}, "$setOnInsert": {"joined_at": now}},
            upsert=True,
        )

    async def load_upload_modes(self) -> dict:
        cur = self.col.find({"upload_mode": {"$exists": True}}, {"id": 1, "upload_mode": 1})
        return {int(d["id"]): d["upload_mode"] async for d in cur}

    async def inc_uploads(self, user_id: int) -> None:
        await self.col.update_one({"id": user_id}, {"$inc": {"total_uploads": 1}})


db = Database()
