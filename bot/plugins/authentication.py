import asyncio
import logging

from pyrogram import filters as Filters
from pyrogram.types import InlineKeyboardMarkup, InlineKeyboardButton, Message

from ..config import Config
from ..database import db
from .. import oauth_web
from ..translations import Messages as tr
from ..utubebot import UtubeBot


log = logging.getLogger(__name__)


def login_markup(user_id: int) -> InlineKeyboardMarkup:
    rows = [[InlineKeyboardButton(text="🔗 Connect YouTube Account", url=oauth_web.make_login_url(user_id))]]
    if Config.LOGIN_GUIDE_URL:
        rows.append([InlineKeyboardButton(text="How to Login??", url=Config.LOGIN_GUIDE_URL)])
    return InlineKeyboardMarkup(rows)


# /login works for everyone (Free and Premium)
@UtubeBot.on_message(Filters.private & Filters.incoming & Filters.command("login"))
async def _login(c: UtubeBot, m: Message) -> None:
    if not oauth_web.is_configured():
        await m.reply_text(tr.LOGIN_UNAVAILABLE_MSG, True)
        return

    try:
        linked = bool(await db.get_youtube(m.from_user.id))
    except Exception as e:
        log.error(e, exc_info=True)
        linked = False

    await m.reply_chat_action("typing")
    await m.reply_text(
        text=tr.LOGIN_ALREADY_MSG if linked else tr.LOGIN_MSG,
        reply_markup=login_markup(m.from_user.id),
    )


@UtubeBot.on_message(Filters.private & Filters.incoming & Filters.command("logout"))
async def _logout(c: UtubeBot, m: Message) -> None:
    try:
        token = await db.get_youtube(m.from_user.id)
        if not token:
            await m.reply_text(tr.NOT_CONNECTED_MSG, True)
            return
        await db.clear_youtube(m.from_user.id)
        asyncio.get_running_loop().run_in_executor(None, oauth_web.revoke_token, token)
        await m.reply_text(tr.LOGOUT_DONE_MSG, True)
    except Exception as e:
        log.error(e, exc_info=True)
        await m.reply_text(tr.AUTH_FAILED_MSG.format(e), True)


# The old "copy the code and send /authorise code" step is gone - tell people the new way.
@UtubeBot.on_message(Filters.private & Filters.incoming & Filters.command("authorise"))
async def _authorise_old(c: UtubeBot, m: Message) -> None:
    await m.reply_text(tr.AUTHORISE_OLD_MSG, True)
