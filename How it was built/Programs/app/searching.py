"""Finds the passages that fit a question, by meaning and by exact words."""
import re
import sqlite3
from collections import defaultdict
from contextlib import closing

EACH_WAY = 20       # how many passages each way of searching may suggest
MOST_SECTIONS = 12  # how many sections, slides or Excel sheets go to the AI model
MOST_TEXT = 10000   # characters. More than this does not fit in what the model reads at once
SHORT_SHEET = 2500  # characters. A sheet up to this length is given as a whole

# Words that are in almost every question. They say nothing about its subject.
COMMON = set("""a about after all am an and any are as at be been before but by can could did do does doing for from
get give had has have he her here him his how i if in into is it its just may me must my no not of on or our she
should show so some tell that the their them then there these they this to up us was we were what when where which
who whom whose why will with would you your""".split())


def search(lib, question, document_ids):
    """Only looks in the documents it is given, so access is decided before the search."""
    if not document_ids:
        return []
    passages = lib.passages_of(document_ids)
    points = defaultdict(float)
    for ranking in (lib.closest(question, document_ids, EACH_WAY), _by_words(question, passages)):
        for place, key in enumerate(ranking):
            points[key] += 1 / (10 + place)  # a high place in one way counts as much as a middle place in both
    best = sorted(points, key=points.get, reverse=True)
    return _whole_sections([passages[key] for key in best], passages.values())


def _whole_sections(best, passages):
    """Keeps the best sections. A short Excel sheet comes whole, because its rows belong together."""
    sections = defaultdict(list)
    for p in passages:
        sections[p["document_id"], p["section"]].append(p)
    chosen, length = [], 0
    for section in list(dict.fromkeys((p["document_id"], p["section"]) for p in best))[:MOST_SECTIONS]:
        parts = sections[section]
        if sum(len(p["text"]) for p in parts) > SHORT_SHEET:
            parts = [p for p in best if p in parts]
        length += sum(len(p["text"]) for p in parts)
        if length > MOST_TEXT and chosen:
            break
        chosen += sorted(parts, key=lambda p: p["place"])
    return chosen


def share_of_words(lib, question, document_ids):
    """How many of the words in the question one passage holds, at most: 0.5 is half of them."""
    words, held = _words(question), defaultdict(int)
    if document_ids and words:
        with closing(_word_index(lib.passages_of(document_ids))) as db:
            for word in words:
                for key, in db.execute("SELECT key FROM p WHERE p MATCH ?", [f'"{word}"']):
                    held[key] += 1
    return max(held.values(), default=0) / max(len(words), 1)


def _words(question):
    return list(dict.fromkeys(w for w in re.findall(r"\w+(?:-\w+)*", question) if w.lower() not in COMMON))


def _word_index(passages):
    db = sqlite3.connect(":memory:")
    db.execute("CREATE VIRTUAL TABLE p USING fts5(key UNINDEXED, words, tokenize='porter')")
    db.executemany("INSERT INTO p VALUES (?, ?)",
                   [(key, f"{p['name']} {p['section']} {p['text']}") for key, p in passages.items()])
    return db


def _by_words(question, passages):
    words = _words(question)
    if not words:
        return []
    with closing(_word_index(passages)) as db:
        query = " OR ".join(f'"{word}"' for word in words)
        return [row[0] for row in db.execute(
            "SELECT key FROM p WHERE p MATCH ? ORDER BY rank LIMIT ?", [query, EACH_WAY])]
