from pyrogram import filters as Filters
from pyrogram.types import (
    InlineKeyboardMarkup,
    InlineKeyboardButton,
    Message,
    CallbackQuery,
)

from .. import oauth_web
from ..auth_store import auth_filter
from ..translations import Messages as tr
from ..utubebot import UtubeBot


def map_btns(pos, user_id):
    if pos == 1:
        button = [[InlineKeyboardButton(text="-->", callback_data="help+2")]]
    elif pos == len(tr.HELP_MSG) - 1:
        button = [[InlineKeyboardButton(text="<--", callback_data=f"help+{pos-1}")]]
        if oauth_web.is_configured():
            button.append(
                [InlineKeyboardButton(text="🔗 Connect YouTube", url=oauth_web.make_login_url(user_id))]
            )
    else:
        button = [
            [
                InlineKeyboardButton(text="<--", callback_data=f"help+{pos-1}"),
                InlineKeyboardButton(text="-->", callback_data=f"help+{pos+1}"),
            ],
        ]
    return button


# Premium users get the full help pages (Free users get their own /help in non-auth-user.py)
@UtubeBot.on_message(
    Filters.private
    & Filters.incoming
    & Filters.command("help")
    & auth_filter
)
async def _help(c: UtubeBot, m: Message):
    await m.reply_chat_action("typing")
    await m.reply_text(
        text=tr.HELP_MSG[1],
        reply_markup=InlineKeyboardMarkup(map_btns(1, m.from_user.id)),
    )


help_callback_filter = Filters.create(
    lambda _, __, query: query.data.startswith("help+")
)


@UtubeBot.on_callback_query(help_callback_filter)
async def help_answer(c: UtubeBot, q: CallbackQuery):
    pos = int(q.data.split("+")[1])
    await q.answer()
    await q.edit_message_text(
        text=tr.HELP_MSG[pos], reply_markup=InlineKeyboardMarkup(map_btns(pos, q.from_user.id))
    )
