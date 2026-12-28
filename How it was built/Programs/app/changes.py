"""The list "Access changes": every change to who can open a document, and to accounts. Only the MLRO reads it."""
import sqlite3
import time
from contextlib import closing


class AccessChanges:
    def __init__(self, database, clock=time.time):
        self.database = database
        self.clock = clock
        with closing(self._open()) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS access_changes (
                id INTEGER PRIMARY KEY AUTOINCREMENT, changed REAL, name TEXT, what TEXT, old TEXT, new TEXT, restricted INTEGER)""")
            for action in ("UPDATE", "DELETE"):  # the database itself refuses to change a row
                db.execute(f"""CREATE TRIGGER IF NOT EXISTS access_changes_no_{action.lower()} BEFORE {action} ON access_changes
                    BEGIN SELECT RAISE(ABORT, 'Nobody can edit this list'); END""")

    def _open(self):
        db = sqlite3.connect(self.database)
        db.row_factory = sqlite3.Row
        return db

    def add(self, name, what, old, new, restricted=False):
        """Restricted is the mark for a change that gives someone access to a restricted document."""
        with closing(self._open()) as db, db:
            db.execute("INSERT INTO access_changes (changed, name, what, old, new, restricted) VALUES (?, ?, ?, ?, ?, ?)",
                       [self.clock(), name, what, old, new, bool(restricted)])

    def all(self):
        """Every change, the newest first."""
        with closing(self._open()) as db:
            return [dict(row) for row in db.execute("SELECT * FROM access_changes ORDER BY id DESC")]
