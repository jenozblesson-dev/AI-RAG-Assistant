"""One question box: the app decides if the company documents or Gemma's general knowledge gives the answer."""
import html
import re
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

import helpers
from fastapi.testclient import TestClient

from app import accounts, library, main, record

LABEL = "Not from company documents. Check this answer before you use it."
PHONE = "How fast do we answer a phone call?"
EMAIL = "Write a short email to move a meeting"
MAYBE = "What is blockchain?"
NOT_FOUND = "I can't find this"
SCORES = {PHONE: 15, EMAIL: -15, MAYBE: -4, "Tell me a joke": -15, "Make it shorter": -2}  # above 3: documents, below -7: general, between: unsure


class OneBox(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.now, self.searched = 1_000_000.0, []

        def embed(texts):
            self.searched += texts
            return [[0.6, 0.8] for _ in texts]
        self.library = library.Library(Path(folder.name), embed)
        self.library.add("15 Service standards.xlsx", (helpers.LIBRARY / "15 Service standards.xlsx").read_bytes())
        self.library.finish_reading()
        self.accounts = accounts.Accounts(self.library.database, clock=lambda: self.now)
        self.work, self.general, self.earlier = [], [], []
        self.found, self.reply = True, "Hello,\n\nCan we **meet** tomorrow?"

        def model(messages, start):
            self.work.append(messages[1]["content"])
            return "You answer within 60 seconds [1]." if self.found else "NOT FOUND"

        def general(messages):
            self.general.append(messages)
            return self.reply

        def full_question(question, earlier, only_a_part):
            self.earlier.append(list(earlier))
            return question
        self.ai = helpers.FakeGemma(model, general=general, full_question=full_question,
                                    about_company=lambda question: SCORES.get(question, 15))
        self.app = main.create_app(self.library, self.accounts, ai=self.ai, clock=lambda: self.now)
        self.passwords = dict(helpers.passwords_on(TestClient(self.app).post("/set-up").text))
        self.searched.clear()

    def client(self, name=None):
        client = TestClient(self.app)
        if name:
            client.post("/sign-in", data={"name": name, "password": self.passwords[name]})
        return client

    def ask(self, client, question, conversation="", **more):
        return html.unescape(client.post("/ask", data={"question": question, "conversation": conversation, **more}).text)

    def entries(self):
        return record.Record(self.library.database, lambda: self.now).entries()

    def conversation(self, page):
        return re.search(r'id="conversation" name="conversation" value="([^"]*)"', page).group(1)

    def test_there_is_one_box_without_a_switch_and_a_general_example(self):
        for client in (self.client(), self.client("service")):
            page = html.unescape(client.get("/ask").text)
            self.assertNotIn('type="radio" name="mode"', page)
            self.assertIn(EMAIL, page)

    def test_a_question_about_the_company_is_answered_from_the_documents(self):
        page = self.ask(self.client("service"), PHONE)
        self.assertIn("60 seconds", page)
        self.assertIn('id="panel"', page)
        self.assertNotIn(LABEL, page)
        self.assertEqual(self.general, [])

    def test_a_question_about_the_company_that_is_not_found_is_never_answered_in_general(self):
        self.found = False
        for client in (self.client(), self.client("service")):
            page = self.ask(client, PHONE)
            self.assertIn(NOT_FOUND, page)
            self.assertNotIn(LABEL, page)
        self.assertEqual(self.general, [])

    def test_a_general_question_has_the_label_and_no_source_and_nothing_is_searched(self):
        for client in (self.client(), self.client("service")):
            page = self.ask(client, EMAIL)
            self.assertIn("Can we meet tomorrow?", page)
            self.assertIn(LABEL, page)
            self.assertNotIn('id="panel"', page)
        self.assertEqual((self.searched, self.work), ([], []))

    def test_when_the_app_is_not_sure_the_documents_come_first(self):
        page = self.ask(self.client("service"), MAYBE)
        self.assertIn("60 seconds", page)
        self.assertNotIn(LABEL, page)
        self.assertEqual(self.general, [])

    def test_a_question_that_names_a_client_type_or_a_product_is_looked_up_first(self):
        client = self.client("service")
        for question in ("Can a charity open an account?", "Do trusts pay more?", "Is my ISA safe?"):
            SCORES[question] = -15
            self.assertIn("60 seconds", self.ask(client, question))
        self.found = False
        for question in ("Can a charity open an account?", "Do trusts pay more?"):
            self.assertIn(NOT_FOUND, self.ask(client, question))
        self.assertEqual(self.general, [])
        for task in ("Write a polite reply to an angry client", "Please explain what a pension is", "What is a pension?",
                     "What is the difference between a trust and a company?"):
            SCORES[task] = -15
            self.assertIn(LABEL, self.ask(client, task))

    def test_when_the_app_is_not_sure_and_nothing_is_found_gemma_answers_with_the_label(self):
        self.found = False
        for client in (self.client(), self.client("service")):
            page = self.ask(client, MAYBE)
            self.assertIn(LABEL, page)
            self.assertNotIn(NOT_FOUND, page)
        self.assertIn("NOT FOUND", self.general[0][0]["content"])
        self.assertEqual([entry["general"] for entry in self.entries()], [1, 1])

    def test_when_the_app_is_not_sure_a_restricted_document_does_not_stop_a_general_answer(self):
        restricted = "The answer is in a restricted document that you cannot open. Please ask your manager."
        SCORES["What is blockchain?"] = -5
        with mock.patch.object(main.followup, "ask", lambda *_: main.answering.Answer(main.answering.RESTRICTED, [])):
            self.assertIn(LABEL, self.ask(self.client("service"), "What is blockchain?"))
            self.assertIn(restricted, self.ask(self.client("service"), PHONE))
            self.reply = "NOT FOUND"
            self.assertIn(restricted, self.ask(self.client("service"), "What is blockchain?"))

    def test_when_gemma_then_sees_that_it_is_about_the_company_the_answer_stays_not_found(self):
        self.found, self.reply = False, "NOT FOUND."
        for client in (self.client(), self.client("service")):
            page = self.ask(client, MAYBE)
            self.assertIn(NOT_FOUND, page)
            self.assertNotIn(LABEL, page)
        self.assertEqual([entry["general"] for entry in self.entries()], [0, 0])

    def test_a_general_answer_can_be_asked_again_in_the_documents(self):
        client = self.client("service")
        page = self.ask(client, EMAIL)
        self.assertIn("Search the company documents instead", page)
        self.found = False
        page = self.ask(client, EMAIL, documents="1")
        self.assertIn(NOT_FOUND, page)
        self.assertEqual(len(self.general), 1)

    def test_no_company_text_reaches_a_general_answer(self):
        client = self.client("service")
        page = self.ask(client, PHONE)
        self.ask(client, "Tell me a joke", self.conversation(page))
        self.found = False
        self.ask(client, MAYBE, self.conversation(page))
        sent = str(self.general)
        self.assertEqual(len(self.general), 2)
        for company in ("60 seconds", "Service standards", "85%", PHONE):
            self.assertNotIn(company, sent)

    def test_a_short_follow_up_stays_on_the_side_of_the_question_before_it(self):
        client = self.client()
        page = self.ask(client, EMAIL)
        self.ask(client, "Make it shorter", self.conversation(page))
        self.assertEqual([(m["role"], "tomorrow" in m["content"]) for m in self.general[-1][1:]],
                         [("user", False), ("assistant", True), ("user", False)])
        self.assertEqual(self.work, [])
        page = self.ask(client, PHONE)
        SCORES["And what about it?"] = -15
        self.ask(client, "And what about it?", self.conversation(page))
        self.assertEqual((len(self.general), self.earlier), (2, [[PHONE]]))

    def test_a_long_follow_up_to_a_company_question_looks_in_the_documents_first(self):
        client = self.client("service")
        page = self.ask(client, PHONE)
        question = "And if they call again on the next day, how long can they wait then?"
        SCORES[question] = -15
        self.assertIn("60 seconds", self.ask(client, question, self.conversation(page)))
        self.assertEqual(self.general, [])

    def test_a_follow_up_without_a_question_before_it_is_not_answered(self):
        self.assertIn("Please type the full question.", self.ask(self.client(), "Make it shorter"))
        self.assertEqual(self.general, [])

    def test_an_earlier_general_question_is_marked_and_opens_with_its_label(self):
        client = self.client("service")
        self.ask(client, EMAIL)
        self.assertRegex(client.get("/ask").text, r'class="old" href="[^"]+">' + EMAIL + "<small>General</small></a>")
        self.assertIn(LABEL, client.get(f"/ask?earlier={self.entries()[0]['id']}").text)

    def test_the_record_of_the_admin_marks_general_questions(self):
        self.ask(self.client(), EMAIL)
        self.ask(self.client("service"), PHONE)
        self.assertEqual([entry["general"] for entry in self.entries()], [0, 1])
        page = html.unescape(self.client("admin").get("/admin/questions?result=General").text)
        self.assertIn(EMAIL, page)
        self.assertIn("1 of 2 questions", page)

    def test_when_the_model_does_not_run_the_message_is_shown_without_the_label(self):
        def stopped(messages):
            raise OSError
        self.ai.general = stopped
        with self.assertLogs(level="ERROR"):
            page = self.ask(self.client(), EMAIL)
        self.assertIn(main.NOT_AVAILABLE, page)
        self.assertNotIn(LABEL, page)

    def test_the_logo_opens_the_homepage_on_every_page(self):
        admin = self.client("admin")
        for client, address in ((self.client(), "/ask"), (self.client(), "/sign-in"), (admin, "/ask"), (admin, "/admin"), (admin, "/admin/tests")):
            self.assertRegex(client.get(address).text, r'<a class="(brand|top)" href="/ask"[^>]*>(<span class="logo">|<svg)')


class OlderRecord(unittest.TestCase):
    def test_the_questions_saved_before_the_switch_are_kept_as_work(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            database = Path(folder) / "library.db"
            with closing(sqlite3.connect(database)) as db, db:
                db.execute("""CREATE TABLE questions (id INTEGER PRIMARY KEY AUTOINCREMENT, asked REAL, name TEXT,
                    question TEXT, answer TEXT, sources TEXT, seconds REAL, restricted INTEGER)""")
                db.execute("INSERT INTO questions VALUES (1, 1000, 'service', 'Old', 'Answer', '[]', 1, 0)")
            for _ in range(2):  # the second start finds the column that the first one added
                entry, = record.Record(database, lambda: 1001).entries()
            self.assertEqual((entry["question"], entry["general"]), ("Old", 0))


if __name__ == "__main__":
    unittest.main()
