from typing import Optional
import httplib2
import os

from apiclient import discovery
from oauth2client.client import (
    OAuth2WebServerFlow,
    FlowExchangeError,
    OAuth2Credentials,
)
from oauth2client.file import Storage

# Defined here on purpose: some installed oauth2client versions do not export these
# names from oauth2client.client (ImportError at startup).
GOOGLE_TOKEN_URI = "https://oauth2.googleapis.com/token"
GOOGLE_REVOKE_URI = "https://oauth2.googleapis.com/revoke"


class AuthCodeInvalidError(Exception):
    pass


class InvalidCredentials(Exception):
    pass


class NoCredentialFile(Exception):
    pass


class GoogleAuth:
    OAUTH_SCOPE = ["https://www.googleapis.com/auth/youtube.upload"]
    REDIRECT_URI = "https://localhost:1/"
    API_SERVICE_NAME = "youtube"
    API_VERSION = "v3"

    def __init__(self, CLIENT_ID: str, CLIENT_SECRET: str):
        self.flow = OAuth2WebServerFlow(
            CLIENT_ID, CLIENT_SECRET, self.OAUTH_SCOPE, redirect_uri=self.REDIRECT_URI
        )
        self.credentials: Optional[OAuth2Credentials] = None

    def GetAuthUrl(self) -> str:
        return self.flow.step1_get_authorize_url()

    def Auth(self, code: str) -> None:
        try:
            self.credentials = self.flow.step2_exchange(code)
        except FlowExchangeError as e:
            raise AuthCodeInvalidError(e)
        except Exception:
            raise

    def authorize(self):
        try:
            if self.credentials:
                http = httplib2.Http()
                self.credentials.refresh(http)
                http = self.credentials.authorize(http)
                return discovery.build(
                    self.API_SERVICE_NAME, self.API_VERSION, http=http
                )
            else:
                raise InvalidCredentials("No credentials!")
        except Exception:
            raise

    def LoadRefreshToken(self, refresh_token: str) -> None:
        """Build credentials from a saved refresh token (the access token is fetched on authorize())."""
        args = (
            None,
            self.flow.client_id,
            self.flow.client_secret,
            refresh_token,
            None,
            GOOGLE_TOKEN_URI,
            None,
        )
        try:
            self.credentials = OAuth2Credentials(
                *args, revoke_uri=GOOGLE_REVOKE_URI, scopes=self.OAUTH_SCOPE
            )
        except TypeError:
            # very old oauth2client without the `scopes` argument
            self.credentials = OAuth2Credentials(*args, revoke_uri=GOOGLE_REVOKE_URI)

    def LoadCredentialsFile(self, cred_file: str) -> None:
        if not os.path.isfile(cred_file):
            raise NoCredentialFile(
                "No credential file named {} is found.".format(cred_file)
            )
        storage = Storage(cred_file)
        self.credentials = storage.get()

    def SaveCredentialsFile(self, cred_file: str) -> None:
        storage = Storage(cred_file)
        storage.put(self.credentials)
