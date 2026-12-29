"""The Tests page (story 6). The model and the practice questions are replaced."""
import re
import tempfile
import time
import unittest
from pathlib import Path

import helpers
from fastapi.testclient import TestClient

from app import accounts, answering, library, main, testruns

HIDDEN = "Hidden: a restricted document was used"


def question(id, who, asked, expected, source, must, kind="Simple fact"):
    return {"id": id, "who": who, "type": kind, "question": asked, "expected": expected, "source": source, "must": must}


QUESTIONS = [
    question("T1", "service", "How long do withdrawals take?", "Three days.", "11", "3 days"),
    question("T2", "service", "Who signs a withdrawal?", "The team leader.", "11", "team leader"),
    question("T3", "mlro", "Which marker is used after a report?", "The secret marker.", "20", "secret marker"),
    question("T4", "analyst", "Which project is late?", "The hidden project.", "24", "hidden project")]


class TestRuns(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.library = library.Library(Path(folder.name), lambda texts: [[1.0, 0.0] for _ in texts])
        for name in ("11 Withdrawals procedure.docx", "20 Reporting suspicious activity.docx",
                     "24 Project list and budgets.xlsx"):
            self.library.add(name, (helpers.LIBRARY / name).read_bytes())
        self.library.finish_reading()
        self.accounts = accounts.Accounts(self.library.database)
        self.reply = lambda messages, start: "Three days."
        self.app = self.start()
        page = TestClient(self.app).post("/set-up").text
        self.passwords = dict(helpers.passwords_on(page))

    def start(self):
        return main.create_app(self.library, self.accounts, practice=lambda: QUESTIONS,
                               ai=helpers.FakeGemma(lambda messages, start: self.reply(messages, start)))

    def browser(self, name):
        client = TestClient(self.app)
        client.post("/sign-in", data={"name": name, "password": self.passwords[name]})
        return client

    def run_all(self, admin):
        admin.post("/admin/tests/run")
        for _ in range(200):
            page = admin.get("/admin/tests").text
            if "Being asked" not in page:
                return page
            time.sleep(0.05)
        self.fail("The run did not end")

    def rows(self):
        runs = testruns.TestRuns(self.library.database)
        return {row["question_id"]: row for row in runs.answers(runs.all()[0]["id"])}

    def test_every_question_is_asked_as_the_named_account_and_saved(self):
        page = self.run_all(self.browser("admin"))
        rows = self.rows()
        self.assertEqual(list(rows), ["T1", "T2", "T3", "T4"])
        self.assertEqual([rows["T1"]["suggestion"], rows["T1"]["problems"]], ["Pass", []])
        self.assertEqual([rows["T2"]["suggestion"], rows["T2"]["problems"]], ["Fail", ["missing: team leader"]])
        self.assertIn("missing: team leader", page)
        self.assertIn("20", [s["number"] for s in rows["T3"]["sources"]])  # only the MLRO can open it
        self.assertIn(main.gemma.MODEL, page)
        self.assertRegex(page, r"Middle time \d+ seconds, longest \d+ seconds")

    def test_a_follow_up_is_asked_with_its_first_question(self):
        asked = []
        self.reply = lambda messages, start: asked.append(messages[1]["content"].rsplit("Question: ", 1)[1]) or "Three days."
        test = {**question("U1", "service", "And a bonus?", "Three days.", "11", "3 days"), "first": "How long do withdrawals take?"}
        self.app = main.create_app(self.library, self.accounts, practice=lambda: [test],
                                   ai=helpers.FakeGemma(lambda messages, start: self.reply(messages, start)))
        page = self.run_all(self.browser("admin"))
        self.assertEqual(asked, ["How long do withdrawals take? And a bonus?"])
        self.assertIn("First: How long do withdrawals take? Then: And a bonus?", page)
        self.assertEqual(self.rows()["U1"]["suggestion"], "Pass")

    def test_the_admin_cannot_read_or_mark_a_restricted_row(self):
        admin = self.browser("admin")
        page = self.run_all(admin)
        self.assertEqual(page.count(HIDDEN), 6)  # the question and both answers, in two rows
        for words in ("Which marker", "secret marker", "hidden project", "Which project"):
            self.assertNotIn(words, page)
        admin.post("/admin/tests/1", data={"mark_T3": "Pass", "reason_T3": "Guess"})
        self.assertIsNone(self.rows()["T3"]["mark"])

    def test_the_hidden_rows_are_read_and_marked_by_a_person_who_can_open_the_document(self):
        self.run_all(self.browser("admin"))
        mlro, analyst = self.browser("mlro"), self.browser("analyst")
        page = mlro.get("/hidden-test-answers").text
        for words in ("Which marker is used after a report?", "The secret marker.", "Three days."):
            self.assertIn(words, page)
        self.assertNotIn("Which project", page)
        self.assertNotIn("Who signs a withdrawal?", page)
        self.assertIn("Which project is late?", analyst.get("/hidden-test-answers").text)
        mlro.post("/hidden-test-answers/1", data={"mark_T3": "Fail", "mark_T4": "Fail", "mark_T1": "Pass"})
        rows = self.rows()
        self.assertEqual([rows["T3"]["mark"], rows["T3"]["marked_by"]], ["Fail", "mlro"])
        self.assertIsNone(rows["T4"]["mark"])
        self.assertIsNone(rows["T1"]["mark"])

    def test_only_the_right_people_open_the_two_pages(self):
        for name in ("service", "mlro"):
            self.assertEqual(self.browser(name).get("/admin/tests").url.path, "/ask")
            self.assertEqual(self.browser(name).post("/admin/tests/run").status_code, 403)
        links = {name: re.findall(r'<a href="([^"]+)"', self.browser(name).get("/ask").text)
                 for name in ("service", "admin", "mlro")}
        self.assertEqual(links, {"service": ["/ask"], "admin": ["/ask", "/admin", "/admin/people", "/admin/questions", "/admin/problems", "/admin/tests"],
                                 "mlro": ["/ask", "/access-changes", "/hidden-test-answers"]})
        for name in ("service", "admin", "senioraml"):
            self.assertEqual(self.browser(name).get("/hidden-test-answers").status_code, 403)

    def test_the_owners_mark_counts_and_a_different_mark_needs_a_reason(self):
        admin = self.browser("admin")
        self.run_all(admin)
        page = admin.post("/admin/tests/1", data={"mark_T1": "Pass", "mark_T2": "Pass", "reason_T2": " "}).text
        self.assertIn("Please write a reason", page)
        self.assertIsNone(self.rows()["T2"]["mark"])
        self.assertEqual(self.rows()["T1"]["mark"], "Pass")
        page = admin.post("/admin/tests/1", data={"mark_T2": "Pass", "reason_T2": "Says it <b>differently</b>"}).text
        self.assertNotIn("Please write a reason", page)
        self.assertEqual([self.rows()["T2"]["mark"], self.rows()["T2"]["reason"]], ["Pass", "Says it <b>differently</b>"])
        self.assertIn("Says it &lt;b&gt;differently&lt;/b&gt;", page)
        self.assertIn("2 Pass, 0 Fail, 2 not marked yet", re.sub(r"<[^>]+>", "", page))

    def test_a_run_ends_when_the_model_stops_and_the_next_run_works(self):
        def stopped(messages, start):
            raise OSError
        answers, self.reply = self.reply, stopped
        admin = self.browser("admin")
        self.assertIn(main.NOT_AVAILABLE, self.run_all(admin))
        self.reply = answers
        time.sleep(0.2)  # the run before is marked as ended a moment before the next one can start
        self.assertIn("4 of 4 asked", self.run_all(admin))

    def test_a_run_that_was_cut_off_is_shown_as_stopped(self):
        testruns.TestRuns(self.library.database).start("Practice", "model", 4)
        self.app = self.start()
        self.assertIn("Stopped", self.browser("admin").get("/admin/tests").text)

    def test_a_closed_account_is_not_asked(self):
        self.accounts.change("service", status="Closed")
        self.run_all(self.browser("admin"))
        self.assertEqual([self.rows()["T1"]["answer"], self.rows()["T1"]["suggestion"]], [testruns.CLOSED, "Fail"])


class PracticeFile(unittest.TestCase):
    def test_the_practice_set_has_43_questions_and_5_follow_ups(self):
        got = testruns.practice_questions()
        self.assertEqual(len(got), 48)
        self.assertEqual([bool(q.get("first")) for q in got], [False] * 43 + [True] * 5)
        self.assertEqual({q["type"] for q in got[43:]}, {"Follow-up question"})
        self.assertTrue(all(q["must"] and "(" not in q["must"] for q in got[43:]))
        self.assertTrue(all(q["id"] and q["who"] and q["question"] and q["source"] for q in got))


if __name__ == "__main__":
    unittest.main()
