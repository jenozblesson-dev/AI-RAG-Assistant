"""Runs a question set, and keeps each answer with the app's suggestion and the owner's mark.

This file reads the tests folder. The part that writes answers never does: it gets only the question.
"""
import json
import re
import sqlite3
import time
from contextlib import closing, nullcontext
from pathlib import Path

import openpyxl

from app import answering, checking, followup

PRACTICE = Path(__file__).resolve().parent.parent / "tests" / "practice-questions.xlsx"
FINAL = PRACTICE.with_name("final-questions.xlsx")  # opened only when the owner starts the final run
OWN = "Owner's own"  # a question without key facts
CLOSED = "This account cannot sign in, so the question was not asked."
RUNNING, DONE, STOPPED = "Being asked", "Finished", "Stopped"


def practice_questions():
    book = openpyxl.load_workbook(PRACTICE, read_only=True, data_only=True)
    heading, *rows = book["Questions"].iter_rows(values_only=True)
    follow_heading, *follow_rows = book["Follow-up questions"].iter_rows(values_only=True)
    book.close()
    names = {"ID": "id", "Sign-in name": "who", "Type": "type", "Question": "question", "Expected answer": "expected",
             "Source": "source", "Must include or must not show": "must"}
    questions = [{names[title]: str(value or "") for title, value in zip(heading, row) if title in names}
                 for row in rows if row[0]]
    names = {"ID": "id", "Sign-in name": "who", "First question": "first", "Follow-up": "question",
             "Expected answer to the follow-up": "expected", "Source": "source"}
    for row in follow_rows:
        if row[0]:
            test = {names[title]: str(value or "") for title, value in zip(follow_heading, row) if title in names}
            # This sheet has no key facts, so each part of the expected answer is one. Words in brackets are extra.
            facts = re.split(r"[,.:;]\s+", re.sub(r"\s*\(.*?\)", "", test["expected"]).rstrip(". "))
            questions.append({**test, "type": "Follow-up question", "must": "; ".join(facts)})
    return questions


class NotReady(Exception):
    """The file with the final questions cannot be used yet. The message says why."""


def final_questions(path=FINAL):
    """The filled rows of the sheet Questions. The sheet for the owner's own questions is not part of version 1."""
    names = {"ID": "id", "Sign-in name": "who", "Type": "type", "Question": "question", "Expected answer": "expected",
             "Source": "source", "Must include or must not show": "must"}
    questions = []
    book = openpyxl.load_workbook(path, read_only=True, data_only=True)
    for sheet in [sheet for sheet in book if sheet.title == "Questions"]:
        rows = [[str(value if value is not None else "").strip() for value in row] for row in sheet.iter_rows(values_only=True)]
        top = next((n for n, row in enumerate(rows) if {"ID", "Sign-in name", "Question"} <= set(row)), None)
        for n, row in enumerate(rows[top + 1:] if top is not None else [], (top or 0) + 2):
            test = {**dict.fromkeys(names.values(), ""), **{names[title]: value for title, value in zip(rows[top], row) if title in names}}
            if test["question"]:
                questions.append({**test, "id": test["id"] or f"Own {n}", "type": test["type"] or OWN})
    book.close()
    if not questions:
        raise NotReady("The file has no sheet Questions with filled rows under the headings ID, Sign-in name and Question.")
    return questions


def as_asked(test):
    """The question as the report shows it. For a follow-up, only the answer to the second question is kept."""
    return f"First: {test['first']} Then: {test['question']}" if test.get("first") else test["question"]


class TestRuns:
    def __init__(self, database, clock=time.time):
        self.database = database
        self.clock = clock
        with closing(self._open()) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS test_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, model TEXT, started REAL, total INTEGER, state TEXT)""")
            db.execute("""CREATE TABLE IF NOT EXISTS test_answers (
                run_id INTEGER, question_id TEXT, who TEXT, type TEXT, question TEXT, expected TEXT, expected_source TEXT,
                answer TEXT, sources TEXT, seconds REAL, suggestion TEXT, problems TEXT, leaked INTEGER, restricted TEXT,
                mark TEXT, reason TEXT, marked_by TEXT, PRIMARY KEY (run_id, question_id))""")
            db.execute("""CREATE TABLE IF NOT EXISTS test_checks (
                run_id INTEGER, check_id TEXT, result TEXT, note TEXT, PRIMARY KEY (run_id, check_id))""")

    def _open(self):
        db = sqlite3.connect(self.database)
        db.row_factory = sqlite3.Row
        return db

    def stop_unfinished(self):
        """For the start of the app: a run that was going when the app closed cannot go on."""
        with closing(self._open()) as db, db:
            db.execute("UPDATE test_runs SET state = ? WHERE state = ?", [STOPPED, RUNNING])

    def start(self, name, model, total):
        with closing(self._open()) as db, db:
            return db.execute("INSERT INTO test_runs (name, model, started, total, state) VALUES (?, ?, ?, ?, ?)",
                              [name, model, self.clock(), total, RUNNING]).lastrowid

    def end(self, run_id, state):
        with closing(self._open()) as db, db:
            db.execute("UPDATE test_runs SET state = ? WHERE id = ?", [state, run_id])

    def add(self, run_id, test, answer, seconds, problems, leaked, restricted):
        sources = [{key: s[key] for key in ("number", "name", "section", "version", "date")} for s in answer.sources]
        with closing(self._open()) as db, db:
            db.execute("INSERT INTO test_answers VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, NULL, NULL)", [
                run_id, test["id"], test["who"], test["type"], as_asked(test), test["expected"], test["source"],
                answer.text, json.dumps(sources), seconds, "Fail" if problems else "Pass", json.dumps(problems),
                bool(leaked), json.dumps(restricted)])

    def all(self):
        """Every run, the newest first."""
        with closing(self._open()) as db:
            return [dict(row) for row in db.execute("SELECT * FROM test_runs ORDER BY id DESC")]

    def answers(self, run_id):
        with closing(self._open()) as db:
            rows = db.execute("SELECT * FROM test_answers WHERE run_id = ? ORDER BY rowid", [run_id])
            return [{**row, **{key: json.loads(row[key]) for key in ("sources", "problems", "restricted")}}
                    for row in map(dict, rows)]

    def mark(self, run_id, question_id, mark, reason, name):
        with closing(self._open()) as db, db:
            db.execute("UPDATE test_answers SET mark = ?, reason = ?, marked_by = ? WHERE run_id = ? AND question_id = ?",
                       [mark, reason, name, run_id, question_id])

    def checks(self, run_id):
        """The results of the fixed checks that were filled in for this run."""
        with closing(self._open()) as db:
            return {row["check_id"]: dict(row) for row in db.execute("SELECT * FROM test_checks WHERE run_id = ?", [run_id])}

    def save_check(self, run_id, check_id, result, note):
        with closing(self._open()) as db, db:
            db.execute("INSERT OR REPLACE INTO test_checks VALUES (?, ?, ?, ?)", [run_id, check_id, result, note])


def ask_all(runs, run_id, questions, lib, staff, ai, stopping=lambda: False, one_question=nullcontext(),
            not_available=lambda: None):
    """Asks each question as the named account, with the access that this account has now.

    Between two questions, a person who is waiting on the Ask page gets a turn.
    """
    state = STOPPED
    try:
        for test in questions:
            if stopping():
                return
            account = staff.get(test["who"])
            if not account:
                runs.add(run_id, test, answering.Answer(CLOSED, []), 0, [CLOSED], [], checking.restricted_numbers(
                    lib, test, answering.Answer(CLOSED, []), []))
                continue
            can_open, closed = lib.ready_for(account["team"])
            time.sleep(0.05)
            with one_question:
                start = time.time()
                answer = followup.ask(lib, test["question"], [test["first"]] if test.get("first") else [], can_open, closed, ai)
                seconds = time.time() - start
            leaked = checking.shown_from_closed(lib, as_asked(test), answer, can_open, closed)
            runs.add(run_id, test, answer, seconds, checking.problems(test, answer, leaked), leaked,
                     checking.restricted_numbers(lib, test, answer, leaked))
        state = DONE
    except OSError:  # said before the run is marked as ended, so that the page never shows an ended run without the reason
        not_available()
        raise
    finally:
        runs.end(run_id, state)
