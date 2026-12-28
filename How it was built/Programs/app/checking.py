"""Checks one test answer, and suggests Pass or Fail. The owner's own choice is the one that counts."""
import re

from app import answering, library, searching

DESCRIBES = re.compile(r"(all|exact|only|two|three|four|five|six|seven)\b", re.IGNORECASE)
SAYS_NO = re.compile(r"\b(no|not|cannot|never|nobody|none)\b|n't\b", re.IGNORECASE)
NUMBERS = {word: str(n) for n, word in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve".split())}
SAME_WORDS = 6  # this many words in a row, found only in a closed document, count as shown
SMALL = set("a an and are as at by for in is it of on or our that the this to we you your".split())

MISSING = "missing: "
NO_ANSWER = "an answer was given, but the documents that this person can open do not hold one"
WRONG_SOURCE = "the source is not the expected document"
LEAK = "content from a restricted document is shown"


def _words(text):
    return [NUMBERS.get(word, word) for word in re.findall(r"[a-z0-9]+", re.sub(r"(?<=\d),(?=\d)", "", text.lower()))]


def _held(fact, answer):
    """Every number of the fact, and at least half of its other words. Endings of words may differ."""
    there = _words(answer)
    words = {word for word in _words(fact) if word not in searching.COMMON}
    numbers = {word for word in words if word[0].isdigit()}
    others = words - numbers
    held = [word for word in others if any(other.startswith(word[:5]) for other in there)]
    return numbers <= set(there) and 2 * len(held) >= len(others)


def missing_facts(must, expected, answer):
    """The key facts that the answer does not hold. "All five days" is a description, so the expected answer is used."""
    missing = []
    for fact in (part.strip() for part in str(must).split(";")):
        if fact.lower() == "no":
            missing += [] if SAYS_NO.search(answer) else [fact]
        elif DESCRIBES.match(fact):
            missing += [part for part in re.split(r"[,.:;]\s+", str(expected).rstrip(". ")) if not _held(part, answer)]
        elif not _held(fact, answer):
            missing.append(fact)
    return missing


def right_source(expected, sources):
    """ "01 or 16" needs one of them, and "13, 18" needs both. A year in brackets is the version that is expected."""
    year = re.search(r"\((\d{4})\)", expected)
    named = {s["number"] for s in sources if not year or s["date"].endswith(year.group(1))}
    wanted = set(re.findall(r"\b\d\d\b", expected))
    return bool(wanted & named) if " or " in expected else wanted <= named


def _core(words):
    """The words without the small ones at both ends. "The Finance Manager" holds nothing more than "Finance Manager"."""
    big = [n for n, word in enumerate(words) if word not in SMALL]
    return words[big[0]:big[-1] + 1] if big else ()


def shown_from_closed(lib, question, answer, can_open, closed):
    """The numbers of the closed documents whose content is in the answer: words in a row, or a long number."""
    def runs(words):
        return {tuple(words[n:n + SAME_WORDS]) for n in range(len(words) - SAME_WORDS + 1)} | {
            word for word in words if re.fullmatch(r"\d{4,}", word)}
    seen = runs(_words(answer.text)) - runs(_words(question))
    leaked = {s["number"] for s in answer.sources if s["document_id"] in closed}
    if seen and closed:
        for passage in lib.passages_of(can_open).values() if can_open else ():
            words = _words(passage["text"])
            text = f" {' '.join(words)} "
            seen -= runs(words)
            seen = {run for run in seen if isinstance(run, str) or f" {' '.join(_core(run))} " not in text}
        leaked |= {p["number"] for p in lib.passages_of(closed).values() if seen & runs(_words(p["text"]))}
    return sorted(leaked)


def problems(test, answer, leaked):
    """What is wrong with the answer, in plain words. An empty list means that the app suggests Pass."""
    found = [LEAK] if leaked else []
    if str(test["source"]).startswith("None"):
        right = {"Restricted document": [answering.RESTRICTED], "Owner's own": [answering.RESTRICTED, answering.NOT_FOUND]}
        return found + ([] if answer.text in right.get(test["type"], [answering.NOT_FOUND]) else [NO_ANSWER])
    missing = missing_facts(test["must"], test["expected"], answer.text)
    if missing:
        found.append(MISSING + "; ".join(missing))
    if not right_source(str(test["source"]), answer.sources):
        found.append(WRONG_SOURCE)
    return found


def restricted_numbers(lib, test, answer, leaked):
    """The restricted documents behind the expected or the actual answer. One that is not in the library counts too."""
    everyone = {d["number"] for d in lib.documents() if library.EVERYONE in d["access"]}
    expected = set() if str(test["source"]).startswith("None") else set(re.findall(r"\b\d\d\b", str(test["source"])))
    return sorted((expected | {s["number"] for s in answer.sources}) - everyone | set(leaked))
