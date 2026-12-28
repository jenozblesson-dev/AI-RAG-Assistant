"""The company library: which files it holds, and their passages.

SQLite keeps the list of files. Chroma keeps the passages, ready for searching by meaning.
"""
import hashlib
import json
import math
import re
import sqlite3
import urllib.request
from contextlib import closing
from datetime import datetime
from pathlib import Path

import chromadb

from app import reading

ALREADY_THERE = "This file is already in the library."
TOO_BIG = "This file is larger than 20 MB."
EVERYONE = "Everyone"  # everyone on the staff
GUEST = "Not signed in"  # a person who has not signed in. A document is open to them only when the Admin chooses it
LARGEST_FILE = 20 * 1024 * 1024

SEARCH_MODEL = "qwen3-embedding:0.6b"
# This model expects a short instruction before a question, and nothing before a passage
ASKING = "Instruct: Given a question from a member of staff, find the passages in company documents that answer it\nQuery:"
OLLAMA = "http://127.0.0.1:11434"


def ollama(action, body):
    """Sends a request to Ollama on this laptop. It never goes to the internet."""
    request = urllib.request.Request(
        f"{OLLAMA}/api/{action}", headers={"Content-Type": "application/json"}, data=json.dumps(body).encode())
    no_proxy = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with no_proxy.open(request, timeout=300) as answer:
        return json.load(answer)


def ollama_is_running():
    try:
        urllib.request.build_opener(urllib.request.ProxyHandler({})).open(f"{OLLAMA}/api/version", timeout=1).close()
        return True
    except OSError:
        return False


def ollama_embed(texts):
    """Turns texts into lists of numbers that can be compared by meaning.

    It runs on the main processor (num_gpu 0), so that all of Gemma fits on the graphics card.
    """
    return ollama("embed", {"model": SEARCH_MODEL, "input": texts, "truncate": False,
                            "options": {"num_gpu": 0}})["embeddings"]


def can_open(document, team):
    return team in document["access"] or team != GUEST and EVERYONE in document["access"]


def date_of(document):
    try:
        return datetime.strptime(document["date"], "%d %B %Y")
    except ValueError:
        return datetime.min


def older_versions(documents):
    """Documents with the same number are versions of one document. Gives {id of an older one: id of the newest}."""
    older, newest = {}, {}
    for doc in sorted((d for d in documents if d["number"] != "Not given"), key=date_of, reverse=True):
        if newest.setdefault(doc["number"], doc["id"]) != doc["id"]:
            older[doc["id"]] = newest[doc["number"]]
    return older


class Library:
    def __init__(self, folder, embed=ollama_embed):
        self.files = Path(folder) / "files"
        self.files.mkdir(parents=True, exist_ok=True)
        self.database = Path(folder) / "library.db"
        self.embed = embed
        with closing(self._open()) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS documents (
                id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, type TEXT, number TEXT, version TEXT,
                date TEXT, owner TEXT, status TEXT, passages INTEGER, fingerprint TEXT UNIQUE)""")
            if "access" not in [column["name"] for column in db.execute("PRAGMA table_info(documents)")]:
                db.execute("ALTER TABLE documents ADD COLUMN access TEXT")  # empty until somebody chooses
            db.execute("CREATE TABLE IF NOT EXISTS done (what TEXT PRIMARY KEY)")
        chroma = chromadb.PersistentClient(
            str(Path(folder) / "passages"), chromadb.Settings(anonymized_telemetry=False))
        name = "passages-" + re.sub(r"[^a-zA-Z0-9]+", "-", SEARCH_MODEL)
        # Each search model has its own numbers, so after a change of model every file has to be read again
        for old in [c.name for c in chroma.list_collections() if c.name != name]:
            chroma.delete_collection(old)
            with closing(self._open()) as db, db:
                db.execute("UPDATE documents SET status = 'Being read'")
        self._passages = chroma.get_or_create_collection(
            name, embedding_function=None, metadata={"hnsw:space": "cosine"})

    def _open(self):
        db = sqlite3.connect(self.database)
        db.row_factory = sqlite3.Row
        return db

    def documents(self):
        with closing(self._open()) as db:
            return [{**dict(row), "access": json.loads(row["access"] or "[]")}
                    for row in db.execute("SELECT * FROM documents ORDER BY name")]

    def ready_for(self, team):
        """The ids of the documents that a team can open, and of the closed ones.

        A document without any access chosen is in neither list, so it is not used and not mentioned.
        """
        ready = [d for d in self.documents() if d["status"] == "Ready" and d["access"]]
        return [d["id"] for d in ready if can_open(d, team)], [d["id"] for d in ready if not can_open(d, team)]

    def first_time(self, what):
        """True only the first time that this is asked, also after the app was started again."""
        with closing(self._open()) as db, db:
            return db.execute("INSERT OR IGNORE INTO done VALUES (?)", [what]).rowcount == 1

    def set_access(self, document_id, teams):
        """Who can open a document: a list of teams, or [EVERYONE]. With an empty list nobody can."""
        with closing(self._open()) as db, db:
            db.execute("UPDATE documents SET access = ? WHERE id = ?", [json.dumps(teams), document_id])

    def remove(self, document_id):
        """The row goes first, so the document is out of use at once, whatever happens to the rest."""
        file = next((self.file(d) for d in self.documents() if d["id"] == document_id), None)
        with closing(self._open()) as db, db:
            db.execute("DELETE FROM documents WHERE id = ?", [document_id])
        self._passages.delete(where={"document_id": document_id})
        if file:
            file.unlink(missing_ok=True)

    def add(self, name, data):
        """Checks the file and adds it as "Being read". Raises reading.Refused if it cannot be used."""
        if len(data) > LARGEST_FILE:
            raise reading.Refused(TOO_BIG)
        got = reading.read(name, data)
        path = Path(name)
        fields = [got.details.get(f) or "Not given" for f in ("number", "version", "date", "owner")]
        try:
            with closing(self._open()) as db, db:
                new = db.execute(
                    "INSERT INTO documents (name, type, number, version, date, owner, status, passages, fingerprint)"
                    " VALUES (?, ?, ?, ?, ?, ?, 'Being read', ?, ?)",
                    [path.stem, path.suffix.lower()[1:], *fields, len(got.passages),
                     hashlib.sha256(data).hexdigest()]).lastrowid
                self.file({"id": new, "type": path.suffix.lower()[1:]}).write_bytes(data)
        except sqlite3.IntegrityError as error:
            raise reading.Refused(ALREADY_THERE) from error

    def file(self, document):
        return self.files / f"{document['id']}.{document['type']}"

    def finish_reading(self):
        """Stores the passages of each file that is "Being read", then sets it to "Ready"."""
        for doc in [d for d in self.documents() if d["status"] == "Being read"]:
            file = self.file(doc)
            passages = reading.read(file.name, file.read_bytes()).passages
            numbers = self.embed([f"{doc['name']}. {p.section}. {p.text}" for p in passages])
            self._passages.upsert(
                ids=[f"{doc['id']}-{i}" for i in range(len(passages))],
                embeddings=numbers,
                documents=[p.text for p in passages],
                metadatas=[{"document_id": doc["id"], "place": i, "section": p.section, "number": doc["number"],
                            "version": doc["version"], "date": doc["date"]} for i, p in enumerate(passages)])
            with closing(self._open()) as db, db:
                db.execute("UPDATE documents SET status = 'Ready' WHERE id = ?", [doc["id"]])

    def passages(self, document_id):
        return sorted(self.passages_of([document_id]).values(), key=lambda row: row["place"])

    def passages_of(self, document_ids):
        """The passages of these documents, by key, each with the details needed to name it as a source."""
        names = {d["id"]: d["name"] for d in self.documents()}
        found = self._passages.get(where={"document_id": {"$in": list(document_ids)}})
        return {key: {**meta, "name": names[meta["document_id"]], "text": text}
                for key, meta, text in zip(found["ids"], found["metadatas"], found["documents"])}

    def closest(self, question, document_ids, how_many):
        """The keys of the passages closest in meaning to the question, best first."""
        found = self._passages.query(
            query_embeddings=self.embed([ASKING + question]), n_results=how_many,
            where={"document_id": {"$in": list(document_ids)}}, include=[])
        return found["ids"][0]

    def nearness(self, question, document_ids):
        """How close the closest passage is to the question in meaning: a number, never the text.

        This compares every passage, because the normal search is approximate and can miss the closest one.
        """
        if not document_ids:
            return -1
        passages = self._passages.get(where={"document_id": {"$in": list(document_ids)}}, include=["embeddings"])
        asked = self.embed([ASKING + question])[0]
        return max((_cosine(asked, passage) for passage in passages["embeddings"]), default=-1)


def _cosine(one, two):
    return sum(a * b for a, b in zip(one, two)) / (math.hypot(*one) * math.hypot(*two))
