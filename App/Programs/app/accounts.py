"""Staff accounts: who can sign in, and which team they are in.

A password is stored only in a scrambled form (scrypt with a random salt) that cannot be turned back.
"""
import hashlib
import hmac
import re
import secrets
import sqlite3
import time
from contextlib import closing

import openpyxl

MOST_WRONG = 5
LOCKED_FOR = 15 * 60  # seconds
LETTERS = "abcdefghjkmnpqrstuvwxyz23456789"  # without letters and numbers that look alike


class AlreadySetUp(Exception):
    pass


def _scramble(password, salt):
    return hashlib.scrypt(password.encode(), salt=salt, n=2 ** 14, r=8, p=1)


def _new_password():
    return "-".join("".join(secrets.choice(LETTERS) for _ in range(4)) for _ in range(4))


def restricted_documents(staff_file):
    """Which teams can open each restricted document, from the staff file: {"08": ["Compliance", ...]}."""
    book = openpyxl.load_workbook(staff_file, read_only=True, data_only=True)
    heading, *rows = book["Library access"].iter_rows(values_only=True)
    book.close()
    return {re.search(r"\((\d+)\)", title).group(1): sorted({row[1] for row in rows if row[place] == "Yes"})
            for place, title in enumerate(heading) if place > 1 and title}


class NotAdded(Exception):
    """The message says why an account was not added."""


class Accounts:
    def __init__(self, database, clock=time.time):
        self.database = database
        self.clock = clock
        self._others = {}  # {a name without an active account: (wrong tries, locked until)}
        with closing(self._open()) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS accounts (
                name TEXT PRIMARY KEY, person TEXT, job TEXT, team TEXT, status TEXT, salt BLOB, password BLOB,
                wrong INTEGER DEFAULT 0, locked_until REAL DEFAULT 0)""")

    def _open(self):
        db = sqlite3.connect(self.database)
        db.row_factory = sqlite3.Row
        return db

    def are_set_up(self):
        with closing(self._open()) as db:
            return db.execute("SELECT COUNT(*) FROM accounts").fetchone()[0] > 0

    def set_up(self, staff_file):
        """Creates the accounts in the staff file. Gives the new passwords, which cannot be shown again."""
        book = openpyxl.load_workbook(staff_file, read_only=True, data_only=True)
        staff = [row[:5] for row in book["Staff"].iter_rows(min_row=2, values_only=True) if row[0]]
        book.close()
        passwords, rows = {}, []
        for name, person, job, team, status in staff:
            salt = secrets.token_bytes(16)
            passwords[name] = _new_password()
            rows.append((name, person, job, team, status, salt, _scramble(passwords[name], salt)))
        with closing(self._open()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT COUNT(*) FROM accounts").fetchone()[0]:
                raise AlreadySetUp
            db.executemany("INSERT INTO accounts (name, person, job, team, status, salt, password)"
                           " VALUES (?, ?, ?, ?, ?, ?, ?)", rows)
        return passwords

    def get(self, name):
        """The account as it is now, or None when it is closed or unknown."""
        with closing(self._open()) as db:
            row = db.execute("SELECT name, person, job, team FROM accounts WHERE name = ? AND status = 'Active'",
                             [name]).fetchone()
        return dict(row) if row else None

    def all(self):
        """Every account, also the locked and closed ones, without the scrambled passwords."""
        with closing(self._open()) as db:
            return [dict(row) for row in db.execute("SELECT name, person, job, team, status, locked_until FROM accounts ORDER BY rowid")]

    def add(self, name, person, job, team, password):
        if not all((name, person, job, password)):
            raise NotAdded("Fill in every box.")
        if not re.fullmatch("[a-z0-9]+", name):
            raise NotAdded("Use only small letters and numbers in the sign-in name.")
        salt = secrets.token_bytes(16)
        try:
            with closing(self._open()) as db, db:
                db.execute("INSERT INTO accounts (name, person, job, team, status, salt, password) VALUES (?, ?, ?, ?, 'Active', ?, ?)",
                           [name, person, job, team, salt, _scramble(password, salt)])
        except sqlite3.IntegrityError as error:
            raise NotAdded("This sign-in name is already used.") from error

    def unlock(self, name):
        """Ends the lock of 15 minutes after five wrong passwords."""
        with closing(self._open()) as db, db:
            db.execute("UPDATE accounts SET wrong = 0, locked_until = 0 WHERE name = ?", [name])

    def is_locked(self, name):
        """A name without an active account locks in the same way, so nobody can find out which names exist."""
        with closing(self._open()) as db:
            row = db.execute("SELECT locked_until FROM accounts WHERE name = ? AND status = 'Active'", [name]).fetchone()
        return (row["locked_until"] if row else self._others.get(name, (0, 0))[1]) > self.clock()

    def _count_other(self, name):
        """Counts a try with a name that cannot sign in. It is only kept in memory, because it can be a typing mistake."""
        wrong, locked_until = self._others.get(name, (0, 0))
        if locked_until > self.clock():
            return
        if len(self._others) >= 1000:
            self._others.clear()
        self._others[name] = (0, self.clock() + LOCKED_FOR) if wrong + 1 >= MOST_WRONG else (wrong + 1, 0)

    def sign_in(self, name, password):
        """Gives the account, or None. The reason is not given, so nobody can find out which names exist."""
        with closing(self._open()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM accounts WHERE name = ?", [name]).fetchone()
            scrambled = _scramble(password, row["salt"] if row else b"no such account.")
            if not row or row["status"] != "Active":
                self._count_other(name)
                return None
            if row["locked_until"] > self.clock():
                return None
            if not hmac.compare_digest(scrambled, row["password"]):
                wrong = row["wrong"] + 1
                locked = self.clock() + LOCKED_FOR if wrong >= MOST_WRONG else 0
                db.execute("UPDATE accounts SET wrong = ?, locked_until = ? WHERE name = ?",
                           [0 if locked else wrong, locked, name])
                return None
            db.execute("UPDATE accounts SET wrong = 0, locked_until = 0 WHERE name = ?", [name])
        return self.get(name)

    def set_password(self, name, password):
        """Replaces the password, and unlocks the account."""
        salt = secrets.token_bytes(16)
        with closing(self._open()) as db, db:
            db.execute("UPDATE accounts SET salt = ?, password = ?, wrong = 0, locked_until = 0 WHERE name = ?",
                       [salt, _scramble(password, salt), name])

    def change(self, name, team=None, status=None):
        with closing(self._open()) as db, db:
            db.execute("UPDATE accounts SET team = COALESCE(?, team), status = COALESCE(?, status) WHERE name = ?",
                       [team, status, name])
