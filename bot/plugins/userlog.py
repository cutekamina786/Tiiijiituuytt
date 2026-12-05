import logging

from pyrogram import filters as Filters
from pyrogram.types import Message

from ..auth_store import register_user
from ..utubebot import UtubeBot

log = logging.getLogger(__name__)


# group=-3: runs before the force-subscribe gate (-2), for EVERY private message, so every
# user who ever talks to the bot is saved in MongoDB (needed for /broadcast after restarts).
@UtubeBot.on_message(Filters.private & Filters.incoming, group=-3)
async def _register(c: UtubeBot, m: Message):
    try:
        await register_user(m.from_user)
    except Exception as e:
        log.error(f"Saving user failed: {e}")
