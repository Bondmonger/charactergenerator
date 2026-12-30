"""The web version's database: players, how they sign in, and their saved parties.

It runs on PostgreSQL.  webapp.py opens it when it starts, with the password in a file named .env in the project
folder, which holds this one line and is never committed:

DATABASE_PASSWORD=your password

There are no game rules here.  A saved party is the dictionary Party.to_dict() makes, stored as JSON, the same as
in the desktop app's save files.
"""

import json
import os
from datetime import datetime, timezone
from functools import partial

import sqlalchemy as sa
from starlette.config import Config

ENV_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), '.env')
DATABASE_NAME = 'chargen'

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


def make_engine(url, **options):
    return sa.create_engine(url, json_serializer=partial(json.dumps, allow_nan=False), **options)


class Database:
    def __init__(self, engine):
        self.engine = engine
        tables.create_all(engine)                       # only makes the ones that are missing

    def player_for(self, provider, provider_id):
        """The ID of the player who signs in this way.  A new sign-in gets a new player."""
        with self.engine.begin() as db:
            player_id = db.scalar(sa.select(sign_ins.c.player_id).where(
                sign_ins.c.provider == provider, sign_ins.c.provider_id == provider_id))
            if player_id is None:
                player_id = db.execute(players.insert().values(settings={}, created=utc_now())).inserted_primary_key[0]
                db.execute(sign_ins.insert().values(provider=provider, provider_id=provider_id, player_id=player_id))
            return player_id

    def list_saves(self, player_id):
        """{slot number: when it was saved, in this computer's time zone}, for the slots in use."""
        with self.engine.connect() as db:
            rows = db.execute(sa.select(saves.c.slot, saves.c.saved).where(
                saves.c.player_id == player_id).order_by(saves.c.slot))
            return {slot: saved.replace(tzinfo=timezone.utc).astimezone() for slot, saved in rows}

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


def open_database(env_path=ENV_PATH, host='localhost', port=5432):
    """Connect to PostgreSQL on this computer, or raise DatabaseProblem saying what's wrong in plain words."""
    config = Config(env_path) if os.path.exists(env_path) else Config()
    password = config('DATABASE_PASSWORD', default='')
    if not password:
        raise DatabaseProblem(f'There is no database password. Make a file named .env (nothing before the dot) at\n'
                              f'{env_path}\nholding this one line, with the password you chose for PostgreSQL:\n'
                              f'DATABASE_PASSWORD=your password')
    url = sa.URL.create('postgresql+psycopg', 'postgres', password, host, port, DATABASE_NAME)
    try:
        # pre_ping: reconnects by itself if PostgreSQL has restarted
        return Database(make_engine(url, pool_pre_ping=True, connect_args={'connect_timeout': 5}))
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
