"""What a person can do without signing in: ask about the open documents, and nothing more."""
import html
import re
import sqlite3
import tempfile
import unittest
from pathlib import Path

import helpers
from fastapi.testclient import TestClient

from app import accounts, library, main

NOT_OPEN = ("I can't find this in the documents that are open without signing in. "
            "Sign in to search all the documents your team can open.")
RESTRICTED = "The answer is in a restricted document that you cannot open. Please ask your manager."
TITLES = {"08": "New product launch plan", "11": "Withdrawals procedure", "15": "Service standards",
          "20": "Reporting suspicious activity"}
QUESTIONS = {"08": "When is the product launch?", "11": "How long does a withdrawal take?",
             "15": "How fast do we answer a phone call?", "20": "Which marker do we put on the account?"}


class NoSignIn(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.now = 1_000_000.0
        # Texts about a marker are close to each other in meaning. All other texts are the same distance away.
        self.embed = lambda texts: [[1.0, 0.0] if "marker" in t else [0.6, 0.8] for t in texts]
        self.library = library.Library(self.folder, self.embed)
        for name in ("08 New product launch plan.pptx", "11 Withdrawals procedure.docx", "15 Service standards.xlsx",
                     "20 Reporting suspicious activity.docx"):
            self.library.add(name, (helpers.LIBRARY / name).read_bytes())
        self.library.finish_reading()
        self.accounts = accounts.Accounts(self.library.database, clock=lambda: self.now)
        self.sent, self.earlier = [], []

        def model(messages, start):
            self.sent.append(messages[1]["content"])
            return "NOT FOUND"

        def full_question(question, earlier, only_a_part):
            self.earlier.append(list(earlier))
            return f"{earlier[-1]} {question}"
        self.ai = helpers.FakeGemma(model, full_question=full_question)
        self.app = self.new_app()
        self.passwords = dict(helpers.passwords_on(TestClient(self.app).post("/set-up").text))

    def new_app(self):
        return main.create_app(self.library, self.accounts, ai=self.ai, clock=lambda: self.now)

    def client(self, name=None):
        client = TestClient(self.app)
        if name:
            client.post("/sign-in", data={"name": name, "password": self.passwords[name]})
        return client

    def entries(self):
        return main.record.Record(self.library.database, lambda: self.now).entries()

    def id_of(self, number):
        return next(d["id"] for d in self.library.documents() if d["number"] == number)

    def given_to_the_model(self, number):
        return any(f"## {TITLES[number]}" in text for text in self.sent)

    def test_the_app_opens_on_the_question_box(self):
        for path in ("/", "/ask"):
            page = self.client().get(path)
            self.assertEqual(page.url.path, "/ask")
            self.assertIn('name="question"', page.text)
            self.assertIn('href="/sign-in"', page.text)
            self.assertNotIn("Sign out", page.text)

    def test_only_the_open_documents_are_given_to_the_model(self):
        for number, question in QUESTIONS.items():
            with self.subTest(number):
                self.sent.clear()
                self.client().post("/ask", data={"question": question})
                self.assertEqual(self.given_to_the_model(number), number == "15")
                for closed in ("08", "11", "20"):
                    self.assertFalse(self.given_to_the_model(closed))

    def test_every_answer_that_is_not_open_gets_the_same_words(self):
        pages = [html.unescape(self.client().post("/ask", data={"question": QUESTIONS[n]}).text) for n in ("08", "11", "20")]
        for page, number in zip(pages, ("08", "11", "20")):
            self.assertIn(NOT_OPEN, page)
            self.assertNotIn(RESTRICTED, page)
            self.assertNotIn(TITLES[number], page)
        result = [page.split('id="result"')[1].split("</section>")[0] for page in pages]
        same = [re.sub(r'name="number" value="\d+"', "", part) for part in result]
        self.assertEqual(same[0].replace(QUESTIONS["08"], ""), same[2].replace(QUESTIONS["20"], ""))

    def test_a_document_link_follows_the_same_rule(self):
        client = self.client()
        self.assertEqual(client.get(f"/documents/{self.id_of('15')}").status_code, 200)
        refusals = [client.get(f"/documents/{number}") for number in (self.id_of("08"), self.id_of("11"), self.id_of("20"), 999)]
        for file in refusals:
            self.assertEqual(file.status_code, 403)
            self.assertEqual(file.text, refusals[0].text)
        for title in TITLES.values():
            self.assertNotIn(title, refusals[0].text)

    def test_a_document_is_closed_without_sign_in_until_the_admin_opens_it(self):
        eleven, admin = self.id_of("11"), self.client("admin")
        self.assertIn('value="Not signed in"> Also without signing in (only together with Everyone)</label>',
                      admin.get(f"/admin/documents/{eleven}/access").text)
        admin.post(f"/admin/documents/{eleven}/access", data={"access": ["Everyone", "Not signed in"]})
        self.assertEqual(self.client().get(f"/documents/{eleven}").status_code, 200)
        self.assertEqual(self.client("service").get(f"/documents/{eleven}").status_code, 200)
        admin.post(f"/admin/documents/{eleven}/access", data={"access": ["Everyone"]})
        self.assertEqual(self.client().get(f"/documents/{eleven}").status_code, 403)
        self.assertEqual(self.client("service").get(f"/documents/{eleven}").status_code, 200)

    def test_a_restricted_document_can_never_be_open_without_sign_in(self):
        twenty, admin = self.id_of("20"), self.client("admin")
        admin.post(f"/admin/documents/{twenty}/access", data={"access": ["Compliance", "Not signed in"]})
        self.assertEqual(self.client().get(f"/documents/{twenty}").status_code, 403)
        self.assertNotIn("Not signed in", next(d for d in self.library.documents() if d["id"] == twenty)["access"])

    def test_a_person_sees_only_the_questions_of_their_own_browser(self):
        one, other = self.client(), self.client()
        one.post("/ask", data={"question": QUESTIONS["15"]})
        self.client("service").post("/ask", data={"question": "What do I check before a withdrawal?"})
        mine, staff = (e["id"] for e in reversed(self.entries()))
        self.assertIn(QUESTIONS["15"], one.get(f"/ask?earlier={mine}").text)
        self.assertNotIn(QUESTIONS["15"], other.get(f"/ask?earlier={mine}").text)
        self.assertNotIn("What do I check", one.get(f"/ask?earlier={staff}").text)
        self.assertNotIn("Earlier questions", one.get("/ask").text)

    def test_a_follow_up_never_uses_the_question_of_another_person(self):
        staff, other = self.client("amlanalyst"), self.client()
        staff.post("/ask", data={"question": QUESTIONS["20"]})
        other.post("/ask", data={"question": QUESTIONS["15"]})
        first, second = (e["id"] for e in reversed(self.entries()))
        staff.post("/sign-out")
        self.sent.clear()
        for client in (staff, self.client()):
            client.post("/ask", data={"question": "And what about it?", "conversation": f"{first},{second}"})
        self.assertEqual(self.earlier, [])
        self.assertFalse(self.given_to_the_model("20"))

    def test_a_follow_up_works_within_one_browser(self):
        client = self.client()
        client.post("/ask", data={"question": QUESTIONS["15"]})
        number = self.entries()[0]["id"]
        client.post("/ask", data={"question": "And what about emails?", "conversation": str(number)})
        self.assertEqual(self.earlier, [[QUESTIONS["15"]]])

    def test_the_record_shows_not_signed_in(self):
        self.client().post("/ask", data={"question": QUESTIONS["15"]})
        self.assertEqual(self.entries()[0]["name"], "Not signed in")

    def test_the_other_pages_still_need_sign_in(self):
        for path in ("/admin", "/admin/questions", "/access-changes", "/hidden-test-answers"):
            with self.subTest(path):
                self.assertEqual(self.client().get(path).url.path, "/sign-in")

    def test_after_sign_out_and_after_30_minutes_the_person_is_not_signed_in(self):
        client = self.client("amlanalyst")
        client.post("/sign-out")
        self.assertEqual(client.get(f"/documents/{self.id_of('20')}").status_code, 403)
        client = self.client("amlanalyst")
        self.now += 31 * 60
        page = html.unescape(client.post("/ask", data={"question": QUESTIONS["20"]}).text)
        self.assertIn(NOT_OPEN, page)
        self.assertFalse(self.given_to_the_model("20"))

    def test_a_library_from_before_this_change_gets_its_open_documents_once(self):
        for doc in self.library.documents():
            self.library.set_access(doc["id"], ["Everyone"] if doc["number"] in ("11", "15") else ["Compliance"])
        with sqlite3.connect(self.library.database) as db:  # as it was before this change: nothing is noted as done
            db.execute("DELETE FROM done")
        self.app = self.new_app()
        self.assertEqual(self.client().get(f"/documents/{self.id_of('15')}").status_code, 200)
        self.assertEqual(self.client().get(f"/documents/{self.id_of('11')}").status_code, 403)
        self.library.set_access(self.id_of("15"), ["Everyone"])
        self.app = self.new_app()
        self.assertEqual(self.client().get(f"/documents/{self.id_of('15')}").status_code, 403)


if __name__ == "__main__":
    unittest.main()
