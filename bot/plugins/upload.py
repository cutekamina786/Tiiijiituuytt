import os
import time
import string
import random
import logging
import asyncio
import datetime
from typing import Tuple, Union

from pyrogram import StopTransmission
from pyrogram import filters as Filters
from pyrogram.types import InlineKeyboardMarkup, InlineKeyboardButton, Message

from ..translations import Messages as tr
from ..helpers.downloader import Downloader
from ..helpers.uploader import Uploader
from ..config import Config
from ..database import db
from ..plan_utils import plan_info, free_limit_text
from ..utubebot import UtubeBot


log = logging.getLogger(__name__)


# /upload works for everyone: Premium = unlimited, Free = 1 video every 24 hours
@UtubeBot.on_message(
    Filters.private
    & Filters.incoming
    & Filters.command("upload")
)
async def _upload(c: UtubeBot, m: Message):
    uid = m.from_user.id

    has_login = bool(await db.get_youtube(uid)) or (
        uid == Config.OWNER_ID and os.path.exists(Config.CRED_FILE)
    )
    if not has_login:
        await m.reply_text(tr.NOT_AUTHENTICATED_MSG, True)
        return

    if not m.reply_to_message:
        await m.reply_text(tr.NOT_A_REPLY_MSG, True)
        return

    message = m.reply_to_message

    if not message.media:
        await m.reply_text(tr.NOT_A_MEDIA_MSG, True)
        return

    if not valid_media(message):
        await m.reply_text(tr.NOT_A_VALID_MEDIA_MSG, True)
        return

    # Free plan: reserve the one upload per 24 hours (atomic, so two /upload sent at the
    # same moment can not both pass). It is given back if the download/upload fails.
    is_free = plan_info(uid)[0] == "free"
    if is_free:
        allowed, next_at = await db.claim_free_slot(uid, Config.FREE_UPLOAD_WINDOW_HOURS)
        if not allowed:
            await m.reply_text(
                free_limit_text(next_at),
                reply_markup=InlineKeyboardMarkup(
                    [
                        [InlineKeyboardButton("💎 View Premium Plans", callback_data="premium_plans_btn")],
                        [InlineKeyboardButton("📞 Contact Admin", url=Config.ADMIN_CONTACT_URL)],
                    ]
                ),
                quote=True,
            )
            return

    if c.counter >= 15:
        await m.reply_text(tr.DAILY_QOUTA_REACHED, True)

    success = False
    downloaded = None
    try:
        snt = await m.reply_text(tr.PROCESSING, True)
        c.counter += 1
        download_id = get_download_id(c.download_controller)
        c.download_controller[download_id] = True

        download = Downloader(m)
        status, file = await download.start(progress, snt, c, download_id)
        log.debug("download: %s %s", status, file)
        c.download_controller.pop(download_id, None)

        if not status:
            c.counter -= 1
            c.counter = max(0, c.counter)
            await snt.edit_text(text=file, parse_mode="markdown")
            return
        downloaded = file

        try:
            await snt.edit_text("Yummy😋i Downloaded, Now starting to upload to Your youtube Channel...")
        except Exception as e:
            log.warning(e, exc_info=True)
            pass

        title = " ".join(m.command[1:])
        upload = Uploader(file, title, uid)
        status, link = await upload.start(progress, snt)
        log.debug("upload: %s %s", status, link)
        if not status:
            c.counter -= 1
            c.counter = max(0, c.counter)
        else:
            success = True
            try:
                await db.inc_uploads(uid)
            except Exception as e:
                log.warning(e)
            if is_free:
                link += (
                    f"\n\nFree plan: next upload available after "
                    f"{Config.FREE_UPLOAD_WINDOW_HOURS} hours. Get /premium for unlimited uploads."
                )
        await snt.edit_text(text=link, parse_mode="markdown")
    finally:
        if is_free and not success:
            try:
                await db.release_free_slot(uid)
            except Exception as e:
                log.error(f"Could not release free slot of {uid}: {e}")
        if downloaded and os.path.isfile(downloaded):
            try:
                os.remove(downloaded)
            except Exception:
                pass


def get_download_id(storage: dict) -> str:
    while True:
        download_id = "".join([random.choice(string.ascii_letters) for i in range(3)])
        if download_id not in storage:
            break
    return download_id


def valid_media(media: Message) -> bool:
    if media.video:
        return True
    elif media.video_note:
        return True
    elif media.animation:
        return True
    elif media.document and "video" in media.document.mime_type:
        return True
    else:
        return False


def human_bytes(
    num: Union[int, float], split: bool = False
) -> Union[str, Tuple[int, str]]:
    base = 1024.0
    sufix_list = ["B", "KB", "MB", "GB", "TB", "PB", "EB", "ZB", "YB"]
    for unit in sufix_list:
        if abs(num) < base:
            if split:
                return round(num, 2), unit
            return f"{round(num, 2)} {unit}"
        num /= base


async def progress(
    cur: Union[int, float],
    tot: Union[int, float],
    start_time: float,
    status: str,
    snt: Message,
    c: UtubeBot,
    download_id: str,
):
    if not c.download_controller.get(download_id):
        raise StopTransmission

    try:
        diff = int(time.time() - start_time)

        if (int(time.time()) % 5 == 0) or (cur == tot):
            await asyncio.sleep(1)
            speed, unit = human_bytes(cur / diff, True)
            curr = human_bytes(cur)
            tott = human_bytes(tot)
            eta = datetime.timedelta(seconds=int(((tot - cur) / (1024 * 1024)) / speed))
            elapsed = datetime.timedelta(seconds=diff)
            progress = round((cur * 100) / tot, 2)
            text = f"{status}\n\n{progress}% done.\n{curr} of {tott}\nSpeed: {speed} {unit}PS"
            f"\nETA: {eta}\nElapsed: {elapsed}"
            await snt.edit_text(
                text=text,
                reply_markup=InlineKeyboardMarkup(
                    [[InlineKeyboardButton("Cancel!🚫", f"cncl+{download_id}")]]
                ),
            )

    except Exception as e:
        log.info(e)
        pass
