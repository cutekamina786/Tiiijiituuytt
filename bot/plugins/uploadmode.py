import logging

from pyrogram import filters as Filters
from pyrogram.types import (
    InlineKeyboardMarkup,
    InlineKeyboardButton,
    Message,
    CallbackQuery,
)

from ..auth_store import get_upload_mode, set_upload_mode, UPLOAD_MODES
from ..utubebot import UtubeBot


log = logging.getLogger(__name__)

# (button label, short description)
_MODES = {
    "unlisted": ("🟢 Unlisted", "only people with the link can watch"),
    "public": ("🔵 Public", "everyone can find and watch"),
    "private": ("🔴 Private", "only you can watch"),
}


def _text(current: str) -> str:
    label, desc = _MODES[current]
    return (
        "<b>🎬 Select your upload mode on YouTube</b>\n\n"
        f"<b>Current mode:</b> {label}\n"
        f"<i>({desc})</i>\n\n"
        "Your videos will be uploaded in the mode you select below. "
        "You can change it anytime with /uploadmode."
    )


def _buttons(current: str) -> InlineKeyboardMarkup:
    rows = []
    for mode in UPLOAD_MODES:  # unlisted, public, private - one below the other
        label = _MODES[mode][0]
        if mode == current:
            label += " ✅"
        rows.append([InlineKeyboardButton(label, callback_data=f"um+{mode}")])
    return InlineKeyboardMarkup(rows)


# Works for Free and Premium users
@UtubeBot.on_message(Filters.private & Filters.incoming & Filters.command("uploadmode"))
async def _uploadmode(c: UtubeBot, m: Message):
    current = get_upload_mode(m.from_user.id)
    await m.reply_text(_text(current), reply_markup=_buttons(current), quote=True)


uploadmode_filter = Filters.create(lambda _, __, q: bool(q.data) and q.data.startswith("um+"))


@UtubeBot.on_callback_query(uploadmode_filter)
async def _uploadmode_cb(c: UtubeBot, q: CallbackQuery):
    mode = q.data.split("+", 1)[1]
    if mode not in UPLOAD_MODES:
        await q.answer("Invalid mode.", show_alert=True)
        return

    try:
        await set_upload_mode(q.from_user.id, mode)
    except Exception as e:
        log.error(f"Saving upload mode failed: {e}", exc_info=True)
        await q.answer("Could not save. Please try again.", show_alert=True)
        return

    await q.answer(f"Upload mode set to {_MODES[mode][0][2:].strip()}")
    try:
        await q.edit_message_text(_text(mode), reply_markup=_buttons(mode))
    except Exception:
        pass  # same mode tapped again -> message not modified
