"""The Admin page and "Access changes" (story 9). The model is replaced. Passwords exist only while a test runs."""
import html
import re
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

import helpers
from fastapi.testclient import TestClient

from app import accounts, library, main

DAY = 24 * 60 * 60


def table_rows(page, number=0):
    """The cells of each row of a table, as plain text. The heading row is left out."""
    table = re.findall(r"<table.*?</table>", page, re.S)[number]
    return [[html.unescape(re.sub(r"<[^>]+>", " ", cell)).strip() for cell in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)]
            for row in re.findall(r"<tr[^>]*>(.*?)</tr>", table, re.S)[1:]]


class AdminPage(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.now = 1_798_200_000.0  # 25 December 2026
        self.library = library.Library(Path(folder.name), lambda texts: [[1.0, 0.0] for _ in texts])
        for name in ("15 Service standards.xlsx", "20 Reporting suspicious activity.docx", "24 Project list and budgets.xlsx"):
            self.library.add(name, (helpers.LIBRARY / name).read_bytes())
        self.library.finish_reading()
        self.accounts = accounts.Accounts(self.library.database, clock=lambda: self.now)
        self.reply = "Three days."
        self.running = True
        self.app = main.create_app(self.library, self.accounts, clock=lambda: self.now, ai=helpers.FakeGemma(
            lambda messages, start: self.reply, is_running=lambda: self.running))
        self.passwords = dict(helpers.passwords_on(TestClient(self.app).post("/set-up").text))
        self.admin = self.browser("admin")

    def browser(self, name, password=None):
        client = TestClient(self.app)
        client.post("/sign-in", data={"name": name, "password": password or self.passwords[name]})
        return client

    def id_of(self, number):
        return next(d["id"] for d in self.library.documents() if d["number"] == number)

    def add_account(self, **changes):
        return self.admin.post("/admin/people", data={
            "name": "tester", "person": "Robin Hale", "job": "Test analyst", "team": "Change", "password": "tester", **changes})

    def changes(self):
        return table_rows(self.browser("mlro").get("/access-changes").text)

    # Documents

    def test_the_documents_tab_has_a_full_row_for_each_file(self):
        rows = table_rows(self.admin.get("/admin").text)
        self.assertEqual(len(rows), 3)
        for row in rows:
            self.assertTrue(all(row), row)
        self.assertEqual(rows[0][:7], ["15 Service standards", "Excel", "4", "1 June 2026", "Head of Customer Services",
                                       "Everyone, also without signing in", "Ready"])

    def test_the_admin_chooses_who_can_open_a_document(self):
        id = self.id_of("15")
        page = self.admin.get(f"/admin/documents/{id}/access").text
        self.assertIn("15 Service standards", page)
        self.assertRegex(page, r'value="Everyone" checked')
        self.admin.post(f"/admin/documents/{id}/access", data={"access": ["Change", "New Business"]})
        self.assertEqual(self.library.documents()[0]["access"], ["Change", "New Business"])
        self.assertEqual(self.browser("service").get(f"/documents/{id}").status_code, 403)
        self.assertEqual(self.browser("analyst").get(f"/documents/{id}").status_code, 200)
        self.admin.post(f"/admin/documents/{id}/access", data={"access": ["Everyone", "Change"]})
        self.assertEqual(self.library.documents()[0]["access"], ["Everyone"])
        self.admin.post(f"/admin/documents/{id}/access", data={"access": ["Nobody knows this team"]})
        self.assertEqual(self.library.documents()[0]["access"], ["Everyone"])
        self.admin.post(f"/admin/documents/{id}/access")
        self.assertIn("Nobody yet", self.admin.get("/admin").text)

    def test_the_admin_sees_how_to_start_the_model_when_it_is_off(self):
        self.assertNotIn("The AI model is not running", self.admin.get("/admin").text)
        self.running = False
        page = self.admin.get("/admin").text
        self.assertIn("The AI model is not running", page)
        self.assertIn("Start menu", page)

    # People and access

    def test_a_new_account_in_change_opens_24_but_not_20(self):
        self.assertIn("Robin Hale", self.add_account().text)
        new = self.browser("tester", "tester")
        self.assertIn('<div class="who">Robin Hale<span>Change</span></div>', new.get("/ask").text)
        self.assertEqual(new.get(f"/documents/{self.id_of('24')}").status_code, 200)
        self.assertEqual(new.get(f"/documents/{self.id_of('20')}").status_code, 403)

    def test_an_account_that_cannot_be_added_says_why(self):
        for changes, message in (({"name": "service"}, "This sign-in name is already used."),
                                 ({"name": "two words"}, "Use only small letters and numbers in the sign-in name."),
                                 ({"person": " "}, "Fill in every box."), ({"password": ""}, "Fill in every box."),
                                 ({"team": "Pirates"}, "Choose a team from the list."),
                                 ({"job": "Money laundering reporting officer (MLRO)"}, "Another account already has this role."),
                                 ({"job": "Lead Business  Analyst"}, "Another account already has this role.")):
            with self.subTest(changes):
                self.assertIn(message, self.add_account(**changes).text)
        self.assertEqual(len(self.accounts.all()), 10)
        self.assertEqual(self.changes(), [])

    def test_a_person_is_moved_locked_opened_and_closed(self):
        service = self.browser("service")
        self.admin.post("/admin/people/service", data={"team": "Change", "status": "Active"})
        self.assertIn('<div class="who">Farah Linton<span>Change</span></div>', service.get("/ask").text)
        for status in ("Locked", "Closed"):
            self.admin.post("/admin/people/service", data={"team": "Change", "status": status})
            self.assertNotIn("Sign out", service.get("/ask").text)
            self.assertIn("is not correct", self.sign_in_text("service"))
            self.admin.post("/admin/people/service", data={"team": "Change", "status": "Active"})
            self.assertEqual(self.browser("service").get("/ask").url.path, "/ask")
        self.assertEqual([row[3:5] for row in self.changes()], [
            ["Closed", "Active"], ["Active", "Closed"], ["Locked", "Active"], ["Active", "Locked"], ["Customer Services", "Change"]])

    def sign_in_text(self, name):
        return TestClient(self.app).post("/sign-in", data={"name": name, "password": self.passwords[name]}).text

    def test_the_admin_cannot_change_the_own_account(self):
        self.assertIn("You cannot change your own account.",
                      self.admin.post("/admin/people/admin", data={"team": "Change", "status": "Closed"}).text)
        self.assertEqual(self.accounts.get("admin")["team"], "Admin")

    def test_wrong_values_change_nothing(self):
        for data in ({"team": "Pirates", "status": "Active"}, {"team": "Change", "status": "King"}, {}):
            self.admin.post("/admin/people/service", data=data)
        self.admin.post("/admin/people/nobody", data={"team": "Change", "status": "Active"})
        self.assertEqual(self.accounts.get("service")["team"], "Customer Services")
        self.assertEqual(self.changes(), [])

    def test_the_people_tab_shows_what_each_person_can_open(self):
        rows = {row[0]: row for row in table_rows(self.admin.get("/admin/people").text)}
        self.assertEqual(len(rows), 10)
        self.assertEqual(rows["mlro"][1:6], ["Tobias Wren", "Money Laundering Reporting Officer (MLRO)", "Compliance", "20", "Active"])
        self.assertEqual(rows["service"][4], "None")
        self.assertEqual(rows["leaver"][4:6], ["None", "Closed"])

    def test_five_wrong_passwords_are_shown_as_a_lock_that_the_admin_can_open(self):
        for _ in range(5):
            self.browser("service", "wrong")
        rows = {row[0]: row for row in table_rows(self.admin.get("/admin/people").text)}
        self.assertRegex(rows["service"][5], r"Locked until \d\d:\d\d")
        self.admin.post("/admin/people/service/unlock")
        self.assertEqual(self.browser("service").get("/ask").url.path, "/ask")

    # Access changes

    def test_c18_both_changes_are_in_the_list_with_the_mark(self):
        self.add_account(team="Compliance")
        self.admin.post(f"/admin/documents/{self.id_of('20')}/access", data={"access": "Everyone"})
        rows = self.changes()
        self.assertEqual([row[1:] for row in rows], [
            ["admin", "20 Reporting suspicious activity", "Compliance", "Everyone", "Restricted"],
            ["admin", "tester", "No account", "Compliance", "Restricted"]])
        self.assertRegex(rows[0][0], r"^\d+ December 2026, \d\d:\d\d$")

    def test_only_a_change_that_gives_access_to_a_restricted_document_has_the_mark(self):
        def access(number, *teams):
            self.admin.post(f"/admin/documents/{self.id_of(number)}/access", data={"access": list(teams)})
        access("20", "Compliance", "Change")
        access("20", "Change")
        access("15", "Compliance")
        access("15", "Everyone")
        access("15")
        access("15", "Everyone")
        access("15", "Everyone")  # nothing changes, so nothing is saved
        self.admin.post("/admin/people/service", data={"team": "New Business", "status": "Active"})
        self.admin.post("/admin/people/service", data={"team": "Change", "status": "Active"})
        self.assertEqual([row[5] for row in reversed(self.changes())], ["Restricted", "", "", "Restricted", "", "", "", "Restricted"])

    def test_a_restricted_document_that_is_removed_is_in_the_list(self):
        for number in ("15", "20"):
            self.admin.post(f"/admin/documents/{self.id_of(number)}/remove")
        self.assertEqual([row[2:] for row in self.changes()], [["20 Reporting suspicious activity", "Compliance", "Removed", ""]])

    def test_only_the_mlro_can_open_the_list_and_nobody_can_change_it(self):
        self.add_account()
        for name in ("admin", "senioraml", "analyst"):
            page = self.browser(name).get("/access-changes")
            self.assertEqual(page.status_code, 403)
            self.assertNotIn("tester", page.text)
        page = self.browser("mlro").get("/access-changes").text
        self.assertIn("tester", page)
        self.assertEqual(re.findall(r"<button[^>]*>([^<]+)", page), ["Sign out", "Menu", "Sign out"])  # the second one stands in the menu on a phone
        for sql in ("DELETE FROM access_changes", "UPDATE access_changes SET new = 'x'"):
            with closing(sqlite3.connect(self.library.database)) as db, self.assertRaises(sqlite3.Error):
                db.execute(sql)
        self.assertIn('href="/access-changes"', self.browser("mlro").get("/ask").text)

    # Questions

    def ask(self, name, question, reply):
        self.reply = reply
        self.browser(name).post("/ask", data={"question": question})

    def shown(self, **filters):
        return [row[3] for row in table_rows(self.browser("admin").get("/admin/questions", params=filters).text)]

    def test_the_question_record_can_be_filtered(self):
        hidden = "Hidden: a restricted document was used"
        self.ask("service", "How fast is the first?", "Three days.")
        self.now += 2 * DAY
        self.ask("service", "How fast is the second?", "NOT FOUND")
        self.ask("mlro", "Which marker is the third?", "The secret marker.")
        self.library.set_access(self.id_of("15"), [])
        self.ask("newbusiness", "Show me 20 Reporting suspicious activity", "")
        self.assertEqual(self.shown(), ["Show me 20 Reporting suspicious activity", hidden, "How fast is the second?", "How fast is the first?"])
        self.assertEqual(self.shown(person="service"), ["How fast is the second?", "How fast is the first?"])
        self.assertEqual(self.shown(team="Compliance"), [hidden])
        self.assertEqual(self.shown(result="Answered"), [hidden, "How fast is the first?"])
        self.assertEqual(self.shown(result="Restricted"), ["Show me 20 Reporting suspicious activity"])
        self.assertEqual(self.shown(result="Not found"), ["How fast is the second?"])
        self.assertEqual(self.shown(until="2026-12-26"), ["How fast is the first?"])
        self.assertEqual(self.shown(since="2026-12-26", person="service"), ["How fast is the second?"])
        self.assertEqual(len(self.shown(since="nonsense", until="")), 4)
        self.assertIn("No questions match", self.browser("admin").get("/admin/questions", params={"person": "marketing"}).text)

    # Who can open it

    def test_the_admin_link_opens_the_ask_page_for_everybody_else(self):
        id = self.id_of("15")
        service = self.browser("service")
        for path in ("/admin", "/admin/people", "/admin/people/mlro", "/admin/questions", "/admin/tests", f"/admin/documents/{id}/access",
                     f"/admin/documents/{id}/remove"):
            with self.subTest(path):
                self.assertEqual(service.get(path).url.path, "/ask")
        for path in ("/admin/people", "/admin/people/service", "/admin/people/service/unlock", f"/admin/documents/{id}/access"):
            with self.subTest(path):
                self.assertEqual(service.post(path, data={"team": "Compliance", "status": "Active"}).status_code, 403)
        self.assertEqual(self.accounts.get("service")["team"], "Customer Services")

    def test_no_page_loads_anything_from_a_website(self):
        for path in ("/admin", "/admin/people", "/admin/questions", "/admin/tests", "/ask"):
            self.assertEqual(re.findall(r"(?:src|href|url)\W{1,3}(?:https?:)?//[^\"')]+", self.admin.get(path).text), [])


if __name__ == "__main__":
    unittest.main()
