import asyncio
import logging

from pyrogram import filters as Filters
from pyrogram.errors import FloodWait
from pyrogram.types import Message

from ..utubebot import UtubeBot
from ..config import Config
from ..auth_store import get_broadcast_users


log = logging.getLogger(__name__)

owner_filter = Filters.create(lambda _, __, m: bool(m.from_user) and m.from_user.id == Config.OWNER_ID)


async def _send(msg: Message, uid: int):
    try:
        await msg.copy(uid)
        return True
    except FloodWait as e:
        # Pyrogram 1.x uses .x, 2.x uses .value
        wait = getattr(e, "value", None) or getattr(e, "x", None) or 5
        await asyncio.sleep(int(wait) + 1)
        return await _send(msg, uid)
    except Exception as e:
        log.debug(f"Broadcast failed for {uid}: {e}")
        return False


# The users come from MongoDB (loaded at startup), so a bot restart does not lose anyone.
@UtubeBot.on_message(
    Filters.private & Filters.incoming & Filters.command("broadcast") & owner_filter
)
async def _broadcast(c: UtubeBot, m: Message):
    if not m.reply_to_message:
        await m.reply_text("📢 Reply to a message to broadcast it.", True)
        return

    users = list(get_broadcast_users())
    total = len(users)
    if total == 0:
        await m.reply_text("No users to broadcast to yet.", True)
        return

    status = await m.reply_text(f"📢 Broadcasting to {total} user(s)...", True)
    success, failed = 0, 0
    for i, uid in enumerate(users, 1):
        if await _send(m.reply_to_message, uid):
            success += 1
        else:
            failed += 1
        await asyncio.sleep(0.05)  # flood prevention
        if i % 50 == 0:
            try:
                await status.edit_text(f"📢 Broadcasting... {i}/{total}")
            except Exception:
                pass

    await status.edit_text(
        f"📢 **Broadcast complete!**\n\n"
        f"✅ Success: {success}\n"
        f"❌ Failed: {failed}\n"
        f"👥 Total: {total}"
    )


@UtubeBot.on_message(
    Filters.private & Filters.incoming & Filters.command("broadusers") & owner_filter
)
async def _broadusers(c: UtubeBot, m: Message):
    users = sorted(get_broadcast_users())
    total = len(users)
    if total == 0:
        await m.reply_text("📋 No broadcast users registered yet.", True)
        return
    uid_list = "\n".join(f"• `{uid}`" for uid in users[:50])
    suffix = f"\n\n...and {total - 50} more." if total > 50 else ""
    await m.reply_text(f"👥 **Broadcast users ({total}):**\n\n{uid_list}{suffix}", True)
