import html
import re
import tempfile
import threading
import time
import unittest
from pathlib import Path

import helpers
from fastapi.testclient import TestClient

from app import accounts, answering, askpage, library, main


class AskPage(unittest.TestCase):
    """The model is replaced here. The real one is tested in test_answering.py."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.library = library.Library(Path(folder.name), lambda texts: [[1.0, 0.0] for _ in texts])
        self.sent = []
        self.reply = "- [1] Product: Stocks and Shares ISA; Paid within: 3 working days\nAnswer: Three days."
        self.model_now = None
        self.accounts = accounts.Accounts(self.library.database)
        self.app = main.create_app(self.library, self.accounts, ai=helpers.FakeGemma(self.model))
        self.passwords = dict(helpers.passwords_on(TestClient(self.app).post("/set-up").text))
        self.client = self.browser("service")

    def browser(self, name):
        client = TestClient(self.app)
        client.post("/sign-in", data={"name": name, "password": self.passwords[name]})
        return client

    def model(self, messages, start):
        self.sent.append(messages[1]["content"])
        if self.model_now:
            return self.model_now(messages, start)
        if isinstance(self.reply, Exception):
            raise self.reply
        facts, _, text = self.reply.partition("Answer:")
        return text if "Answer:" in start else facts

    def add(self, *names):
        for name in names:
            self.library.add(name, (helpers.LIBRARY / name).read_bytes())
        self.library.finish_reading()
        access = accounts.restricted_documents(main.STAFF)
        for doc in self.library.documents():
            self.library.set_access(doc["id"], access.get(doc["number"], [library.EVERYONE]))

    def ask(self, question):
        return self.client.post("/ask", data={"question": question}).text

    def test_shows_question_answer_and_all_four_source_details(self):
        self.add("11 Withdrawals procedure.docx")
        page = self.ask("How long do <b>withdrawals</b> take?")
        self.assertIn("How long do &lt;b&gt;withdrawals&lt;/b&gt; take?", page)
        self.assertIn("Three days.", page)
        source = re.search(r'<a class="source".*?</a>', page, re.S).group()
        for words in ("11", "Withdrawals procedure", "Version 4", "3 March 2026"):
            self.assertIn(f">{words}<", source)
        self.assertRegex(source, r'<span class="sec">[^<]+</span>')
        self.assertEqual(len(self.sent), 1)  # the simpler method asks the model once

    def test_restricted_and_unread_documents_are_left_out(self):
        self.add("08 New product launch plan.pptx", "20 Reporting suspicious activity.docx",
                 "24 Project list and budgets.xlsx")
        self.library.add("15 Service standards.xlsx", (helpers.LIBRARY / "15 Service standards.xlsx").read_bytes())
        page = self.ask("What is the budget for the launch, and what are the standards after an internal report?")
        self.assertIn(answering.RESTRICTED, page)
        self.assertEqual(self.sent, [])

    def test_a_new_file_is_not_used_before_anyone_can_choose_who_sees_it(self):
        import docx
        import io
        new = docx.Document()
        new.add_paragraph("The withdrawal limit is one million pounds.")
        out = io.BytesIO()
        new.save(out)
        self.library.add("new.docx", out.getvalue())
        self.library.finish_reading()
        self.ask("What is the withdrawal limit?")
        self.assertEqual(self.sent, [])

    def test_question_is_500_characters_at_most(self):
        self.add("11 Withdrawals procedure.docx")
        self.ask("x" * 501)
        self.ask("   ")
        self.assertEqual(self.sent, [])
        self.ask("x" * 500)
        self.assertTrue(self.sent)
        self.assertIn('maxlength="500"', self.client.get("/ask").text)

    def test_says_so_when_ollama_is_not_running(self):
        self.add("11 Withdrawals procedure.docx")
        self.reply = OSError("off")
        answer = self.ask("How long does a withdrawal take?").split('<section id="result"')[1].split("</section>")[0]
        self.assertIn("The assistant is not available. Please tell the Admin.", answer)

    def test_the_panel_shows_the_exact_words_of_the_document(self):
        self.add("11 Withdrawals procedure.docx")
        page = self.ask("Who approves a withdrawal?")
        lines = [html.unescape(line) for line in re.findall(r'<p class="line(?: used)?">(.*?)</p>', page)]
        document = "\n".join(p["text"] for p in self.library.passages(self.library.documents()[0]["id"]))
        self.assertTrue(lines)
        for line in lines:
            self.assertIn(line, document)

    def test_only_the_lines_that_the_answer_uses_are_marked(self):
        rows = ["Task: Answer a phone call; Time: Within 60 seconds; Target: 85%",
                "Task: Answer an email; Time: Within 1 working day; Target: 90%",
                "Task: Send a letter; Time: Within 3 working days; Target: 90%"]

        def marked(answer):
            return askpage.used_lines(rows, answer)
        self.assertEqual(marked("You should answer a phone call within 60 seconds."), rows[:1])
        self.assertEqual(marked("Answer an email within 1 working day, and send a letter within 3 working days."), rows[1:])
        self.assertEqual(marked("Nobody knows."), [])
        source = {"document_id": 1, "name": "15 Service standards", "section": "Standards", "version": "1",
                  "date": "5 January 2026", "text": "\n".join(rows)}
        page = askpage.panel_part(answering.Answer("You should answer a phone call within 60 seconds.", [source]), {1})
        self.assertEqual(re.findall(r'<p class="line used">(.*?)</p>', page), rows[:1])
        self.assertEqual(re.findall(r'<p class="line">(.*?)</p>', page), rows[1:])

    def test_the_button_opens_the_original_file(self):
        self.add("11 Withdrawals procedure.docx")
        page = self.ask("Who approves a withdrawal?")
        address = re.search(r'href="([^"]+)"[^>]*>Open full document<', page).group(1)
        self.assertEqual(self.client.get(address).content, (helpers.LIBRARY / "11 Withdrawals procedure.docx").read_bytes())

    def test_three_examples_for_the_team_and_a_general_one_before_and_after_a_question(self):
        start = self.client.get("/ask").text
        self.assertEqual(len(re.findall('class="example"', start)), 4)
        self.assertIn("Ask about anything in the company documents", start)
        self.assertNotIn("Do not type client names", start)
        page = self.ask("What is the balance of client FW1001?")
        self.assertEqual(len(re.findall('class="example"', page)), 4)
        self.assertNotIn("Do not type client names", page)

    def test_every_team_has_its_own_three_examples(self):
        teams = {row["team"] for row in map(self.accounts.get, self.passwords) if row}
        self.assertEqual(set(main.EXAMPLES), teams)
        self.assertEqual({len(set(questions)) for questions in main.EXAMPLES.values()}, {3})

    def test_documents_that_disagree_are_shown_side_by_side(self):
        self.add("11 Withdrawals procedure.docx", "23 Workshop notes withdrawal limit.docx")
        sources = [{**self.library.passages(d["id"])[1], "name": d["name"]} for d in reversed(self.library.documents())]
        rules = [f"{s['name']}, {s['date']}: Rule {n}" for n, s in enumerate(sources)]
        page = main.askpage.answer_part(answering.Answer(
            "\n\n".join([answering.DISAGREE, *rules, "The newer one is that."]), sources))
        self.assertEqual(re.findall(r'class="rule( newer)?"', page), [" newer", ""])
        self.assertIn("Rule 1", page)

    def progress(self, client, ticket):
        return client.get(f"/ask/progress/{ticket}").json()["state"]

    def wait_for(self, client, ticket, state):
        for _ in range(200):
            if self.progress(client, ticket) == state:
                return
            time.sleep(0.02)
        self.fail(f"Never {state}: {self.progress(client, ticket)}")

    def test_a_second_question_waits_and_gets_its_own_answer(self):
        self.add("11 Withdrawals procedure.docx")
        go_on, pages = threading.Event(), {}
        self.addCleanup(go_on.set)

        def slow(messages, start):
            go_on.wait(10)
            return "First answer." if "first" in messages[1]["content"].rsplit("Question:", 1)[1] else "Second answer."
        self.model_now = slow
        other = self.browser("newbusiness")

        def ask(client, word):
            pages[word] = client.post("/ask", data={"question": f"The {word} withdrawal?", "ticket": word}).text
        threads = [threading.Thread(target=ask, args=pair) for pair in ((self.client, "first"), (other, "second"))]
        threads[0].start()
        self.wait_for(self.client, "first", "Writing the answer")
        threads[1].start()
        self.wait_for(other, "second", "Another question is being answered. Yours is next.")
        self.assertEqual(self.progress(other, "first"), "")  # nobody sees the question of another person
        go_on.set()
        for thread in threads:
            thread.join(10)
        self.assertIn("First answer.", pages["first"])
        self.assertIn("Second answer.", pages["second"])
        self.assertNotIn("Second answer.", pages["first"])

    def test_a_stopped_question_gives_no_answer_and_frees_the_queue(self):
        self.add("11 Withdrawals procedure.docx")
        go_on, pages = threading.Event(), []
        self.addCleanup(go_on.set)
        self.model_now = lambda messages, start: go_on.wait(10) and "An answer."
        thread = threading.Thread(target=lambda: pages.append(
            self.client.post("/ask", data={"question": "How long?", "ticket": "one"}).text))
        thread.start()
        self.wait_for(self.client, "one", "Writing the answer")
        self.client.post("/ask/stop/one")
        go_on.set()
        thread.join(10)
        self.assertNotIn("An answer.", pages[0])
        self.assertIn("An answer.", self.ask("How long now?"))

    def test_earlier_questions_are_the_persons_own(self):
        self.add("11 Withdrawals procedure.docx")
        self.ask("How long do <i>withdrawals</i> take?")
        other = self.browser("newbusiness")
        self.assertNotIn("withdrawals", other.get("/ask").text)
        address = re.search(r'href="(/ask\?earlier=\d+)"[^>]*>How long do &lt;i&gt;withdrawals', self.client.get("/ask").text).group(1)
        page = self.client.get(address).text
        self.assertIn("Three days.", page)
        self.assertIn('<p class="line', page)
        self.assertNotIn("Three days.", other.get(address).text)

    def test_an_earlier_answer_is_hidden_when_access_has_ended(self):
        self.add("20 Reporting suspicious activity.docx")
        analyst = self.browser("amlanalyst")
        self.reply = "Answer: A secret step."
        analyst.post("/ask", data={"question": "What are the steps?"})
        address = re.search(r'href="(/ask\?earlier=\d+)"', analyst.get("/ask").text).group(1)
        self.assertIn("A secret step.", analyst.get(address).text)
        for change in (lambda: self.accounts.change("amlanalyst", team="Customer Services"),
                       lambda: (self.accounts.change("amlanalyst", team="Compliance"),
                                self.library.remove(self.library.documents()[0]["id"]))):
            change()
            page = analyst.get(address).text
            self.assertIn(answering.RESTRICTED, page)
            self.assertNotIn("A secret step.", page)
            self.assertNotIn("Reporting suspicious activity", page)

    def next_question(self, client, page, question):
        """Asks from a page that is open, as a browser does."""
        conversation = re.search(r'name="conversation" value="([^"]*)"', page).group(1)
        return client.post("/ask", data={"question": question, "conversation": conversation}).text

    def last_asked(self):
        return self.sent[-1].rsplit("Question: ", 1)[1]

    def test_a_follow_up_uses_the_last_three_questions_of_the_conversation(self):
        self.add("11 Withdrawals procedure.docx")
        used = []
        self.app = main.create_app(self.library, self.accounts, ai=helpers.FakeGemma(
            self.model, full_question=lambda question, earlier, part: used.append(earlier) or "How long does a bonus withdrawal take?"))
        client = self.browser("service")
        page = client.get("/ask").text
        for word in ("first", "second", "third", "fourth"):
            page = self.next_question(client, page, f"Who approves the {word} withdrawal of a new client?")
        self.assertEqual(used, [])
        page = self.next_question(client, page, "And a bonus?")
        self.assertEqual(used, [[f"Who approves the {word} withdrawal of a new client?" for word in ("second", "third", "fourth")]])
        self.assertEqual(self.last_asked(), "How long does a bonus withdrawal take?")
        self.assertIn('<h1 class="asked">And a bonus?</h1>', page)  # the person sees their own words

    def test_new_question_forgets_the_conversation(self):
        self.add("11 Withdrawals procedure.docx")
        page = self.ask("How long does a withdrawal take?")
        address = re.search(r'href="([^"]+)">New question<', page).group(1)
        sent = len(self.sent)
        page = self.next_question(self.client, self.client.get(address).text, "And a bonus?")
        self.assertIn("Please type the full question.", page)
        self.assertEqual(len(self.sent), sent)
        page = self.next_question(self.client, page, "And a bonus?")  # the short question is not kept either
        self.assertIn("Please type the full question.", page)

    def test_a_follow_up_on_an_earlier_question_that_was_opened(self):
        self.add("11 Withdrawals procedure.docx")
        self.ask("How long does a withdrawal take?")
        address = re.search(r'href="(/ask\?earlier=\d+)"', self.client.get("/ask").text).group(1)
        self.next_question(self.client, self.client.get(address).text, "And a bonus?")
        self.assertEqual(self.last_asked(), "How long does a withdrawal take? And a bonus?")

    def test_a_question_of_another_person_is_never_used(self):
        self.add("11 Withdrawals procedure.docx")
        page = self.ask("How long does a withdrawal take?")
        self.assertIn("Please type the full question.", self.next_question(self.browser("newbusiness"), page, "And a bonus?"))

    def test_a_follow_up_does_not_use_an_answer_that_the_person_can_no_longer_open(self):
        self.add("20 Reporting suspicious activity.docx")
        analyst = self.browser("amlanalyst")
        page = analyst.post("/ask", data={"question": "What are the secret steps?"}).text
        self.assertNotIn("Please type the full question.", self.next_question(analyst, page, "And a bonus?"))
        self.accounts.change("amlanalyst", team="Customer Services")
        self.assertIn("Please type the full question.", self.next_question(analyst, page, "And a bonus?"))


if __name__ == "__main__":
    unittest.main()
