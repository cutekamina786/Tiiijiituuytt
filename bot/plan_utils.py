"""
Plan helpers: IST time formatting, the Free / Premium texts and the premium
pricing (same plans as the Save Restriction bot).
"""

import html
import os
import re
from datetime import datetime, timedelta, timezone

from .config import Config
from .auth_store import is_auth, get_auth_info
from .database import db

IST = timezone(timedelta(hours=5, minutes=30))


def to_ist(dt):
    return dt.astimezone(IST) if dt else None


def fmt_ist(dt) -> str:
    return to_ist(dt).strftime("%d %b %Y, %I:%M %p") + " IST"


def fmt_left(delta) -> str:
    secs = max(0, int(delta.total_seconds()))
    days, rem = divmod(secs, 86400)
    hours, rem = divmod(rem, 3600)
    minutes = rem // 60
    return f"{days}d {hours}h {minutes}m"


def fmt_hm(delta) -> str:
    secs = max(0, int(delta.total_seconds()))
    hours, rem = divmod(secs, 3600)
    return f"{hours}h {rem // 60}m"


def safe_name(user) -> str:
    """HTML safe first name (markdown characters removed, the parser mixes both)."""
    name = (getattr(user, "first_name", None) or "User")
    name = re.sub(r"[*_`~|\[\]]", "", name).strip() or "User"
    return html.escape(name)


def mention(user) -> str:
    return f'<a href="tg://user?id={user.id}">{safe_name(user)}</a>'


PREMIUM_BENEFITS = (
    "<b>Why Go Premium?</b>\n"
    "• ♾️ Unlimited uploads (Free plan: 1 video / 24 hours)\n"
    "• 🔑 Upload to your own YouTube account\n"
    "• ⚡ Fast download and upload\n"
    "• 🔗 YouTube link sent right after the upload\n"
    "• 👑 Premium badge"
)

PREMIUM_PRICING = (
    "<b>💲 Pricing:</b>\n"
    "• <b>1 Week Plan:</b> ₹50 / $0.5\n"
    "• <b>1 Month Plan:</b> ₹150/ $1.5 (Save 25%)\n"
    "• <b>3 Month Plan:</b> ₹300 / $3 (save 50%)"
)


def premium_text() -> str:
    return (
        "<b>💎 Premium Plans</b>\n\n"
        f"{PREMIUM_BENEFITS}\n\n"
        f"{PREMIUM_PRICING}\n\n"
        "<i>Tap the button below to buy. After payment send the screenshot to the "
        "owner for instant activation.</i>"
    )


def free_start_caption(user) -> str:
    return (
        f"<b>Hey {mention(user)} 👋</b>\n\n"
        "<b>I'm Advanced YouTube Uploader Bot.</b>\n"
        "<b>👤 Your Plan: Free</b>\n"
        "🎁 Free plan: <b>1 video upload every 24 hours</b>. Get Premium for unlimited uploads.\n\n"
        "<b>⚙️ How it works:</b>\n"
        "1️⃣ Send /login, allow access, copy the code and send /authorise code\n"
        "2️⃣ Forward any Telegram video to me\n"
        "3️⃣ Reply /upload (optional title) to that video\n"
        "4️⃣ I download it, upload it and send you the YouTube link\n\n"
        "🎬 Use /uploadmode to choose Unlisted / Public / Private (default: Unlisted)\n\n"
        f"{PREMIUM_PRICING}\n\n"
        "Send /myplan to see your plan, /premium for all the details."
    )


def free_limit_text(next_at) -> str:
    when = ""
    if next_at is not None:
        left = fmt_hm(next_at - datetime.now(timezone.utc))
        when = f"Next upload available in <code>{left}</code> (<code>{fmt_ist(next_at)}</code>).\n\n"
    return (
        "<b>⏳ Free upload limit reached</b>\n\n"
        "Free plan users can upload <b>1 video every 24 hours</b>.\n"
        f"{when}"
        "Want unlimited uploads? Send /premium to see the plans."
    )


def plan_info(user_id: int):
    """('owner'|'premium'|'free', start, expiry)"""
    if user_id == Config.OWNER_ID:
        return "owner", None, None
    if is_auth(user_id):
        start, expiry = get_auth_info(user_id)
        return "premium", start, expiry
    return "free", None, None


async def myplan_text(user) -> str:
    kind, start, expiry = plan_info(user.id)
    try:
        info = await db.get_user(user.id)
    except Exception:
        info = {}
    has_cred_file = kind == "owner" and os.path.exists(Config.CRED_FILE)
    linked = "✅ Yes" if (info.get("yt_refresh_token") or has_cred_file) else "❌ Not yet (use /login)"
    uploads = info.get("total_uploads", 0)
    head = (
        f"<b>👤 Name:</b> {safe_name(user)}\n"
        f"<b>🆔 User ID:</b> <code>{user.id}</code>\n\n"
    )

    if kind == "owner":
        body = (
            "<b>👑 Plan: Owner</b>\n\n"
            "<b>📅 Validity:</b> <code>Lifetime (Owner)</code>\n\n"
            "<b>🚀 YouTube Uploads:</b> ♾️ Unlimited\n"
        )
    elif kind == "premium":
        start_text = fmt_ist(start) if start else "Not recorded"
        if expiry is None:
            end_text = "Lifetime (Permanent)"
            left = ""
        else:
            end_text = fmt_ist(expiry)
            left = f"<b>⌛ Time Left:</b> <code>{fmt_left(expiry - datetime.now(timezone.utc))}</code>\n"
        body = (
            "<b>👑 Premium Status: Active</b>\n\n"
            f"<b>🟢 Activated From:</b> <code>{start_text}</code>\n"
            f"<b>📅 Valid Till:</b> <code>{end_text}</code>\n"
            f"{left}\n"
            "<b>🚀 YouTube Uploads:</b> ♾️ Unlimited\n"
        )
    else:
        nxt = info.get("free_next_at")
        if nxt is not None and nxt.tzinfo is None:
            nxt = nxt.replace(tzinfo=timezone.utc)
        now = datetime.now(timezone.utc)
        if nxt is not None and nxt > now:
            status = f"⏳ Next free upload in <code>{fmt_hm(nxt - now)}</code>"
        else:
            status = "✅ Available now"
        body = (
            "<b>👤 Plan: Free Tier</b>\n\n"
            "<b>🚀 YouTube Uploads:</b> 1 video / 24 hours\n"
            f"<b>🎁 Free Upload:</b> {status}\n"
        )

    body += f"<b>📊 Total Uploads:</b> <code>{uploads}</code>\n"
    body += f"<b>🔗 YouTube Account Linked:</b> {linked}\n"
    if kind == "free":
        body += "\n<i>Upgrade to Premium for unlimited uploads! 🚀</i>"
    else:
        body += "\n<i>Thank you for supporting the bot! 🎉</i>"
    return head + body
