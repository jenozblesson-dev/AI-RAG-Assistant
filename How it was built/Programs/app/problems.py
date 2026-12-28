"""The reported problems. A report points to its question in the record, and is deleted together with it."""
import sqlite3
import time
from contextlib import closing

REASONS = ("Wrong answer", "Wrong source", "Out of date", "Something missing")
NEW, CLOSED = "New", "Closed"
STATUSES = ("Being checked", CLOSED)  # what the Admin can choose
LONGEST = 300  # characters in a comment


class Problems:
    """The table of questions must exist first (see record.py)."""
    def __init__(self, database, clock=time.time):
        self.database = database
        self.clock = clock
        with closing(self._open()) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS problems (
                id INTEGER PRIMARY KEY AUTOINCREMENT, question_id INTEGER, reported REAL, reason TEXT, comment TEXT,
                status TEXT, done TEXT)""")
            db.execute("""CREATE TRIGGER IF NOT EXISTS problems_go_with_their_question AFTER DELETE ON questions
                BEGIN DELETE FROM problems WHERE question_id = OLD.id; END""")

    def _open(self):
        db = sqlite3.connect(self.database)
        db.row_factory = sqlite3.Row
        return db

    def add(self, question_id, reason, comment):
        with closing(self._open()) as db, db:
            db.execute("INSERT INTO problems (question_id, reported, reason, comment, status, done) VALUES (?, ?, ?, ?, ?, '')",
                       [question_id, self.clock(), reason, shorten(comment), NEW])

    def change(self, problem_id, status, done):
        with closing(self._open()) as db, db:
            db.execute("UPDATE problems SET status = ?, done = ? WHERE id = ?", [status, shorten(done), problem_id])

    def all(self, entries):
        """Every report with its question, given the entries of the record. The closed ones come last, then the newest first."""
        by_number = {entry["id"]: entry for entry in entries}
        with closing(self._open()) as db:
            rows = db.execute("SELECT * FROM problems ORDER BY status = ?, id DESC", [CLOSED])
            return [{**row, "entry": by_number[row["question_id"]]} for row in rows if row["question_id"] in by_number]


def shorten(text):
    return text.replace("\r\n", "\n").strip()[:LONGEST]
