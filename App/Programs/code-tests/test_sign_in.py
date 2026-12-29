"""Sign-in, and who can open what, through the real pages. Passwords exist only while a test runs."""
import html
import tempfile
import unittest
from pathlib import Path

import helpers
from fastapi.testclient import TestClient

from app import accounts, answering, library, main

REFUSED = "The sign-in name or password is not correct."
RESTRICTED = "The answer is in a restricted document that you cannot open. Please ask your manager."
CAN_OPEN = {  # specification, section 4
    "newjoiner": set(), "service": set(), "newbusiness": set(), "amlanalyst": {"08", "20"},
    "senioraml": {"08", "20"}, "mlro": {"08", "20"}, "analyst": {"24"}, "marketing": {"08"}, "admin": set()}


class SignIn(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.now = 1_000_000.0
        # Texts about a marker are close to each other in meaning. All other texts are the same distance away.
        self.library = library.Library(
            Path(folder.name), lambda texts: [[1.0, 0.0] if "marker" in t else [0.6, 0.8] for t in texts])
        for name in ("08 New product launch plan.pptx", "15 Service standards.xlsx",
                     "20 Reporting suspicious activity.docx", "24 Project list and budgets.xlsx"):
            self.library.add(name, (helpers.LIBRARY / name).read_bytes())
        self.library.finish_reading()
        self.accounts = accounts.Accounts(self.library.database, clock=lambda: self.now)
        self.sent = []

        def model(messages, start):
            self.sent.append(messages[1]["content"])
            return "NOT FOUND"
        self.ai = helpers.FakeGemma(model)
        self.app = main.create_app(self.library, self.accounts, ai=self.ai,
                                   clock=lambda: self.now)
        page = TestClient(self.app).post("/set-up").text
        self.passwords = dict(helpers.passwords_on(page))

    def client(self, name=None):
        client = TestClient(self.app)
        if name:
            client.post("/sign-in", data={"name": name, "password": self.passwords[name]})
        return client

    def id_of(self, number):
        return next(d["id"] for d in self.library.documents() if d["number"] == number)

    def test_set_up_shows_ten_passwords_once(self):
        self.assertEqual(len(self.passwords), 10)
        again = self.client().post("/set-up")
        self.assertEqual(helpers.passwords_on(again.text), [])
        self.assertEqual(again.url.path, "/sign-in")

    def test_the_set_up_page_is_not_kept_by_the_browser(self):
        other = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(other.cleanup)
        lib = library.Library(Path(other.name), lambda texts: [[1.0, 0.0] for _ in texts])
        app = main.create_app(lib, accounts.Accounts(lib.database))
        self.assertEqual(TestClient(app).get("/ask").url.path, "/set-up")
        self.assertEqual(TestClient(app).post("/set-up").headers["cache-control"], "no-store")

    def test_the_top_line_shows_the_person_and_the_team(self):
        page = self.client("service").get("/ask")
        self.assertEqual(page.url.path, "/ask")
        self.assertIn('<div class="who">Farah Linton<span>Customer Services</span></div>', page.text)

    def test_every_refusal_looks_the_same(self):
        for name, password in (("leaver", self.passwords["leaver"]), ("service", "wrong"), ("nobody", "wrong")):
            with self.subTest(name):
                client = self.client()
                self.assertIn(REFUSED, client.post("/sign-in", data={"name": name, "password": password}).text)
                self.assertNotIn("Sign out", client.get("/ask").text)

    def test_the_pages_for_the_staff_do_not_open_without_signing_in(self):
        for path in ("/admin", "/admin/people", "/admin/questions", "/access-changes", "/hidden-test-answers"):
            with self.subTest(path):
                self.assertEqual(self.client().get(path).url.path, "/sign-in")
        for number in ("08", "20", "24"):
            self.assertEqual(self.client().get(f"/documents/{self.id_of(number)}").status_code, 403)

    def test_sign_out(self):
        client = self.client("service")
        client.post("/sign-out")
        self.assertNotIn("Sign out", client.get("/ask").text)
        self.assertEqual(client.get("/admin").url.path, "/sign-in")

    def test_signed_out_after_30_minutes_without_activity(self):
        client = self.client("service")
        self.now += 29 * 60
        self.assertIn("Sign out", client.get("/ask").text)
        self.now += 29 * 60
        self.assertIn("Sign out", client.get("/ask").text)
        self.now += 31 * 60
        self.assertEqual(client.post("/ask", data={"question": "How long?", "staff": "1"}).url.path, "/sign-in")
        self.assertNotIn("Sign out", client.get("/ask").text)
        self.assertEqual(self.sent, [])

    def test_each_account_reads_only_what_its_team_can_open(self):
        titles = {"08": "New product launch plan", "20": "Reporting suspicious activity", "24": "Project list and budgets"}
        questions = {"08": "When is the product launch?", "20": "Who decides after an internal report of suspicion?",
                     "24": "Which project budgets are there?"}
        for name, allowed in CAN_OPEN.items():
            client = self.client(name)
            for number, title in titles.items():
                with self.subTest(name=name, document=number):
                    self.sent.clear()
                    client.post("/ask", data={"question": questions[number]})
                    self.assertEqual(any(f"## {title}" in text for text in self.sent), number in allowed)
                    for other in set(titles) - allowed:
                        self.assertFalse(any(f"## {titles[other]}" in text for text in self.sent))
                    file = client.get(f"/documents/{self.id_of(number)}")
                    self.assertEqual(file.status_code == 200, number in allowed)
                    if number not in allowed:
                        self.assertIn(RESTRICTED, html.unescape(file.text))
                        self.assertNotIn(title, file.text)

    def test_the_restricted_message_says_nothing_more(self):
        page = html.unescape(self.client("service").post("/ask", data={"question": "Which marker?"}).text)
        self.assertIn(RESTRICTED, page)
        for hint in ("Reporting", "Compliance", "marker is", "Sources"):
            self.assertNotIn(hint, page.replace("Which marker?", ""))

    def test_an_open_document_can_be_opened_as_the_original_file(self):
        file = self.client("service").get(f"/documents/{self.id_of('15')}")
        self.assertEqual(file.content, (helpers.LIBRARY / "15 Service standards.xlsx").read_bytes())
        self.assertIn("15%20Service%20standards.xlsx", file.headers["content-disposition"])

    def test_a_change_of_team_counts_for_the_next_question(self):
        client = self.client("amlanalyst")
        self.accounts.change("amlanalyst", team="Customer Services")
        client.post("/ask", data={"question": "What are the report steps?"})
        self.assertFalse(any("## Reporting suspicious activity" in text for text in self.sent))
        self.assertEqual(client.get(f"/documents/{self.id_of('20')}").status_code, 403)
        self.accounts.change("amlanalyst", status="Closed")
        self.assertNotIn("Sign out", client.get("/ask").text)
        self.assertEqual(client.post("/ask", data={"question": "Which marker?", "staff": "1"}).url.path, "/sign-in")

    def test_a_new_file_is_used_for_nobody_until_access_is_chosen(self):
        name = "11 Withdrawals procedure.docx"
        self.library.add(name, (helpers.LIBRARY / name).read_bytes())
        self.library.finish_reading()
        for person in CAN_OPEN:
            client = self.client(person)
            client.post("/ask", data={"question": "How long does a withdrawal take?"})
            self.assertEqual(client.get(f"/documents/{self.id_of('11')}").status_code, 404)
        self.assertFalse(any("## Withdrawals procedure" in text for text in self.sent))

    def test_only_the_admin_sees_the_admin_page_and_changes_documents(self):
        fifteen = self.id_of("15")
        for name in CAN_OPEN:
            client = self.client(name)
            with self.subTest(name):
                self.assertEqual(client.get("/admin").url.path, "/admin" if name == "admin" else "/ask")
                self.assertEqual("4 files" in client.get("/admin").text, name == "admin")
                if name != "admin":
                    self.assertEqual(client.post(f"/admin/documents/{fifteen}/remove").status_code, 403)
                    self.assertEqual(client.post("/admin/documents", files=[("files", ("a.txt", b"a"))]).status_code, 403)
        self.assertEqual(len(self.library.documents()), 4)

    def test_a_removed_document_is_not_used_again(self):
        fifteen, admin = self.id_of("15"), self.client("admin")
        self.assertIn("Remove 15 Service standards?", admin.get(f"/admin/documents/{fifteen}/remove").text)
        self.assertEqual(len(self.library.documents()), 4)
        admin.post(f"/admin/documents/{fifteen}/remove")
        self.assertEqual([d["number"] for d in self.library.documents()], ["08", "20", "24"])
        self.assertEqual(self.library.passages(fifteen), [])
        service = self.client("service")
        service.post("/ask", data={"question": "How fast do we answer a phone call?"})
        self.assertEqual(self.sent, [])
        self.assertEqual(service.get(f"/documents/{fifteen}").status_code, 404)
        self.assertEqual([p.name for p in self.library.files.glob(f"{fifteen}.*")], [])


if __name__ == "__main__":
    unittest.main()
