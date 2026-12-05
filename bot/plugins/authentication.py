import json
import logging

import requests
from pyrogram import filters as Filters
from pyrogram.types import InlineKeyboardMarkup, InlineKeyboardButton, Message

from ..youtube import GoogleAuth
from ..config import Config
from ..database import db
from ..translations import Messages as tr
from ..utubebot import UtubeBot


log = logging.getLogger(__name__)

# Old login system: open the URL -> allow access -> copy the code -> /authorise code
# (works for Free and Premium users; the token is saved per user in MongoDB)

auth = GoogleAuth(Config.CLIENT_ID, Config.CLIENT_SECRET)
url = auth.GetAuthUrl()


@UtubeBot.on_message(
    Filters.private
    & Filters.incoming
    & Filters.command("login")
)
async def _login(c: UtubeBot, m: Message):
    await m.reply_chat_action("typing")
    await m.reply_text(
        text=tr.LOGIN_MSG,
        reply_markup=InlineKeyboardMarkup(
            [
                [InlineKeyboardButton(text="🔗Connect YouTube Account", url=url)],
                [InlineKeyboardButton(text="How to Login?? Watch⌚", url=Config.LOGIN_GUIDE_URL)],
            ]
        ),
    )


@UtubeBot.on_message(
    Filters.private
    & Filters.incoming
    & Filters.command("authorise")
)
async def _auth(c: UtubeBot, m: Message) -> None:
    if len(m.command) == 1:
        await m.reply_text(tr.NO_AUTH_CODE_MSG, True)
        return

    code = m.command[1]

    try:
        auth = GoogleAuth(Config.CLIENT_ID, Config.CLIENT_SECRET)

        auth.Auth(code)

        refresh_token = auth.credentials.refresh_token
        if not refresh_token:
            raise ValueError(
                "Google did not return a refresh token. Remove this app from "
                "https://myaccount.google.com/permissions and /login again."
            )
        await db.set_youtube(m.from_user.id, refresh_token)

        # the owner also keeps the old credentials file (as before)
        if m.from_user.id == Config.OWNER_ID:
            auth.SaveCredentialsFile(Config.CRED_FILE)

        msg = await m.reply_text(tr.AUTH_SUCCESS_MSG, True)

        cred_data = auth.credentials.to_json()

        log.debug(f"Authentication success for {m.from_user.id}")

        msg2 = await msg.reply_text(cred_data, parse_mode=None)
        await msg2.reply_text(
            "This is your authorisation data! Save this for later use. Reply /save_auth_data to the authorisation "
            "data to re authorise later.",
            True,
        )

    except Exception as e:
        log.error(e, exc_info=True)
        await m.reply_text(tr.AUTH_FAILED_MSG.format(e), True)


@UtubeBot.on_message(
    Filters.private
    & Filters.incoming
    & Filters.command("save_auth_data")
    & Filters.reply
)
async def _save_auth_data(c: UtubeBot, m: Message) -> None:
    auth_data = m.reply_to_message.text
    try:
        data = json.loads(auth_data)
        refresh_token = data.get("refresh_token")
        if not refresh_token:
            raise ValueError("No refresh_token found in the given auth data.")

        # check that it really works before saving it
        auth = GoogleAuth(Config.CLIENT_ID, Config.CLIENT_SECRET)
        auth.LoadRefreshToken(refresh_token)
        auth.authorize()

        await db.set_youtube(m.from_user.id, refresh_token)
        if m.from_user.id == Config.OWNER_ID:
            with open(Config.CRED_FILE, "w") as f:
                f.write(auth_data)

        await m.reply_text(tr.AUTH_DATA_SAVE_SUCCESS, True)
        log.debug(f"Authentication success, auth data saved for {m.from_user.id}")
    except Exception as e:
        log.error(e, exc_info=True)
        await m.reply_text(tr.AUTH_FAILED_MSG.format(e), True)


@UtubeBot.on_message(
    Filters.private
    & Filters.incoming
    & Filters.command("logout")
)
async def _logout(c: UtubeBot, m: Message) -> None:
    try:
        token = await db.get_youtube(m.from_user.id)
        if not token:
            await m.reply_text(tr.NOT_CONNECTED_MSG, True)
            return
        await db.clear_youtube(m.from_user.id)
        try:  # best effort: tell Google the token is not needed anymore
            requests.post("https://oauth2.googleapis.com/revoke", params={"token": token}, timeout=10)
        except Exception:
            pass
        await m.reply_text(tr.LOGOUT_DONE_MSG, True)
    except Exception as e:
        log.error(e, exc_info=True)
        await m.reply_text(tr.AUTH_FAILED_MSG.format(e), True)
