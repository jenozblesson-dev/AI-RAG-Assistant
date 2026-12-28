"""Report a problem, and the Problems tab (story 10). The model is replaced."""
import html
import re
import tempfile
import unittest
from pathlib import Path

import helpers
from fastapi.testclient import TestClient

from app import accounts, library, main

DAY = 24 * 60 * 60
SECRET = "The secret marker."


def rows(page):
    """The cells of each problem, as plain text."""
    table = re.search(r"<table.*?</table>", page, re.S)
    return [[" ".join(html.unescape(re.sub(r"<[^>]+>", " ", cell)).split()) for cell in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)]
            for row in re.findall(r"<tr[^>]*>(.*?)</tr>", table.group(), re.S)[1:]] if table else []


class Problems(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.now = 1_798_200_000.0  # 25 December 2026
        self.library = library.Library(Path(folder.name), lambda texts: [[1.0, 0.0] for _ in texts])
        for name in ("15 Service standards.xlsx", "20 Reporting suspicious activity.docx"):
            self.library.add(name, (helpers.LIBRARY / name).read_bytes())
        self.library.finish_reading()
        self.reply = "Three days."
        self.app = main.create_app(self.library, accounts.Accounts(self.library.database, clock=lambda: self.now),
                                   clock=lambda: self.now, ai=helpers.FakeGemma(lambda messages, start: self.reply))
        self.passwords = dict(helpers.passwords_on(TestClient(self.app).post("/set-up").text))

    def browser(self, name):
        client = TestClient(self.app)
        client.post("/sign-in", data={"name": name, "password": self.passwords[name]})
        return client

    def id_of(self, number):
        return next(d["id"] for d in self.library.documents() if d["number"] == number)

    def ask(self, name, question="How fast do we answer?", reply="Three days."):
        """Asks a question, and gives the browser and the number of the question in the report form."""
        self.reply, browser = reply, self.browser(name)
        page = browser.post("/ask", data={"question": question}).text
        return browser, int(re.search(r'name="number" value="(\d+)"', page).group(1))

    def report(self, browser, number, reason="Wrong source", comment=""):
        return browser.post("/ask/problem", data={"number": number, "reason": reason, "comment": comment})

    def tab(self):
        return self.browser("admin").get("/admin/problems").text

    def ask_restricted(self):
        """The MLRO gets an answer from document 20 only."""
        self.library.set_access(self.id_of("15"), [])
        return self.ask("mlro", "Which marker is used?", SECRET)

    # The form on the Ask page

    def test_the_form_has_the_four_reasons_and_a_short_comment(self):
        browser, number = self.ask("service")
        page = browser.get(f"/ask?earlier={number}").text
        self.assertIn(">Report a problem</button>", page)
        self.assertEqual(re.findall(r'type="radio" name="reason" value="([^"]+)" required', page),
                         ["Wrong answer", "Wrong source", "Out of date", "Something missing"])
        self.assertRegex(page, r'<textarea[^>]*name="comment"[^>]*maxlength="300"')
        self.assertNotIn("Report a problem", browser.get("/ask").text)

    def test_an_answer_that_was_not_found_can_be_reported(self):
        browser, number = self.ask("service", reply="NOT FOUND")
        self.report(browser, number, "Something missing")
        self.assertEqual(rows(self.tab())[0][2], "Something missing")

    # ADM-06

    def test_the_admin_sees_a_report_as_new(self):
        browser, number = self.ask("service", "How fast do we <b>answer</b>?")
        page = self.report(browser, number, "Wrong source", " It is in <i>another</i> file. ").text
        self.assertIn("Your report was sent to the Admin.", page)
        self.assertIn("Three days.", page)
        [row] = rows(self.tab())
        self.assertRegex(row[0], r"^\d+ December 2026, \d\d:\d\d$")
        self.assertEqual(row[1:9], ["service", "Wrong source", "How fast do we <b>answer</b>?", "Three days.",
                                    "15 Service standards, version 4", "It is in <i>another</i> file.", "New", ""])

    def test_a_report_with_wrong_values_is_not_saved(self):
        browser, number = self.ask("service")
        for data in ({"number": number, "reason": "I am bored"}, {"number": number}, {"number": 999, "reason": "Wrong answer"}, {}):
            with self.subTest(data):
                self.assertNotIn("Your report was sent", browser.post("/ask/problem", data=data).text)
        self.assertEqual(rows(self.tab()), [])
        self.assertIn("There are no reported problems yet", self.tab())

    def test_a_long_comment_is_cut_at_300_characters(self):
        browser, number = self.ask("service")
        self.report(browser, number, comment="one\r\n" + "x" * 400)
        self.assertEqual(len(rows(self.tab())[0][6]), 300)

    def test_nobody_can_report_on_the_question_of_another_person(self):
        _, number = self.ask("service")
        self.report(self.browser("newbusiness"), number)
        self.assertEqual(rows(self.tab()), [])

    def test_an_answer_that_the_person_can_no_longer_open_cannot_be_reported(self):
        browser, number = self.ask("service")
        self.library.set_access(self.id_of("15"), ["Compliance"])
        self.assertNotIn("Report a problem", browser.get(f"/ask?earlier={number}").text)
        self.report(browser, number)
        self.assertEqual(rows(self.tab()), [])

    # ADM-07

    def test_a_restricted_answer_shows_only_the_reason_and_the_document_number(self):
        browser, number = self.ask_restricted()
        self.report(browser, number, "Out of date", "The marker has changed")
        [row] = rows(self.tab())
        hidden = "Hidden: a restricted document was used"
        self.assertEqual(row[1:9], ["Hidden", "Out of date", hidden, hidden, "20", hidden, "New", ""])
        self.library.remove(self.id_of("20"))  # it stays hidden when the document is gone
        admin = self.browser("admin")
        for page in (self.tab(), admin.get("/admin/problems/1").text):
            self.assertIn("Out of date", page)
            for words in ("Which marker", "secret marker", "marker has changed", "Reporting suspicious activity", "mlro"):
                self.assertNotIn(words, page)

    # The Admin works through the list

    def test_the_admin_changes_the_status_and_writes_what_was_done(self):
        browser, number = self.ask("service")
        self.report(browser, number)
        admin = self.browser("admin")
        self.assertIn("How fast do we answer?", admin.get("/admin/problems/1").text)
        page = admin.post("/admin/problems/1", data={"status": "Being checked", "done": ""})
        self.assertEqual(page.url.path, "/admin/problems")
        self.assertEqual(rows(page.text)[0][7:9], ["Being checked", ""])
        page = admin.post("/admin/problems/1", data={"status": "Closed", "done": " "})
        self.assertIn("Write what was done before you close the report.", page.text)
        self.assertEqual(rows(self.tab())[0][7], "Being checked")
        admin.post("/admin/problems/1", data={"status": "Closed", "done": "The new <b>version</b> is in the library."})
        self.assertEqual(rows(self.tab())[0][7:9], ["Closed", "The new <b>version</b> is in the library."])

    def test_wrong_values_change_nothing(self):
        browser, number = self.ask("service")
        self.report(browser, number)
        admin = self.browser("admin")
        for data in ({"status": "Deleted", "done": "x"}, {"done": "x"}):
            admin.post("/admin/problems/1", data=data)
        self.assertEqual(admin.post("/admin/problems/99", data={"status": "Closed", "done": "x"}).url.path, "/admin/problems")
        self.assertEqual(admin.get("/admin/problems/99").url.path, "/admin/problems")
        self.assertEqual(rows(self.tab())[0][7:9], ["New", ""])

    def test_closed_reports_come_last(self):
        browser, number = self.ask("service")
        for reason in ("Wrong answer", "Wrong source", "Out of date"):
            self.report(browser, number, reason)
        self.browser("admin").post("/admin/problems/3", data={"status": "Closed", "done": "Checked."})
        self.assertEqual([row[2] for row in rows(self.tab())], ["Wrong source", "Wrong answer", "Out of date"])
        self.assertIn("3 reports, 2 not closed", self.tab())

    def test_a_report_is_deleted_together_with_its_question(self):
        browser, number = self.ask("service")
        self.report(browser, number)
        self.now += 91 * DAY
        self.assertEqual(rows(self.tab()), [])
        self.ask("service")  # the app deletes the old question now
        self.now -= 91 * DAY
        self.assertEqual(rows(self.tab()), [])

    def test_only_the_admin_can_open_the_tab(self):
        browser, number = self.ask("service")
        self.report(browser, number)
        for path in ("/admin/problems", "/admin/problems/1"):
            self.assertEqual(browser.get(path).url.path, "/ask")
        self.assertEqual(browser.post("/admin/problems/1", data={"status": "Closed", "done": "x"}).status_code, 403)
        self.assertEqual(rows(self.tab())[0][7], "New")
        self.assertIn('<a href="/admin/problems" aria-current=page>Problems</a>', self.tab())


if __name__ == "__main__":
    unittest.main()
