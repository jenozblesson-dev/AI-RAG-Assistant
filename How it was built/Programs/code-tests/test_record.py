"""The record of questions (story 5). The model is replaced."""
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

import helpers

from app import accounts, answering, library, main, record

DAY = 24 * 60 * 60


class Record(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.now = 1_800_000_000
        self.library = library.Library(Path(folder.name), lambda texts: [[1.0, 0.0] for _ in texts])
        self.accounts = accounts.Accounts(self.library.database)
        self.app = self.start(lambda messages, start: "Three days.")
        self.passwords = self.accounts.set_up(main.STAFF)

    def start(self, write):
        return main.create_app(self.library, self.accounts, ai=helpers.FakeGemma(write), clock=lambda: self.now)

    def browser(self, name, app=None):
        from fastapi.testclient import TestClient
        client = TestClient(app or self.app)
        client.post("/sign-in", data={"name": name, "password": self.passwords[name]})
        return client

    def add(self, *names):
        for name in names:
            self.library.add(name, (helpers.LIBRARY / name).read_bytes())
        self.library.finish_reading()
        access = accounts.restricted_documents(main.STAFF)
        for doc in self.library.documents():
            self.library.set_access(doc["id"], access.get(doc["number"], [library.EVERYONE]))

    def entries(self):
        return record.Record(self.library.database, lambda: self.now).entries()

    def test_one_question_gives_one_entry_with_all_six_details(self):
        self.add("11 Withdrawals procedure.docx")
        self.browser("service").post("/ask", data={"question": " How long do withdrawals take? "})
        [entry] = self.entries()
        self.assertEqual((entry["asked"], entry["name"], entry["question"], entry["answer"]),
                         (self.now, "service", "How long do withdrawals take?", "Three days."))
        self.assertEqual((entry["sources"][0]["name"], entry["sources"][0]["version"]), ("11 Withdrawals procedure", "4"))
        self.assertGreaterEqual(entry["seconds"], 0)
        self.assertFalse(entry["restricted"])

    def test_a_question_without_an_answer_is_saved_too(self):
        def stopped(messages, start):
            raise OSError
        self.add("11 Withdrawals procedure.docx")
        browser = self.browser("service", self.start(stopped))
        browser.post("/ask", data={"question": "What is the balance of client FW1001?"})
        browser.post("/ask", data={"question": "How long do withdrawals take?"})
        browser.post("/ask", data={"question": "  "})
        self.assertEqual([e["answer"] for e in self.entries()], [main.NOT_AVAILABLE, answering.CLIENT_RECORDS])

    def test_an_entry_is_gone_after_90_days(self):
        old = record.Record(self.library.database, lambda: self.now - 91 * DAY)
        old.add("service", "Old question", answering.Answer("Old answer", []), 1, False)
        record.Record(self.library.database, lambda: self.now - 89 * DAY).add(
            "service", "Newer question", answering.Answer("Newer answer", []), 1, False)
        self.start(None)  # the app starts
        with closing(sqlite3.connect(self.library.database)) as db:
            self.assertEqual(db.execute("SELECT question FROM questions").fetchall(), [("Newer question",)])

    def test_an_app_that_keeps_running_also_deletes_old_entries(self):
        browser = self.browser("service")
        browser.post("/ask", data={"question": "What is the balance of client FW1001?"})
        self.now += 91 * DAY
        self.browser("service").post("/ask", data={"question": "What is the balance of client FW1002?"})
        self.assertEqual([e["question"] for e in self.entries()], ["What is the balance of client FW1002?"])

    def test_the_admin_sees_the_list_but_not_what_came_from_a_restricted_document(self):
        self.add("11 Withdrawals procedure.docx")
        self.browser("service").post("/ask", data={"question": "How long do <b>withdrawals</b> take?"})
        for doc in self.library.documents():
            self.library.remove(doc["id"])
        self.add("20 Reporting suspicious activity.docx")
        self.browser("mlro").post("/ask", data={"question": "Which marker is used after a report?"})
        for doc in self.library.documents():
            self.library.remove(doc["id"])  # the answer stays hidden when its document is gone
        page = self.browser("admin").get("/admin/questions").text
        for words in ("How long do &lt;b&gt;withdrawals&lt;/b&gt; take?", "Three days.", "11 Withdrawals procedure, version 4",
                      "service", "mlro", "Hidden: a restricted document was used"):
            self.assertIn(words, page)
        for words in ("Which marker", "Reporting suspicious activity"):
            self.assertNotIn(words, page)
        self.assertEqual(page.count("Three days."), 1)

    def test_only_the_admin_can_open_the_list(self):
        for name in ("service", "mlro"):
            self.assertEqual(self.browser(name).get("/admin/questions").url.path, "/ask")


if __name__ == "__main__":
    unittest.main()
