import logging

from pyrogram import filters as Filters
from pyrogram.types import Message

from ..utubebot import UtubeBot
from ..config import Config
from ..auth_store import add_auth, remove_auth, get_auth_users, get_auth_info, get_broadcast_users
from ..plan_utils import fmt_ist


log = logging.getLogger(__name__)

owner_filter = Filters.create(lambda _, __, m: bool(m.from_user) and m.from_user.id == Config.OWNER_ID)


# /add_premium (the old /addauth works too). Saved in MongoDB Atlas.
@UtubeBot.on_message(
    Filters.private
    & Filters.incoming
    & Filters.command(["add_premium", "addpremium", "addauth"])
    & owner_filter
)
async def _add_premium(c: UtubeBot, m: Message):
    if len(m.command) < 2:
        await m.reply_text(
            "Usage: /add_premium user_id days\n\n"
            "Days defaults to 7 if not given. Use 0 for permanent premium.",
            True,
        )
        return
    try:
        uid = int(m.command[1])
        days = int(m.command[2]) if len(m.command) > 2 else 7
    except ValueError:
        await m.reply_text("Invalid user id or days. Both must be numbers.", True)
        return
    if days < 0:
        await m.reply_text("Days can not be negative.", True)
        return

    try:
        await add_auth(uid, days)
    except Exception as e:
        log.error(e, exc_info=True)
        await m.reply_text(f"❌ Could not save to MongoDB: {e}", True)
        return

    start, expiry = get_auth_info(uid)
    if expiry is None:
        duration = "Permanent"
        expires = "Never (Lifetime)"
    else:
        duration = f"{days} day(s)"
        expires = fmt_ist(expiry)
    await m.reply_text(
        f"✅ Premium added for user `{uid}`.\n\n"
        f"**Duration:** {duration}\n"
        f"**Expires:** {expires}",
        True,
    )

    try:
        await c.send_message(
            uid,
            f"🎉 **Premium activated!**\n\n**Validity:** {duration}\n**Expires:** {expires}\n\n"
            "You now have unlimited uploads. Send /myplan to see your plan.",
        )
    except Exception:
        pass  # the user has not started the bot yet


@UtubeBot.on_message(
    Filters.private
    & Filters.incoming
    & Filters.command(["remove_premium", "rmpremium", "rmauth"])
    & owner_filter
)
async def _remove_premium(c: UtubeBot, m: Message):
    if len(m.command) < 2:
        await m.reply_text("Usage: /remove_premium user_id", True)
        return
    try:
        uid = int(m.command[1])
    except ValueError:
        await m.reply_text("Invalid user id.", True)
        return

    try:
        await remove_auth(uid)
    except Exception as e:
        log.error(e, exc_info=True)
        await m.reply_text(f"❌ Could not save to MongoDB: {e}", True)
        return
    await m.reply_text(f"✅ Premium removed from user `{uid}`.\nNow this user is on the Free plan.", True)


@UtubeBot.on_message(
    Filters.private & Filters.incoming & Filters.command("users") & owner_filter
)
async def _users(c: UtubeBot, m: Message):
    users = sorted(get_auth_users())
    head = f"👥 **Total users:** {len(get_broadcast_users())}\n"
    if not users:
        await m.reply_text(head + "\n📋 No premium users yet.", True)
        return
    user_list = "\n".join(f"• `{uid}`" for uid in users[:100])
    more = f"\n\n...and {len(users) - 100} more." if len(users) > 100 else ""
    await m.reply_text(f"{head}\n💎 **Premium users ({len(users)}):**\n\n{user_list}{more}", True)
