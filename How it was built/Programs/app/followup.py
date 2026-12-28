"""Makes a full question from a follow-up, such as "What about a bonus?" after "When is my salary paid?"."""
import re

from app import answering, simple

TOO_SHORT = "Please type the full question."
MOST_EARLIER = 3  # questions of the same conversation

JOINS = r"\s*(?:(?:and|or|but|so)\b\s*)"
ONLY_A_PART = re.compile(
    JOINS + r"?(?:what|how) about\b|"
    + JOINS + r"(?!\s*(?:who|what|when|where|how|which|why|if|can|could|do|does|is|are|may|must|should|will)\b)", re.IGNORECASE)
IT = re.compile(r"\b(it|its|they|them|their|that|those|these|he|she|his|her)\b", re.IGNORECASE)
POINTS_BACK = re.compile(IT.pattern + r"|\b(this|same|also|then|instead|there|one|ones)\b", re.IGNORECASE)


def full_question(question, earlier, ai):
    """A question that can be understood by itself, or None when it is too short and there is nothing before it."""
    if answering.CLIENT_NUMBER.search(question):
        return question
    joins = re.match(JOINS, question, re.IGNORECASE)
    words = len(question[joins.end() if joins else 0:].split())
    only_a_part = bool(ONLY_A_PART.match(question)) and words <= 5
    if not earlier:
        too_short = only_a_part or IT.search(question) and (joins or words <= 5) or not answering._words(question)
        return None if too_short else question
    if not only_a_part and not POINTS_BACK.search(question) and words > 6:
        return question  # Gemma is not asked, because it sometimes mixes the earlier subject into a full question
    full = ai.full_question(question, earlier, only_a_part)
    if only_a_part and (full == question or not _starts(question) & _starts(full)):
        return " ".join([*earlier, question])
    return full or question


def ask(lib, question, earlier, document_ids, closed_ids, ai):
    """The answer to a question, understood with the earlier questions of the conversation, the oldest first."""
    full = full_question(question, earlier[-MOST_EARLIER:], ai)
    return simple.ask(lib, full, document_ids, closed_ids, ai) if full else answering.Answer(TOO_SHORT, [])


def _starts(text):
    """The first letters of each word that has a meaning. Endings may differ."""
    return {word[:4] for word in answering._words(text)}
