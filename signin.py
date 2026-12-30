"""Signing in to the web version with Google, and the rules for profile names.

Google shows its own page, checks who the person is, and sends their browser back to /auth/google with proof.
Authlib checks that proof.  We never see a password.  The two values that identify this app to Google are in .env,
beside the database password, and are never committed:

GOOGLE_CLIENT_ID=...
GOOGLE_CLIENT_SECRET=...
"""

import os
import unicodedata

from authlib.integrations.starlette_client import OAuth
from starlette.config import Config

from database import ENV_PATH

GOOGLE_ADDRESSES = 'https://accounts.google.com/.well-known/openid-configuration'       # where Google lists its own
LONGEST_NAME = 20                                       # so it always fits in the header


class SignInProblem(Exception):
    """Sign-in isn't set up.  The message tells the owner what to do about it."""


def google_client(env_path=ENV_PATH):
    """What talks to Google, or SignInProblem saying which value is missing from .env."""
    config = Config(env_path) if os.path.exists(env_path) else Config()
    values = {name: config(name, default='') for name in ('GOOGLE_CLIENT_ID', 'GOOGLE_CLIENT_SECRET')}
    missing = [name for name, value in values.items() if not value]
    if missing:
        raise SignInProblem(f"{' and '.join(missing)} can't be found in\n{env_path}\n"
                            f'Each goes on a line of its own, like this:\n{missing[0]}=the value from Google')
    # openid and email are basic identity permissions, which need no approval from Google.  We don't ask for their name.
    return OAuth().register('google', server_metadata_url=GOOGLE_ADDRESSES, client_id=values['GOOGLE_CLIENT_ID'],
                            client_secret=values['GOOGLE_CLIENT_SECRET'],
                            client_kwargs={'scope': 'openid email'})


def tidy_name(name):
    """A profile name as it will be stored, or ValueError saying what's wrong with it."""
    name = ' '.join(unicodedata.normalize('NFKC', name).split())        # so look-alike spellings count as the same
    if not name:
        raise ValueError('A profile name needs at least one character.')
    if len(name) > LONGEST_NAME:
        raise ValueError(f'A profile name can have up to {LONGEST_NAME} characters.')
    if not name.isprintable():
        raise ValueError("That name has characters in it that can't be shown.")
    return name
