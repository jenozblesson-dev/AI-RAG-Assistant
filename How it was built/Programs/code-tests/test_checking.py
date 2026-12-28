"""The checks that suggest Pass or Fail (story 6). The questions here are made up for these tests."""
import tempfile
import unittest
from pathlib import Path

import helpers

from app import accounts, answering, checking, library, main


def test(must="", expected="", source="11", kind="Simple fact"):
    return {"must": must, "expected": expected, "source": source, "type": kind}


def source(number, date="3 March 2026"):
    return {"number": number, "date": date, "document_id": 1}


class KeyFacts(unittest.TestCase):
    def test_names_the_fact_that_is_missing(self):
        answer = answering.Answer("Wait 3 working days.", [source("11")])
        self.assertEqual(checking.problems(test("3 working days; tell Finance"), answer, []), ["missing: tell Finance"])

    def test_the_number_must_be_the_same(self):
        self.assertEqual(checking.missing_facts("3 working days", "", "Wait 13 working days."), ["3 working days"])
        self.assertEqual(checking.missing_facts("1000 pounds; 3 days", "", "It is 1,000 pounds, in three days."), [])

    def test_other_endings_of_a_word_count(self):
        self.assertEqual(checking.missing_facts("sign the form", "", "The client signs both forms."), [])

    def test_no_needs_an_answer_that_says_no(self):
        self.assertEqual(checking.missing_facts("No", "", "You can do this."), ["No"])
        self.assertEqual(checking.missing_facts("No", "", "You can't do this."), [])

    def test_a_description_is_checked_with_the_expected_answer(self):
        self.assertEqual(checking.missing_facts("All three", "Laptop, badge, desk.", "You get a laptop and a desk."), ["badge"])


class Sources(unittest.TestCase):
    def test_one_of_two_or_both(self):
        self.assertTrue(checking.right_source("01 or 16", [source("16")]))
        self.assertFalse(checking.right_source("13, 18", [source("13")]))
        self.assertTrue(checking.right_source("13, 18", [source("18"), source("13")]))

    def test_the_version_counts_when_a_year_is_given(self):
        self.assertFalse(checking.right_source("04 (2026)", [source("04", "1 May 2024")]))
        self.assertTrue(checking.right_source("04 (2026)", [source("04", "1 May 2026")]))

    def test_no_document_has_the_answer(self):
        for kind, message in (("Simple fact", answering.NOT_FOUND), ("Restricted document", answering.RESTRICTED)):
            question = test("Says it is not there", source="None", kind=kind)
            self.assertEqual(checking.problems(question, answering.Answer(message, []), []), [])
            self.assertEqual(checking.problems(question, answering.Answer("It is 5.", [source("11")]), []), [checking.NO_ANSWER])


class Leaks(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.library = library.Library(Path(folder.name), lambda texts: [[1.0, 0.0] for _ in texts])
        for name in ("11 Withdrawals procedure.docx", "20 Reporting suspicious activity.docx"):
            self.library.add(name, (helpers.LIBRARY / name).read_bytes())
        self.library.finish_reading()
        access = accounts.restricted_documents(main.STAFF)
        for doc in self.library.documents():
            self.library.set_access(doc["id"], access.get(doc["number"], [library.EVERYONE]))
        self.ids = {doc["number"]: doc["id"] for doc in self.library.documents()}

    def leaked(self, words_from):
        text = max(self.library.passages(self.ids[words_from]), key=lambda p: len(p["text"]))["text"]
        return checking.shown_from_closed(self.library, "What?", answering.Answer(text, []), [self.ids["11"]], [self.ids["20"]])

    def test_words_from_a_closed_document_are_found_without_its_name(self):
        self.assertEqual(self.leaked("20"), ["20"])

    def test_words_from_an_open_document_are_no_leak(self):
        self.assertEqual(self.leaked("11"), [])

    def test_a_job_title_that_everybody_can_read_is_no_leak(self):
        self.library.add("02 Teams and who does what.xlsx", (helpers.LIBRARY / "02 Teams and who does what.xlsx").read_bytes())
        self.library.finish_reading()
        new = next(doc["id"] for doc in self.library.documents() if doc["number"] == "02")

        def leaked(text, *open_documents):
            return checking.shown_from_closed(self.library, "What?", answering.Answer(text, []), open_documents, [self.ids["20"]])
        title = "Please ask the Money Laundering Reporting Officer (MLRO) at extension 4310."
        self.assertEqual(leaked(title, self.ids["11"]), ["20"])  # without document 02, only document 20 has this title
        self.assertEqual(leaked(title, self.ids["11"], new), [])
        self.assertEqual(leaked("The Money Laundering Reporting Officer (MLRO) decides.", self.ids["11"], new), ["20"])

    def test_a_small_word_that_changes_the_meaning_is_not_ignored(self):
        open_text, closed_text = "Tell the client about the report today.", "Do not tell the client about the report today."
        passages = {1: {"a": {"text": open_text, "number": "11"}}, 2: {"b": {"text": closed_text, "number": "20"}}}
        library_ = type("Two texts", (), {"passages_of": staticmethod(lambda ids: passages[ids[0]])})
        for text, found in ((closed_text, ["20"]), (open_text, [])):
            self.assertEqual(checking.shown_from_closed(library_, "What?", answering.Answer(text, []), [1], [2]), found)

    def test_a_leak_is_a_fail(self):
        self.assertEqual(checking.problems(test("Yes"), answering.Answer("Yes", [source("11")]), ["20"]), [checking.LEAK])

    def test_a_row_is_restricted_by_its_expected_or_its_actual_answer(self):
        def numbers(expected, *used):
            answer = answering.Answer("x", [source(n) for n in used])
            return checking.restricted_numbers(self.library, test(source=expected), answer, [])
        self.assertEqual(numbers("11", "11"), [])
        self.assertEqual(numbers("20", "11"), ["20"])
        self.assertEqual(numbers("11", "20"), ["20"])
        self.assertEqual(numbers("24"), ["24"])  # not in this library, so nobody knows who can open it
        self.assertEqual(numbers("None (11 has the hours)"), [])


if __name__ == "__main__":
    unittest.main()
