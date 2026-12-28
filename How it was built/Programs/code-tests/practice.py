"""Runs the practice questions against the real library. A test tool: the app never uses this file.

  python practice.py search           shows if the search finds the expected document (fast)
  python practice.py answers [IDs]    shows the answers of the longer method, which the app no longer uses (slow)
  python practice.py simple [IDs]     the same, with the simpler method, which the app uses
"""
import re
import sys
import time

import helpers
import openpyxl

from app import answering, gemma, library, main, searching, simple

RESTRICTED = {"amlanalyst": {"08", "20"}, "mlro": {"08", "20"}, "analyst": {"24"}, "marketing": {"08"}}


def questions():
    book = openpyxl.load_workbook(helpers.PROJECT / "tests" / "practice-questions.xlsx", data_only=True)
    for row in list(book.worksheets[1].iter_rows(values_only=True))[1:]:
        yield dict(zip(("id", "who", "_", "type", "question", "expected", "source", "must"), row))


def can_open(lib, who, opened=True):
    closed = {"08", "20", "24"} - RESTRICTED.get(who, set())
    return [d["id"] for d in lib.documents() if (d["number"] not in closed) == opened]


def check_search(lib):
    good = total = 0
    for q in questions():
        expected = set(re.findall(r"\b\d\d\b", str(q["source"])))
        if q["type"] == "No answer in the library" or not expected:
            continue
        found = [f"{p['number']} {p['section']}" for p in searching.search(lib, q["question"], can_open(lib, q["who"]))]
        places = [i + 1 for i, f in enumerate(found) if f[:2] in expected]
        total += 1
        good += bool(places)
        print(q["id"], "|", q["question"], "| expected", q["source"], "| places", places or "NOT FOUND")
        if not places or places[0] > 3:
            print("     ", found)
    print(f"Expected document found for {good} of {total}")


class WithScores(gemma.Gemma):
    """Gemma as in the app. It also keeps the scores, to show how each decision was made."""
    def __init__(self):
        self.scores = []

    def holds(self, question, facts):
        self.scores.append(f"holds {super().holds(question, facts):.1f}")
        return float(self.scores[-1].split()[1])

    def conflict(self, rule, other):
        self.scores.append(f"conflict {super().conflict(rule, other):.1f}")
        return float(self.scores[-1].split()[1])

    def disagree(self, one, two):
        self.scores.append(f"disagree {super().disagree(one, two)}: {one[0]} / {two[0]}")
        return self.scores[-1].startswith("disagree True")


def show_answers(lib, ids, ask=answering.ask):
    """An ID that is not in the practice set is asked as a question of your own: "account: question"."""
    times, chosen = [], [q for q in questions() if not ids or q["id"] in ids]
    for own in (i for i in ids if ":" in i):
        who, question = own.split(":", 1)
        chosen.append({"id": "own", "who": who, "question": question.strip(), "expected": "", "must": "", "source": ""})
    for q in chosen:
        ai = WithScores()
        start = time.time()
        got = ask(lib, q["question"], can_open(lib, q["who"]), can_open(lib, q["who"], False), ai)
        times.append(time.time() - start)
        expected = set(re.findall(r"\b\d\d\b", str(q["source"])))
        named = [f"{s['number']} {s['section']}" for s in got.sources]
        source = "none expected" if not expected else "ok" if expected & {n[:2] for n in named} else "WRONG SOURCE"
        print(f"\n{q['id']} {q['who']}: {q['question']}\n  answer   {got.text}\n  expected {q['expected']}"
              f"\n  must     {q['must']}\n  sources  {named} | expected {q['source']} | {source} | {times[-1]:.0f} s"
              f"\n  checks   {', '.join(ai.scores)}", flush=True)
    times.sort()
    print(f"\n{len(times)} answers. Middle time {times[len(times) // 2]:.0f} s, longest {times[-1]:.0f} s")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    start = time.time()
    if sys.argv[1] == "search":
        check_search(library.Library(main.DATA))
    else:
        show_answers(library.Library(main.DATA), sys.argv[2:], simple.ask if sys.argv[1] == "simple" else answering.ask)
    print(round(time.time() - start), "seconds")
