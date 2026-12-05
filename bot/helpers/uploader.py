import os
import random
import asyncio
import logging
from typing import Optional, Tuple

from oauth2client.client import AccessTokenRefreshError

from ..youtube import GoogleAuth, YouTube
from ..config import Config
from ..database import db
from ..auth_store import get_upload_mode
from ..translations import Messages as tr


log = logging.getLogger(__name__)


class Uploader:
    def __init__(self, file: str, title: Optional[str] = None, user_id: Optional[int] = None):
        self.file = file
        self.title = title
        self.user_id = user_id
        self.video_category = {
            1: "Film & Animation",
            2: "Autos & Vehicles",
            10: "Music",
            15: "Pets & Animal",
            17: "Sports",
            19: "Travel & Events",
            20: "Gaming",
            22: "People & Blogs",
            23: "Comedy",
            24: "Entertainment",
            25: "News & Politics",
            26: "Howto & Style",
            27: "Education",
            28: "Science & Technology",
            29: "Nonprofits & Activism",
        }

    async def start(self, progress: callable = None, *args) -> Tuple[bool, str]:
        self.progress = progress
        self.args = args

        await self._upload()

        return self.status, self.message

    async def _upload(self) -> None:
        try:
            loop = asyncio.get_running_loop()

            auth = GoogleAuth(Config.CLIENT_ID, Config.CLIENT_SECRET)

            # every user uploads to THEIR OWN YouTube account (saved by /login in MongoDB).
            # The owner can still fall back to the old auth_token.txt file.
            refresh_token = await db.get_youtube(self.user_id) if self.user_id else None
            if refresh_token:
                auth.LoadRefreshToken(refresh_token)
            elif self.user_id == Config.OWNER_ID and os.path.isfile(Config.CRED_FILE):
                auth.LoadCredentialsFile(Config.CRED_FILE)
            else:
                self.status = False
                self.message = tr.NOT_AUTHENTICATED_MSG
                return

            google = await loop.run_in_executor(None, auth.authorize)
            if Config.VIDEO_CATEGORY and Config.VIDEO_CATEGORY in self.video_category:
                categoryId = Config.VIDEO_CATEGORY
            else:
                categoryId = random.choice(list(self.video_category))

            categoryName = self.video_category[categoryId]
            title = self.title if self.title else os.path.basename(self.file)
            title = (
                (Config.VIDEO_TITLE_PREFIX + title + Config.VIDEO_TITLE_SUFFIX)
                .replace("<", "")
                .replace(">", "")[:100]
            )
            description = (
                Config.VIDEO_DESCRIPTION
            )[:5000]
            # the mode the user chose with /uploadmode (default: unlisted)
            privacyStatus = get_upload_mode(self.user_id)

            properties = dict(
                title=title,
                description=description,
                category=categoryId,
                privacyStatus=privacyStatus,
            )

            log.debug(f"payload for {self.file} : {properties}")

            youtube = YouTube(google)
            r = await loop.run_in_executor(
                None, youtube.upload_video, self.file, properties
            )

            log.debug(r)

            video_id = r["id"]
            self.status = True
            self.message = (
                f"Title: {title}\n Link: https://youtu.be/{video_id}"
                f"\n\nCategory ID: {categoryName} | Category Code: {categoryId} |"
                f"\nPrivacy: {privacyStatus.capitalize()}"
            )
        except AccessTokenRefreshError as e:
            log.error(e, exc_info=True)
            self.status = False
            if "invalid_grant" in str(e):
                # access was revoked / expired -> forget the dead token
                if self.user_id:
                    try:
                        await db.clear_youtube(self.user_id)
                    except Exception:
                        pass
                self.message = tr.YT_ACCESS_EXPIRED_MSG
            else:
                self.message = f"Error occuered during upload.\nError details: {e}"
        except Exception as e:
            log.error(e, exc_info=True)
            self.status = False
            self.message = f"Error occuered during upload.\nError details: {e}"
