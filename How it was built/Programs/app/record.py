"""The record of questions and answers. Nobody can edit an entry, and each one is deleted after 90 days."""
import json
import sqlite3
import time
from contextlib import closing

KEPT_FOR = 90 * 24 * 60 * 60  # seconds
HIDDEN = "Hidden: a restricted document was used"


class Record:
    def __init__(self, database, clock=time.time):
        self.database = database
        self.clock = clock
        with closing(self._open()) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS questions (
                id INTEGER PRIMARY KEY AUTOINCREMENT, asked REAL, name TEXT, question TEXT, answer TEXT, sources TEXT,
                seconds REAL, restricted INTEGER)""")
            if "general" not in [column["name"] for column in db.execute("PRAGMA table_info(questions)")]:
                # 1 for a question on the General side. The questions from before the switch were all on the Work side
                db.execute("ALTER TABLE questions ADD COLUMN general INTEGER DEFAULT 0")
            self._delete_old(db)

    def _open(self):
        db = sqlite3.connect(self.database)
        db.row_factory = sqlite3.Row
        return db

    def _delete_old(self, db):
        db.execute("DELETE FROM questions WHERE asked <= ?", [self.clock() - KEPT_FOR])

    def add(self, name, question, answer, seconds, restricted, general=False):
        """Saves one question and gives its number. Restricted is saved with it, so the answer stays hidden when its
        document is gone."""
        sources = [{key: s[key] for key in ("document_id", "name", "section", "version", "date", "text")} for s in answer.sources]
        with closing(self._open()) as db, db:
            self._delete_old(db)
            return db.execute("INSERT INTO questions (asked, name, question, answer, sources, seconds, restricted,"
                              " general) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                              [self.clock(), name, question, answer.text, json.dumps(sources), seconds, restricted,
                               int(general)]).lastrowid

    def entries(self):
        """Every entry, the newest first."""
        with closing(self._open()) as db:
            rows = db.execute("SELECT * FROM questions WHERE asked > ? ORDER BY id DESC", [self.clock() - KEPT_FOR])
            return [{**row, "sources": json.loads(row["sources"])} for row in map(dict, rows)]
