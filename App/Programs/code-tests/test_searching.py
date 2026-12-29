import tempfile
import unittest
from pathlib import Path

import helpers

from app import library, searching

SOME_FILES = ("07 Fees and charges.xlsx", "11 Withdrawals procedure.docx", "15 Service standards.xlsx",
              "20 Reporting suspicious activity.docx", "21 How we run change.pptx",
              "22 Client portal requirements.docx")


class Search(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.addClassCleanup(folder.cleanup)
        cls.library = library.Library(Path(folder.name))
        for name in SOME_FILES:
            cls.library.add(name, (helpers.LIBRARY / name).read_bytes())
        cls.library.finish_reading()
        cls.ids = {d["number"]: d["id"] for d in cls.library.documents()}

    def found(self, question, *numbers):
        numbers = numbers or self.ids
        got = searching.search(self.library, question, [self.ids[n] for n in numbers])
        return [(p["number"], p["section"]) for p in got]

    def test_finds_by_meaning_when_the_words_are_different(self):
        question, wanted = "When does the customer receive the money they took out?", ("11", "How long it takes")
        passages = self.library.passages_of(self.ids.values())
        by_words = [(passages[k]["number"], passages[k]["section"]) for k in searching._by_words(question, passages)]
        self.assertNotIn(wanted, by_words)
        self.assertIn(wanted, self.found(question))

    def test_finds_an_exact_code(self):
        self.assertEqual(self.found("CP-10")[0], ("22", "What it must do"))

    def test_only_looks_in_the_documents_it_is_given(self):
        question = "What are the steps after an internal report about suspicious activity?"
        self.assertIn("20", [n for n, _ in self.found(question)])
        without = self.found(question, "07", "11", "15", "21", "22")
        self.assertTrue(without)
        self.assertNotIn("20", [n for n, _ in without])

    def test_a_short_excel_sheet_is_given_as_a_whole(self):
        got = searching.search(self.library, "How much are paper statements and a same-day payment?", [self.ids["07"]])
        rows = [p for p in got if p["section"] == "Other charges"]
        sheet = [p for p in self.library.passages(self.ids["07"]) if p["section"] == "Other charges"]
        self.assertEqual(len(rows), len(sheet))

    def test_no_documents_and_odd_questions_do_not_break_it(self):
        self.assertEqual(searching.search(self.library, "How long does it take?", []), [])
        for odd in ('"', "???", "a AND (b", "NOT", "*"):
            with self.subTest(odd):
                self.assertIsInstance(self.found(odd), list)


if __name__ == "__main__":
    unittest.main()
