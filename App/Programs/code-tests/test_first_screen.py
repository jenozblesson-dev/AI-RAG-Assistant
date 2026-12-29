"""The first screen and what was added with it: signing in beside the question, a kept answer, and what to do next."""
import html
import re
import tempfile
import unittest
from pathlib import Path

import helpers
from fastapi.testclient import TestClient

from app import accounts, askpage, library, main

QUESTION = "How fast do we answer a phone call?"
LOCKED = "Sign-in with this name is locked for 15 minutes, because of five wrong passwords. Try again later."
REFUSED = "The sign-in name or password is not correct."


class FirstScreen(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.now = 1_000_000.0
        self.library = library.Library(Path(folder.name), lambda texts: [[0.6, 0.8] for _ in texts])
        for name in ("02 Teams and who does what.xlsx", "15 Service standards.xlsx"):
            self.library.add(name, (helpers.LIBRARY / name).read_bytes())
        self.library.finish_reading()
        self.accounts = accounts.Accounts(self.library.database, clock=lambda: self.now)
        self.reply, self.sent = "NOT FOUND", []

        def model(messages, start):
            self.sent.append(messages[1]["content"])
            return self.reply
        self.app = main.create_app(self.library, self.accounts, ai=helpers.FakeGemma(model), clock=lambda: self.now)
        self.passwords = dict(helpers.passwords_on(TestClient(self.app).post("/set-up").text))

    def client(self, name=None):
        client = TestClient(self.app)
        if name:
            client.post("/sign-in", data={"name": name, "password": self.passwords[name]})
        return client

    def ask(self, client, question=QUESTION, **more):
        return html.unescape(client.post("/ask", data={"question": question, **more}).text)

    def test_the_pages_have_the_text_size_of_all_fernhaven_tools(self):
        self.assertIn('href="/static/staff.css"', self.client().get("/ask").text)
        look = self.client().get("/static/staff.css").text
        self.assertRegex(look, r"\nhtml\{font-size:87\.5%;[^}]*\}body\{font-size:1rem;line-height:1\.5;")  # 14 pixels on a laptop
        phone = look[look.index("@media(max-width:860px)"):]
        self.assertIn("html{font-size:93.75%}", phone)  # 15 pixels on a phone
        self.assertIn("input,select,textarea{font-size:max(1rem,16px)}", phone)  # a smaller size makes a phone zoom in
        own = (Path(askpage.__file__).parent / "static" / "ask.css").read_text("utf-8")
        self.assertNotRegex(own, r"#q\{[^}]*font-size")  # so the question box keeps that size

    def test_every_page_has_the_frame_of_the_other_tools(self):
        menus = {"admin": ["Ask", "Documents", "People and access", "Questions", "Problems", "Tests"], "service": ["Ask"],
                 "mlro": ["Ask", "Access changes", "Hidden test answers"]}
        for name, links in menus.items():
            page = self.client(name).get("/ask").text
            menu = page.split('<nav class="menu"')[1].split('<div id="earlier">')[0]
            self.assertEqual(re.findall(r"<a [^>]*>([^<]+)</a>", menu), links)
            self.assertIn(" aria-current=page>Ask<", menu)
            self.assertNotRegex(page, r"<style| style=")
        for address, name in (("/admin", "Documents"), ("/admin/people", "People and access"), ("/admin/tests", "Tests")):
            self.assertIn(f" aria-current=page>{name}<", self.client("admin").get(address).text)
        self.assertNotIn('<nav class="menu"', self.client().get("/ask").text)

    def test_the_green_panel_stands_around_the_question_box_only_on_the_first_page(self):
        client = self.client("service")
        self.assertIn('<section id="start" class="green">', client.get("/ask").text)
        self.assertNotIn('class="green"', self.ask(client))

    def test_the_greeting_has_the_first_name_and_the_top_the_person_and_the_team(self):
        page = self.client("service").get("/ask").text
        self.assertRegex(page, r"<h1>Good (morning|afternoon|evening), Farah</h1>")
        header = page.split("<header>")[1].split("</header>")[0]
        self.assertIn("Farah Linton<span>Customer Services</span>", header)
        self.assertIn("What would you like to know?", self.client().get("/ask").text)

    def test_sign_in_has_the_page_of_the_other_tools(self):
        page = self.client().get("/sign-in").text
        self.assertIn("<title>Sign in - Company assistant</title>", page)
        self.assertIn('<form class="leaf" method="post" action="/sign-in">', page)
        self.assertIn("Answers from the company documents, with their source", page)
        self.assertIn('id="kept" hidden>Your question is kept.', page)
        self.assertIn('<a href="/ask">Ask without signing in</a>', page)
        self.assertEqual(self.client("service").get("/sign-in").url.path, "/ask")
        refused = self.client().post("/sign-in", data={"name": "serv\"ice", "password": "wrong"}).text
        self.assertIn('value="serv&quot;ice"', refused)  # the name need not be typed again

    # 1. Signed out while the page is open
    def test_a_question_from_a_page_that_was_signed_in_is_not_answered_as_not_signed_in(self):
        client = self.client("service")
        self.assertIn('name="staff"', client.get("/ask").text)
        self.assertNotIn('name="staff"', self.client().get("/ask").text)
        self.now += 31 * 60
        page = client.post("/ask", data={"question": QUESTION, "staff": "1"})
        self.assertEqual(page.url.path, "/sign-in")
        self.assertIn("You are signed out", page.text)
        self.assertEqual(self.sent, [])

    def test_looking_at_the_time_that_is_left_does_not_count_as_activity(self):
        client = self.client("service")
        self.now += 20 * 60
        self.assertEqual(client.get("/signed-in").json(), {"left": 600})
        self.now += 11 * 60
        self.assertEqual(client.get("/signed-in").json(), {"left": 0})
        self.assertEqual(self.client().get("/signed-in").json(), {"left": 0})

    # 2. A refresh keeps the answer
    def test_an_answer_and_its_conversation_can_be_opened_again_by_number(self):
        self.reply = "Within 60 seconds."
        for client in (self.client("service"), self.client()):
            first = re.search(r'name="number" value="(\d+)"', self.ask(client)).group(1)
            second = re.search(r'name="number" value="(\d+)"', self.ask(client, "How fast do we answer an email?", conversation=first)).group(1)
            page = client.get(f"/ask?earlier={second}&conversation={first},{second}").text
            self.assertIn("How fast do we answer an email?", page)
            self.assertIn(f'name="conversation" value="{first},{second}"', page)
        other = self.client("mlro").get(f"/ask?earlier={second}&conversation={first},{second}").text
        self.assertIn('name="conversation" value=""', other)

    # 3. A next step after "I can't find this"
    def test_not_found_says_who_to_ask(self):
        page = self.ask(self.client("service"), "What is the colour of the moon?")
        two = next(d["id"] for d in self.library.documents() if d["number"] == "02")
        self.assertIn(f'"Who to ask" in <a href="/documents/{two}">02 Teams and who does what</a>', page)
        self.assertNotIn("Who to ask", self.ask(self.client("service"), "What is the balance of client FW1001?"))

    def test_who_to_ask_is_left_out_when_the_document_is_gone(self):
        self.library.remove(next(d["id"] for d in self.library.documents() if d["number"] == "02"))
        self.assertNotIn("Who to ask", self.ask(self.client("service"), "What is the colour of the moon?"))

    def test_not_found_without_sign_in_has_its_own_sign_in_button(self):
        page = self.ask(self.client(), "What is the colour of the moon?")
        message = page.split('class="message missing"')[1].split("</p>")[0]
        self.assertIn('href="/sign-in"', message)

    def test_every_answer_without_sign_in_says_that_only_the_open_documents_were_used(self):
        self.reply = "Within 60 seconds."
        self.assertIn(askpage.ONLY_OPEN, html.unescape(self.ask(self.client())))
        self.assertNotIn("open without signing in", self.ask(self.client("service")))

    # 4 and 5. Suggested questions and follow-ups
    def test_suggested_questions_stay_and_the_box_asks_for_a_follow_up(self):
        for client, number in ((self.client("service"), 4), (self.client(), 6)):
            start = html.unescape(client.get("/ask").text)
            suggested = re.findall(r'class="example">([^<]+)<', start)
            self.assertEqual(len(suggested), number)
            self.assertIn('placeholder="Type your question"', start)
            page = self.ask(client, suggested[0])
            self.assertEqual(re.findall(r'class="example">([^<]+)<', page), suggested[1:])
            self.assertIn("You could also ask", page)
            self.assertIn('placeholder="Ask a follow-up"', page)

    # 6. The lock is explained
    def test_the_lock_is_explained_in_the_same_way_for_every_name(self):
        for name in ("service", "leaver", "nobody"):
            with self.subTest(name):
                client = self.client()
                pages = [html.unescape(client.post("/sign-in", data={"name": name, "password": "wrong"}).text) for _ in range(6)]
                self.assertEqual([REFUSED in page for page in pages], [True] * 4 + [False] * 2)
                self.assertEqual([LOCKED in page for page in pages], [False] * 4 + [True] * 2)
                self.now += 15 * 60 + 1
                self.assertIn(REFUSED, html.unescape(client.post("/sign-in", data={"name": name, "password": "wrong"}).text))

    def test_a_closed_account_with_its_right_password_is_locked_too(self):
        client = self.client()
        pages = [html.unescape(client.post("/sign-in", data={"name": "leaver", "password": self.passwords["leaver"]}).text)
                 for _ in range(5)]
        self.assertEqual([LOCKED in page for page in pages], [False] * 4 + [True])

    # 7. Earlier questions
    def test_the_same_question_is_listed_once_with_its_newest_answer(self):
        client = self.client("service")
        for question in (QUESTION, "What is a complaint?", QUESTION.lower() + " "):
            page = self.ask(client, question)
        listed = re.findall(r'class="old" href="/ask\?earlier=(\d+)">([^<]+)<', page)
        self.assertEqual(listed, [("3", QUESTION.lower()), ("2", "What is a complaint?")])
        self.assertEqual(self.client("admin").get("/admin/questions").text.lower().count(QUESTION.lower()), 2)

    def test_the_icon_of_the_app_needs_no_sign_in(self):
        self.assertIn('<link rel="icon" href="/favicon.ico">', self.client().get("/ask").text)
        self.assertEqual(self.client().get("/favicon.ico").content[:4], b"\0\0\1\0")


if __name__ == "__main__":
    unittest.main()
