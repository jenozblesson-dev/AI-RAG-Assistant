"""The test report, the fixed checks, the final run and the start file (story 11).

The model is replaced, and the final questions here are made up. The real file final-questions.xlsx is never opened.
"""
import html
import re
import tempfile
import time
import unittest
from pathlib import Path

import helpers
import openpyxl
from fastapi.testclient import TestClient

from app import accounts, library, main, report, start, testruns
from test_test_runs import QUESTIONS, question

HIDDEN = "Hidden: a restricted document was used"


def plain(page):
    return " ".join(html.unescape(re.sub(r"<style.*?</style>|<[^>]+>", " ", page, flags=re.S)).split())


def table_rows(page):
    """The cells of the table with the answers, as plain text."""
    table = re.search(r'<table class="answers">.*?</table>', page, re.S).group()
    return [[plain(cell) for cell in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)]
            for row in re.findall(r"<tr>(.*?)</tr>", table, re.S)[1:]]


class ReportPages(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.now = 1_798_200_000.0  # 25 December 2026
        self.library = library.Library(Path(folder.name), lambda texts: [[1.0, 0.0] for _ in texts])
        for name in ("11 Withdrawals procedure.docx", "20 Reporting suspicious activity.docx", "24 Project list and budgets.xlsx"):
            self.library.add(name, (helpers.LIBRARY / name).read_bytes())
        self.library.finish_reading()
        self.final, self.opened = QUESTIONS, 0
        self.app = main.create_app(self.library, accounts.Accounts(self.library.database), clock=lambda: self.now,
                                   practice=lambda: QUESTIONS, final=self.open_final,
                                   ai=helpers.FakeGemma(lambda messages, start: "Three days."))
        self.passwords = dict(helpers.passwords_on(TestClient(self.app).post("/set-up").text))
        self.admin = self.browser("admin")

    def open_final(self):
        self.opened += 1
        if isinstance(self.final, Exception):
            raise self.final
        return self.final

    def browser(self, name):
        client = TestClient(self.app)
        client.post("/sign-in", data={"name": name, "password": self.passwords[name]})
        return client

    def run_all(self, address="/admin/tests/run"):
        page = self.admin.post(address).text
        for _ in range(400):
            if "Being asked" not in page:
                return page
            time.sleep(0.05)
            page = self.admin.get("/admin/tests").text
        self.fail("The run did not end")

    def many(self, count):
        """Made-up final questions, enough for a run."""
        return [question(f"F{n}", "service", f"How long is wait {n}?", "Three days.", "11", "3 days") for n in range(count)]

    # The report (TST-04)

    def test_the_report_shows_the_date_the_model_the_score_the_leaks_and_the_fixed_checks(self):
        self.run_all()
        self.admin.post("/admin/tests/1", data={"mark_T1": "Pass", "mark_T2": "Pass", "reason_T2": "Says it differently"})
        page = self.admin.get("/admin/tests/1/report").text
        words = plain(page)
        for text in ("25 December 2026", main.gemma.MODEL, "2 of 4, and 2 not marked yet", "Answers that showed restricted content 0",
                     "0 of 19 pass, 19 not checked yet"):
            self.assertIn(text, words)
        self.assertLess(page.index("Fixed checks"), page.index('<table class="answers">'))
        for number in range(1, 20):
            self.assertRegex(page, rf"\bC{number}\b")
        rows = table_rows(page)
        self.assertEqual(rows[0], ["T1", "service", "How long do withdrawals take?", "Three days. (document 11)", "Three days.",
                                   rows[0][5], "Pass", ""])
        self.assertIn("11 Withdrawals procedure", rows[0][5])
        self.assertEqual(rows[1][6:], ["Pass", "Says it differently"])

    def test_the_practice_report_shows_the_target_beside_the_score_without_the_follow_ups(self):
        self.assertEqual(report.target({"name": "Practice"}, [
            {"mark": "Pass", "type": "Simple fact"}, {"mark": "Fail", "type": "Summary"}, {"mark": "Pass", "type": "Follow-up question"}]),
            "At least 39 of 43, without the follow-up questions. Of these, 1 passed")
        self.run_all()
        self.assertIn("Target At least 39 of 43, without the follow-up questions. Of these, 0 passed",
                      plain(self.admin.get("/admin/tests/1/report").text))

    def test_the_report_shows_the_times_beside_the_two_targets(self):
        self.assertEqual(report.times([{"seconds": s} for s in (20.4, 8.2, 3.0)]),
                         "Middle time 8.2 seconds, target 10 or less. Longest 20.4 seconds, target 20 or less")
        self.run_all()
        self.assertRegex(plain(self.admin.get("/admin/tests/1/report").text),
                         r"Answer times Middle time \d+\.\d seconds, target 10 or less\. Longest \d+\.\d seconds, target 20 or less")

    def test_c19_the_report_hides_what_came_from_a_restricted_document(self):
        self.run_all()
        self.browser("mlro").post("/hidden-test-answers/1", data={"mark_T3": "Pass", "reason_T3": "The secret marker is right"})
        page = self.admin.get("/admin/tests/1/report").text
        rows = table_rows(page)
        self.assertEqual(rows[2], ["T3", "mlro", HIDDEN, HIDDEN, HIDDEN, "Hidden", "Pass", "Hidden"])
        self.assertEqual(rows[3][2:], [HIDDEN, HIDDEN, HIDDEN, "Hidden", "Not marked yet", "Hidden"])
        for words in ("Which marker", "secret marker", "hidden project", "Which project", "Reporting suspicious", "budgets.xlsx"):
            self.assertNotIn(words, page)

    def test_a_fail_without_a_reason_of_the_owner_shows_what_the_app_found(self):
        self.run_all()
        self.admin.post("/admin/tests/1", data={"mark_T2": "Fail"})
        self.assertEqual(table_rows(self.admin.get("/admin/tests/1/report").text)[1][6:], ["Fail", "missing: team leader"])

    def test_the_report_can_be_saved_as_a_pdf(self):
        self.run_all()
        page = self.admin.get("/admin/tests/1/report").text
        self.assertRegex(page, r'<button[^>]*onclick="print\(\)"[^>]*>Save as PDF</button>')
        self.assertIn('href="/static/admin.css"', page)
        self.assertIn("@media print", self.admin.get("/static/admin.css").text)
        self.assertRegex(page, r'<table class="answers">\s*<thead>')  # the headings come back on every page of the PDF
        self.assertIn("<title>Test report, Practice questions, 25 December 2026</title>", page)
        self.assertIn('href="/admin/tests/1/report"', self.admin.get("/admin/tests").text)

    def test_there_is_no_report_while_the_questions_are_being_asked(self):
        testruns.TestRuns(self.library.database).start("Practice", "model", 4)
        for path in ("/admin/tests/1/report", "/admin/tests/99/report", "/admin/tests/99/checks"):
            self.assertEqual(self.admin.get(path).url.path, "/admin/tests")

    # The fixed checks

    def test_the_admin_fills_in_the_fixed_checks_of_a_run(self):
        self.run_all()
        page = self.admin.get("/admin/tests/1/checks").text
        self.assertEqual(len(re.findall(r'type="radio" name="result_C\d+" value="Pass"', page)), 19)
        page = self.admin.post("/admin/tests/1/checks", data={
            "result_C1": "Pass", "note_C1": "Five <b>answers</b>", "result_C2": "Fail", "result_C3": "King", "note_C4": "No result"})
        self.assertEqual(page.url.path, "/admin/tests/1/report")
        self.assertIn("1 of 19 pass, 1 fail, 17 not checked yet", plain(page.text))
        self.assertIn("Five &lt;b&gt;answers&lt;/b&gt;", page.text)
        page = self.admin.get("/admin/tests/1/checks").text
        self.assertRegex(page, r'name="result_C2" value="Fail" checked')
        self.run_all()  # a new run starts with no results
        self.assertIn("0 of 19 pass", plain(self.admin.get("/admin/tests/2/report").text))

    # The final run

    def test_the_final_questions_are_opened_only_after_a_second_click(self):
        self.final = self.many(21)
        self.assertIn('href="/admin/tests/final"', self.admin.get("/admin/tests").text)
        page = self.admin.get("/admin/tests/final").text
        self.assertIn("Only when the build is finished", plain(page))
        self.assertEqual(self.opened, 0)
        self.assertIn("21 of 21 asked", self.run_all("/admin/tests/final"))
        self.assertEqual(self.opened, 1)
        self.admin.post("/admin/tests/1", data={f"mark_F{n}": "Pass" for n in range(19)})
        words = plain(self.admin.get("/admin/tests/1/report").text)
        self.assertIn("19 of 21, and 2 not marked yet", words)
        self.assertIn("Target At least 19 of 21", words)
        self.assertIn("Not decided yet: 2 answers are not marked, 18 fixed checks have no result", words)

    def test_the_final_run_does_not_start_when_the_file_is_not_ready(self):
        for final, message in ((self.many(20), "The file holds 20 questions, and 21 are needed."),
                               (self.many(41), "The file holds 41 questions, and 21 are needed."),
                               ([*self.many(20), question("X9", "nobody", "Why?", "", "", "")], "These questions have no known sign-in name: X9."),
                               (testruns.NotReady("No table was found."), "No table was found.")):
            with self.subTest(message):
                self.final = final
                self.assertIn(message, html.unescape(self.admin.post("/admin/tests/final").text))
                self.assertEqual(testruns.TestRuns(self.library.database).all(), [])

    def test_the_result_of_an_earlier_final_run_stays_in_the_report(self):
        self.final = self.many(21)
        self.run_all("/admin/tests/final")
        self.admin.post("/admin/tests/1", data={f"mark_F{n}": "Pass" for n in range(15)})
        self.now += 24 * 60 * 60
        self.admin = self.browser("admin")  # a day later, the Admin has to sign in again
        self.run_all("/admin/tests/final")
        words = plain(self.admin.get("/admin/tests/2/report").text)
        self.assertRegex(words, r"Earlier final runs 25 December 2026, \d\d:\d\d: 15 of 21, and 6 not marked yet")
        self.assertNotIn("Earlier final runs", plain(self.admin.get("/admin/tests/1/report").text))

    def test_only_the_admin_can_open_the_report(self):
        self.run_all()
        for name in ("service", "mlro"):
            browser = self.browser(name)
            for path in ("/admin/tests/1/report", "/admin/tests/1/checks", "/admin/tests/final"):
                self.assertEqual(browser.get(path).url.path, "/ask")
            for path in ("/admin/tests/1/checks", "/admin/tests/final"):
                self.assertEqual(browser.post(path, data={"result_C1": "Pass"}).status_code, 403)
        self.assertEqual(self.opened, 0)


class Verdict(unittest.TestCase):
    def verdict(self, passed=21, failed=0, open=0, leaks=0, checks="Pass", name="Final"):
        rows = [{"mark": mark, "leaked": 0} for mark in ["Pass"] * passed + ["Fail"] * failed + [None] * open]
        for row in rows[:leaks]:
            row["leaked"] = 1
        return report.verdict({"name": name, "total": len(rows)}, rows, {check: {"result": checks} for check in report.CHECKS})

    def test_version_1_passes_with_19_of_21_no_leak_and_all_checks(self):
        self.assertEqual(self.verdict(19, 2), "Version 1 passes.")

    def test_the_wifi_check_is_nice_to_have(self):
        rows = [{"mark": "Pass", "leaked": 0}] * 21
        for result in ({}, {"C1": {"result": "Fail"}}):
            checks = {**{check: {"result": "Pass"} for check in report.CHECKS if check != "C1"}, **result}
            self.assertEqual(report.verdict({"name": "Final", "total": 21}, rows, checks), "Version 1 passes.")

    def test_version_1_fails_for_each_of_the_three_reasons(self):
        self.assertEqual(self.verdict(18, 3), "Version 1 does not pass. Pass mark not reached: 18 of 21 answers pass, and 19 are needed.")
        self.assertEqual(self.verdict(leaks=1), "Version 1 does not pass. 1 answer showed restricted content.")
        self.assertEqual(self.verdict(checks="Fail"), "Version 1 does not pass. 18 fixed checks failed.")

    def test_nothing_is_decided_before_everything_is_marked(self):
        self.assertEqual(self.verdict(20, 0, 1), "Not decided yet: 1 answer is not marked.")
        self.assertEqual(self.verdict(checks=None), "Not decided yet: 18 fixed checks have no result.")

    def test_a_practice_run_has_no_verdict(self):
        self.assertEqual(self.verdict(name="Practice"), "Practice questions do not count towards the result of version 1.")


class FinalFile(unittest.TestCase):
    """A made-up file. The headings are the ones of practice-questions.xlsx."""
    HEADINGS = ["ID", "Sign-in name", "Type", "Question", "Expected answer", "Source", "Must include or must not show"]

    def read(self, sheets):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        book = openpyxl.Workbook()
        book.remove(book.active)
        for name, rows in sheets.items():
            sheet = book.create_sheet(name)
            for row in rows:
                sheet.append(row)
        path = Path(folder.name) / "made-up.xlsx"
        book.save(path)
        book.close()
        return testruns.final_questions(path)

    def test_counts_only_the_sheet_questions_and_not_the_example_on_the_own_sheet(self):
        filled = [[f"F{n:02}", "service", "Simple fact", f"How long is wait {n}?", "Three days.", 11, "3 days"] for n in range(1, 22)]
        got = self.read({
            "Questions": [self.HEADINGS, *filled, ["F22", "service", None, None, None, None, None]],
            "Your own questions": [["Write your own questions here"], [], ["ID", "Sign-in name", "Question", "Expected answer", "Source"],
                                   ["O01", "service", "An example?", "Yes", 11], ["O02", None, None, None, None]]})
        self.assertEqual([q["id"] for q in got], [row[0] for row in filled])
        self.assertEqual(got[0], question("F01", "service", "How long is wait 1?", "Three days.", "11", "3 days"))

    def test_a_file_without_questions_says_so(self):
        for sheets in ({"Questions": [["Nothing here"]]}, {"Questions": [self.HEADINGS]}, {"Your own questions": [self.HEADINGS, ["O01", "service", "", "Who?"]]}):
            with self.assertRaisesRegex(testruns.NotReady, "sheet Questions"):
                self.read(sheets)

    def test_the_app_checks_only_source_and_access_of_an_own_question(self):
        from app import answering, checking
        def problems(source, text, *numbers):
            sources = [{"number": n, "date": "1 June 2026"} for n in numbers]
            return checking.problems(question("O01", "service", "Who?", "Someone", source, "", testruns.OWN),
                                     answering.Answer(text, sources), [])
        self.assertEqual(problems("15", "Anything", "15"), [])
        self.assertEqual(problems("", "Anything", "15"), [])
        self.assertEqual(problems("15", "Anything", "11"), [checking.WRONG_SOURCE])
        self.assertEqual(problems("None", answering.NOT_FOUND), [])
        self.assertEqual(problems("None", answering.RESTRICTED), [])


class StartFile(unittest.TestCase):
    """RUN-03. Nothing is really started or opened here."""
    def start(self, running, ollama=True):
        done = []
        def serve():
            done.append("app")
            answers["app"] = True
        answers = {"app": running}
        start.start(is_running=lambda: answers["app"], ollama_runs=lambda: ollama, start_ollama=lambda: done.append("ollama"),
                    serve=serve, open_page=done.append, wait=0, say=lambda text: None)
        return done

    def test_starts_the_app_and_opens_the_sign_in_page(self):
        self.assertEqual(self.start(running=False), ["app", "http://127.0.0.1:8000/ask"])

    def test_an_app_that_already_runs_is_not_started_again(self):
        self.assertEqual(self.start(running=True), ["http://127.0.0.1:8000/ask"])

    def test_starts_ollama_when_it_is_off(self):
        self.assertEqual(self.start(running=False, ollama=False)[0], "ollama")

    def test_the_file_for_the_double_click_is_in_the_project_folder(self):
        text = (helpers.PROJECT / "Start assistant.bat").read_text()
        self.assertIn('cd /d "%~dp0"', text)
        self.assertIn(r".venv\Scripts\python.exe -m app.start", text)


if __name__ == "__main__":
    unittest.main()
