"""The web version's database: players, how they sign in, and their saved parties.

It runs on PostgreSQL.  webapp.py opens it when it starts, with the password in a file named .env in the project
folder, which is never committed.  This line holds it (signin.py describes the others):

DATABASE_PASSWORD=your password

On the public site there is no .env: the host supplies DATABASE_URL, which says where its database is.

There are no game rules here.  A saved party is the dictionary Party.to_dict() makes, stored as JSON, the same as
in the desktop app's save files.
"""

import hashlib
import json
import os
import secrets
from datetime import datetime, timedelta, timezone
from functools import partial

import sqlalchemy as sa
from starlette.config import Config

ENV_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), '.env')
DATABASE_NAME = 'chargen'
LOGIN_LIFETIME = timedelta(days=30)                     # how long a browser stays signed in

tables = sa.MetaData()

players = sa.Table(
    'players', tables,
    sa.Column('id', sa.Integer, primary_key=True),
    sa.Column('profile_name', sa.String(40)),           # None until the player chooses one
    sa.Column('name_key', sa.String(120), unique=True), # the name ignoring capitals, so Bob and BOB can't both exist
    sa.Column('settings', sa.JSON, nullable=False),
    sa.Column('created', sa.DateTime, nullable=False))

sign_ins = sa.Table(                                    # a table of its own, so a player can have more than one
    'sign_ins', tables,
    sa.Column('provider', sa.String(20), primary_key=True),         # such as 'google'
    sa.Column('provider_id', sa.String(255), primary_key=True),     # the provider's permanent ID for this person
    sa.Column('player_id', sa.ForeignKey('players.id', ondelete='CASCADE'), nullable=False, index=True),
    sa.Column('email', sa.String(320)))

logins = sa.Table(                                      # one for each browser that is signed in
    'logins', tables,
    sa.Column('token_hash', sa.String(64), primary_key=True),       # the token itself is only in the browser's cookie
    sa.Column('player_id', sa.ForeignKey('players.id', ondelete='CASCADE'), nullable=False, index=True),
    sa.Column('expires', sa.DateTime, nullable=False))

saves = sa.Table(
    'saves', tables,
    sa.Column('player_id', sa.ForeignKey('players.id', ondelete='CASCADE'), primary_key=True),
    sa.Column('slot', sa.Integer, primary_key=True, autoincrement=False),
    sa.Column('party', sa.JSON, nullable=False),
    sa.Column('saved', sa.DateTime, nullable=False))


class DatabaseProblem(Exception):
    """The database can't be opened.  The message tells the owner what to do about it."""


def utc_now():                                          # every time is stored as UTC, without saying so
    return datetime.now(timezone.utc).replace(tzinfo=None)


def token_hash(token):                                  # a stolen copy of the database can't be used to sign in
    return hashlib.sha256(token.encode()).hexdigest()


def make_engine(url, **options):
    return sa.create_engine(url, json_serializer=partial(json.dumps, allow_nan=False), **options)


class Database:
    def __init__(self, engine):
        self.engine = engine
        tables.create_all(engine)                       # only makes the ones that are missing

    def player_for(self, provider, provider_id, email=None):
        """The ID of the player who signs in this way.  A new sign-in gets a new player."""
        this_one = sign_ins.c.provider == provider, sign_ins.c.provider_id == provider_id
        with self.engine.begin() as db:
            player_id = db.scalar(sa.select(sign_ins.c.player_id).where(*this_one))
            if player_id is None:
                player_id = db.execute(players.insert().values(settings={}, created=utc_now())).inserted_primary_key[0]
                db.execute(sign_ins.insert().values(provider=provider, provider_id=provider_id, player_id=player_id,
                                                    email=email))
            else:
                db.execute(sign_ins.update().where(*this_one).values(email=email))      # people do change addresses
            return player_id

    def start_login(self, player_id):
        """Sign a browser in.  Returns the token for its cookie."""
        token = secrets.token_urlsafe(32)
        with self.engine.begin() as db:
            db.execute(logins.delete().where(logins.c.expires <= utc_now()))
            db.execute(logins.insert().values(token_hash=token_hash(token), player_id=player_id,
                                              expires=utc_now() + LOGIN_LIFETIME))
        return token

    def find_login(self, token):
        """The player signed in with this token: {id, name, email, settings, expires}, or None."""
        query = sa.select(players.c.id, players.c.profile_name.label('name'), players.c.settings, sign_ins.c.email,
                          logins.c.expires).select_from(logins.join(players).outerjoin(
                              sign_ins, sign_ins.c.player_id == players.c.id)).where(
                                  logins.c.token_hash == token_hash(token), logins.c.expires > utc_now())
        with self.engine.connect() as db:
            row = db.execute(query).mappings().first()
            return dict(row) if row else None

    def end_login(self, token):
        with self.engine.begin() as db:
            db.execute(logins.delete().where(logins.c.token_hash == token_hash(token)))

    def rename_player(self, player_id, name):           # False if someone else has the name, whatever its capitals
        try:
            with self.engine.begin() as db:
                db.execute(players.update().where(players.c.id == player_id).values(
                    profile_name=name, name_key=name.casefold()))
            return True
        except sa.exc.IntegrityError:
            return False

    def save_settings(self, player_id, settings):
        with self.engine.begin() as db:
            db.execute(players.update().where(players.c.id == player_id).values(settings=settings))

    def delete_player(self, player_id):                 # their sign-ins, logins and saves go too
        with self.engine.begin() as db:
            db.execute(players.delete().where(players.c.id == player_id))

    def list_saves(self, player_id):
        """{slot number: when it was saved}, for the slots in use."""
        with self.engine.connect() as db:
            rows = db.execute(sa.select(saves.c.slot, saves.c.saved).where(
                saves.c.player_id == player_id).order_by(saves.c.slot))
            return {slot: saved.replace(tzinfo=timezone.utc) for slot, saved in rows}

    def save_party(self, player_id, slot, party):       # overwrites whatever the slot holds
        values = {'party': party, 'saved': utc_now()}
        with self.engine.begin() as db:
            replaced = db.execute(saves.update().where(*self._slot(player_id, slot)).values(**values))
            if not replaced.rowcount:
                db.execute(saves.insert().values(player_id=player_id, slot=slot, **values))

    def load_party(self, player_id, slot):              # None if the slot is empty
        with self.engine.connect() as db:
            return db.scalar(sa.select(saves.c.party).where(*self._slot(player_id, slot)))

    def delete_save(self, player_id, slot):             # False if there was nothing to delete
        with self.engine.begin() as db:
            return bool(db.execute(saves.delete().where(*self._slot(player_id, slot))).rowcount)

    @staticmethod
    def _slot(player_id, slot):
        return saves.c.player_id == player_id, saves.c.slot == slot


def connect(url):                                       # pre_ping: reconnects by itself if PostgreSQL has restarted
    return Database(make_engine(url, pool_pre_ping=True, connect_args={'connect_timeout': 5}))


def open_database(env_path=ENV_PATH, host='localhost', port=5432):
    """Connect to PostgreSQL, on this computer unless there's a DATABASE_URL, or raise DatabaseProblem saying what's
    wrong in plain words."""
    config = Config(env_path) if os.path.exists(env_path) else Config()
    address = config('DATABASE_URL', default='')
    if address:                                         # on the public site
        try:
            return connect(sa.make_url(address).set(drivername='postgresql+psycopg'))
        except sa.exc.OperationalError as error:
            raise DatabaseProblem(f"The host's database isn't answering:\n{error.orig}") from None
    password = config('DATABASE_PASSWORD', default='')
    if not password:
        raise DatabaseProblem(f'There is no database password. Make a file named .env (nothing before the dot) at\n'
                              f'{env_path}\nholding this one line, with the password you chose for PostgreSQL:\n'
                              f'DATABASE_PASSWORD=your password')
    url = sa.URL.create('postgresql+psycopg', 'postgres', password, host, port, DATABASE_NAME)
    try:
        return connect(url)
    except sa.exc.OperationalError as error:
        reason = str(error.orig).strip()
        if 'password authentication failed' in reason:
            advice = f'PostgreSQL refused the password in {env_path}. Check it against the one that opens pgAdmin.'
        elif f'database "{DATABASE_NAME}" does not exist' in reason:
            advice = f'PostgreSQL is running, but it has no database named {DATABASE_NAME}. Create it in pgAdmin.'
        else:
            advice = ("PostgreSQL isn't answering. In Windows, open Services, find the one whose name starts with "
                      "postgresql, and start it.")
        raise DatabaseProblem(f'{advice}\n\nWhat PostgreSQL said:\n{reason}') from None
