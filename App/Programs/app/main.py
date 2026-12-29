"""The web app: every address, who may open it, and what it does. The look of the pages is in askpage.py and pages.py."""
import logging
import re
import secrets
import threading
import time
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta
from html import escape
from pathlib import Path

from fastapi import Depends, FastAPI, Form, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from app import accounts, answering, askpage, changes, followup, gemma, general, library, pages, problems, reading, record, report, testruns

DATA = Path(__file__).resolve().parent.parent / "data"

STAFF = DATA.parent.parent / "Shared" / "staff-accounts.xlsx"
SIGNED_OUT_AFTER = 30 * 60  # seconds without activity

REFUSED = "The sign-in name or password is not correct."
LOCKED = "Sign-in with this name is locked for 15 minutes, because of five wrong passwords. Try again later."
ENDED = "You are signed out. This happens after 30 minutes without activity, and when the assistant was started again."
NOT_AVAILABLE = "The assistant is not available. Please tell the Admin."
MLRO = "Money Laundering Reporting Officer (MLRO)"
READS_HIDDEN_ANSWERS = (MLRO, "Lead Business Analyst")

NOT_OPEN = "I can't find this in the documents that are open without signing in. Sign in to search all the documents your team can open."
OPEN_WITHOUT_SIGN_IN = ("01", "02", "03", "04", "05", "06", "07", "15", "18", "21")  # the numbers of the documents, at set-up
GUEST = {"name": library.GUEST, "person": "", "job": "", "team": library.GUEST}

WAITING = "Another question is being answered. Yours is next."
READING, SEARCHING, WRITING = "Reading the question", "Searching the documents", "Writing the answer"
STOPPED = "Stopped by the person"

EXAMPLES = {
    "Customer Services": ["What do I check before I pay a withdrawal?", "How fast should we answer a phone call?",
                          "What can I offer a client who finds our letters hard to read?"],
    "New Business": ["What papers do I need from two people who open a joint account?", "Who can open a Personal Pension?",
                     "When do we stop taking on a new client?"],
    "Compliance": ["What events start an early client review?", "Which countries have a high risk rating?",
                   "What do I do when a client's name is similar to a name on the sanctions list?"],
    "Change": ["What are the stages of a change?", "What does the business analyst do in a change?",
               "What do we check before a change goes live?"],
    "Product and Marketing": ["Who approves an advert before it is published?", "Can we show past results in an advert?",
                              "What is the yearly charge on 250,000 pounds in an Investment Account?"],
    "Admin": ["Can I use AI tools with client data?", "How do I claim my travel costs?", "How many days of holiday do I get?"]}

GUEST_EXAMPLES = ["How many days of holiday do I get?", "How do I claim my travel costs?", "Who do I tell about a lost laptop?",
                  "Who can open a Personal Pension?"]

TEAMS = list(EXAMPLES)


class SignInNeeded(Exception):
    pass


class Stopped(Exception):
    pass


class Watched:
    """The AI model, and a function that is called just before the model writes."""
    def __init__(self, ai, before_writing):
        self.ai = ai
        self.before_writing = before_writing

    def __getattr__(self, name):
        return getattr(self.ai, name)

    def write(self, messages, start):
        self.before_writing()
        return self.ai.write(messages, start)


class NotAllowed(Exception):
    pass


def create_app(lib, staff, retry_seconds=5, ai=gemma.Gemma(), clock=time.time, practice=testruns.practice_questions,
               final=testruns.final_questions):
    messages = []
    tests = testruns.TestRuns(lib.database, clock)
    tests.stop_unfinished()
    test_message = []
    one_test_run = threading.Lock()
    one_question = threading.Lock()  # the laptop can answer one question at a time
    jobs = {}  # {ticket of a question that is being answered: who asked, how far it is, and if it was stopped}
    asked = record.Record(lib.database, clock)
    reported = problems.Problems(lib.database, clock)
    access_changes = changes.AccessChanges(lib.database, clock)
    signed_in = {}  # {secret in the browser's cookie: [sign-in name, time of the last activity]}
    guests = {}  # {secret in the browser's cookie: the numbers of the questions that this browser asked without signing in}
    stopping, new_files = threading.Event(), threading.Event()

    def keep_reading():
        while not stopping.is_set():
            try:
                lib.finish_reading()
                new_files.wait()
                new_files.clear()
            except Exception:  # most often Ollama is not running, so try again soon
                logging.exception("The files could not be read. Is Ollama running? Trying again.")
                stopping.wait(retry_seconds)

    @asynccontextmanager
    async def lifespan(app):
        reader = threading.Thread(target=keep_reading, daemon=True)
        reader.start()
        yield
        stopping.set()
        new_files.set()
        reader.join(10)

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.mount("/static", StaticFiles(directory=askpage.STATIC))

    def person(request: Request):
        """The person as the account is now, so a change of team or a closed account counts at once."""
        key = request.cookies.get("signed_in")
        name, last = signed_in.get(key, (None, 0))
        account = staff.get(name) if name and clock() - last <= SIGNED_OUT_AFTER else None
        if not account:
            signed_in.pop(key, None)
            raise SignInNeeded
        signed_in[key] = [name, clock()]
        return account

    def visitor(request: Request):
        """The signed-in person, or a person who is not signed in. That person has only the questions of their own browser."""
        try:
            return person(request)
        except SignInNeeded:
            if not staff.are_set_up():
                raise
            return {**GUEST, "own": guests.get(request.cookies.get("guest"), set())}

    def guest(account):
        return account["team"] == library.GUEST

    def own(entry, account):
        return entry["name"] == account["name"] and (not guest(account) or entry["id"] in account["own"])

    def open_documents_once():
        """A library from before the app could be used without signing in gets its open documents, one time only."""
        if staff.are_set_up() and lib.first_time("open without sign-in"):
            for doc in lib.documents():
                if library.EVERYONE in doc["access"] and doc["number"] in OPEN_WITHOUT_SIGN_IN:
                    lib.set_access(doc["id"], [library.EVERYONE, library.GUEST])

    open_documents_once()

    def admin_only(account=Depends(person)):
        if account["team"] != "Admin":
            raise NotAllowed
        return account

    def hidden_answers_only(account=Depends(person)):
        if account["job"] not in READS_HIDDEN_ANSWERS:
            raise NotAllowed("Only the MLRO and the Lead Business Analyst can open this page.")
        return account

    def mlro_only(account=Depends(person)):
        if account["job"] != MLRO:
            raise NotAllowed("Only the MLRO can open this page.")
        return account

    def links_for(account):
        """The menu at the left: the pages that this person can open."""
        links = [("/ask", "Ask"), *(pages.TABS if account["team"] == "Admin" else ())]
        links += [("/access-changes", "Access changes")] * (account["job"] == MLRO)
        links += [("/hidden-test-answers", "Hidden test answers")] * (account["job"] in READS_HIDDEN_ANSWERS)
        return links

    def message_page(title, message, status, account=None):
        body = f'<h1>{title}</h1>\n<p>{escape(message)}</p>\n<p><a href="/ask">Back to Ask</a></p>\n'
        return HTMLResponse(pages.page(title, body, account, links_for(account) if account else ()), status_code=status)

    def admin_page(account, tab, body, refresh=0):
        return pages.page(f"Admin: {tab}", body, account, links_for(account), tab, refresh)

    @app.exception_handler(SignInNeeded)
    def sign_in_needed(request, error):
        return RedirectResponse("/sign-in" if staff.are_set_up() else "/set-up", status_code=303)

    @app.exception_handler(NotAllowed)
    def not_allowed(request, error):
        if request.method == "GET" and not str(error):
            return RedirectResponse("/ask", status_code=303)
        return message_page("Not allowed", str(error) or "Only the Admin can do this.", 403)

    @app.get("/")
    def start(account=Depends(visitor)):
        return RedirectResponse("/ask", status_code=303)

    @app.get("/set-up", response_class=HTMLResponse)
    def set_up_page():
        if staff.are_set_up():
            return RedirectResponse("/sign-in", status_code=303)
        return pages.page("Set up", pages.SET_UP)

    @app.post("/set-up", response_class=HTMLResponse)
    def set_up():
        try:
            passwords = staff.set_up(STAFF)
        except accounts.AlreadySetUp:
            return RedirectResponse("/sign-in", status_code=303)
        restricted = accounts.restricted_documents(STAFF)
        for doc in lib.documents():
            lib.set_access(doc["id"], restricted.get(doc["number"], [library.EVERYONE]))
        open_documents_once()
        rows = "".join(f"<tr><td>{escape(name)}</td><td><code>{password}</code></td></tr>\n"
                       for name, password in passwords.items())
        return HTMLResponse(pages.page("Passwords", pages.PASSWORDS.format(rows=rows)),
                            headers={"Cache-Control": "no-store"})

    @app.get("/favicon.ico")
    def icon():
        return FileResponse(askpage.STATIC / "assistant.ico")

    @app.get("/signed-in")
    def time_left(request: Request):
        """The seconds until the person is signed out. Asking for it does not count as activity."""
        name, last = signed_in.get(request.cookies.get("signed_in"), (None, 0))
        return {"left": max(0, round(last + SIGNED_OUT_AFTER - clock())) if name else 0}

    @app.get("/sign-in", response_class=HTMLResponse)
    def sign_in_page(ended: bool = False, account=Depends(visitor)):
        if not guest(account):
            return RedirectResponse("/ask", status_code=303)
        return pages.sign_in(ENDED if ended else "")

    @app.post("/sign-in", response_class=HTMLResponse)
    def sign_in(name: str = Form(""), password: str = Form("")):
        account = staff.sign_in(name.strip(), password)
        if not account:
            return pages.sign_in(LOCKED if staff.is_locked(name.strip()) else REFUSED, name.strip())
        key = secrets.token_urlsafe(32)
        signed_in[key] = [account["name"], clock()]
        answer = RedirectResponse("/ask", status_code=303)
        answer.set_cookie("signed_in", key, httponly=True, samesite="strict")
        return answer

    @app.post("/sign-out")
    def sign_out(request: Request):
        signed_in.pop(request.cookies.get("signed_in"), None)
        return RedirectResponse("/ask", status_code=303)

    @app.get("/documents/{document_id}")
    def open_document(document_id: int, account=Depends(visitor)):
        doc = next((d for d in lib.documents() if d["id"] == document_id), None)
        if doc and library.can_open(doc, account["team"]):
            return FileResponse(lib.file(doc), filename=f"{doc['name']}.{doc['type']}")
        if guest(account):  # the same words for every document, so that nothing is given away
            return message_page("Document", NOT_OPEN, 403, account)
        hidden = doc and doc["access"]  # a document without any access chosen is not mentioned at all
        return message_page("Document", answering.RESTRICTED if hidden else "This document is not in the library.",
                            403 if hidden else 404, account)

    def who_to_ask(account):
        """The next step after "I can't find this": the document of the company that says who to ask, if it is there."""
        doc = next((d for d in lib.documents() if d["number"] == "02" and d["status"] == "Ready" and library.can_open(d, account["team"])), None)
        return askpage.who_to_ask(doc) if doc and any(p["section"] == "Who to ask" for p in lib.passages(doc["id"])) else ""

    def ask_page_for(account, question=None, answer=None, conversation=(), report="", in_general=False):
        in_library = {d["id"] for d in lib.documents()}
        return askpage.page(
            account, links_for(account), conversation=conversation, entries=None if guest(account) else [e for e in asked.entries() if own(e, account)],
            examples=[*GUEST_EXAMPLES, *general.EXAMPLES] if guest(account) else [*EXAMPLES.get(account["team"], EXAMPLES["Admin"]), general.EXAMPLES[0]],
            question=question, hour=time.localtime(clock()).tm_hour,
            result=askpage.general_part(question, answer, report) if answer and in_general else askpage.result_part(question, answer, report, who_to_ask(account) if answer.text == answering.NOT_FOUND else
                                       askpage.ONLY_OPEN if guest(account) and answer.sources else "",
                                       answer.text == NOT_OPEN) if answer else "",
            panel=askpage.panel_part(answer, in_library) if answer else "")

    def still_open(entry, account):
        """Can the person open every document that this earlier answer used?"""
        docs = {d["id"]: d for d in lib.documents()}
        used = [docs.get(source["document_id"]) for source in entry["sources"]]
        return all(library.can_open(doc, account["team"]) if doc else not entry["restricted"] for doc in used)

    def earlier_questions(conversation, account):
        """The person's own questions of this conversation, the oldest first. One with a hidden answer is left out.

        They are all from the documents or all general, as the last one is.
        """
        numbers = [int(number) for number in re.findall(r"\d+", conversation)[-followup.MOST_EARLIER:]]
        found = [e for e in reversed(asked.entries()) if e["id"] in numbers and own(e, account) and still_open(e, account)]
        return [e for e in found if e["general"] == found[-1]["general"]]

    @app.get("/ask", response_class=HTMLResponse)
    def ask_page(earlier: int | None = None, reported: bool = False, conversation: str = "", account=Depends(visitor)):
        entry = own_question(earlier, account)
        if not entry:
            return ask_page_for(account)
        if not still_open(entry, account):
            return ask_page_for(account, entry["question"],
                                answering.Answer(NOT_OPEN if guest(account) else answering.RESTRICTED, []), [entry["id"]])
        numbers = [e["id"] for e in earlier_questions(conversation, account)] or [entry["id"]]
        return ask_page_for(account, entry["question"], answering.Answer(entry["answer"], entry["sources"]), numbers,
                            askpage.REPORTED if reported else askpage.report_form(entry["id"]), in_general=bool(entry["general"]))

    def own_question(number, account):
        return next((e for e in asked.entries() if e["id"] == number and own(e, account)), None)

    @app.post("/ask/problem")
    def report_problem(number: int = Form(0), reason: str = Form(""), comment: str = Form(""), account=Depends(visitor)):
        entry = own_question(number, account)
        if not entry:
            return RedirectResponse("/ask", status_code=303)
        sent = reason in problems.REASONS and still_open(entry, account)
        if sent:
            reported.add(number, reason, comment)
        return RedirectResponse(f"/ask?earlier={number}" + "&reported=true" * sent, status_code=303)

    @app.get("/ask/progress/{ticket}")
    def progress(ticket: str, account=Depends(visitor)):
        job = jobs.get(ticket)
        return {"state": job["state"] if job and job["name"] == account["name"] else ""}

    @app.post("/ask/stop/{ticket}")
    def stop(ticket: str, account=Depends(visitor)):
        job = jobs.get(ticket)
        if job and job["name"] == account["name"]:
            job["stopped"] = True
        return {}

    @app.post("/ask", response_class=HTMLResponse)
    def ask(request: Request, question: str = Form(""), ticket: str = Form(""), conversation: str = Form(""),
            staff_page: str = Form("", alias="staff"), documents: str = Form(""), account=Depends(visitor)):
        if staff_page and guest(account):  # the page still shows a signed-in person
            return RedirectResponse("/sign-in?ended=true", status_code=303)
        question = question.strip()
        if not question or len(question) > 500:
            return ask_page_for(account)
        job = {"name": account["name"], "state": READING, "stopped": False}
        ticket = ticket or secrets.token_urlsafe(16)
        jobs[ticket] = job
        try:
            if not one_question.acquire(blocking=False):
                job["state"] = WAITING
                one_question.acquire()
            try:
                job["state"] = READING
                if not guest(account):
                    account = staff.get(account["name"])  # the access may have changed while the question was waiting
                    if not account:
                        raise SignInNeeded
                earlier = earlier_questions(conversation, account)
                answer, number, in_general = answer_and_save(question, earlier, account, job, bool(documents))
            finally:
                one_question.release()
        finally:
            del jobs[ticket]
        if not answer:
            return ask_page_for(account, conversation=[e["id"] for e in earlier])
        numbers = [e["id"] for e in earlier if bool(e["general"]) == in_general]
        if answer.text != followup.TOO_SHORT:
            numbers = [*numbers, number][-followup.MOST_EARLIER:]
        report = askpage.report_form(number)
        if not guest(account):
            return ask_page_for(account, question, answer, numbers, report, in_general=in_general)
        key = request.cookies.get("guest")
        if key not in guests:
            key = secrets.token_urlsafe(32)
        guests.setdefault(key, set()).add(number)
        page = HTMLResponse(ask_page_for({**account, "own": guests[key]}, question, answer, numbers, report, in_general=in_general))
        page.set_cookie("guest", key, httponly=True, samesite="strict")
        return page

    def answer_and_save(question, earlier, account, job, only_documents):
        """Gives the answer, its number in the record, and if it is general. The answer is None when the person stopped it."""
        def go_on():
            if job["stopped"]:
                raise Stopped

        def before_writing():
            go_on()
            job["state"] = WRITING

        def from_documents():
            job["state"] = SEARCHING
            return followup.ask(lib, question, [e["question"] for e in earlier if not e["general"]], can_open, closed,
                                Watched(ai, before_writing))

        def from_general(searched=False):  # it gets nothing from the documents, also not from the questions before it
            before_writing()
            return general.ask(question, [(e["question"], e["answer"]) for e in earlier if e["general"]], ai, searched)

        restricted = {d["id"] for d in lib.documents() if library.EVERYONE not in d["access"]}
        can_open, closed = lib.ready_for(account["team"])
        if guest(account):
            closed = []  # nothing is looked up in the closed documents, so "not found" and "restricted" cannot differ
        start, in_general = time.time(), False
        try:
            go_on()
            side = general.DOCUMENTS if only_documents else general.side(
                question, bool(earlier[-1]["general"]) if earlier else None, ai)
            go_on()
            answer = from_general() if side == general.GENERAL else from_documents()
            in_general = side == general.GENERAL
            if side == general.UNSURE and answer.text in (answering.NOT_FOUND, answering.RESTRICTED):
                other = from_general(searched=True)
                answer, in_general = other or answer, bool(other)
            go_on()
        except Stopped:
            return None, asked.add(account["name"], question, answering.Answer(STOPPED, []), time.time() - start, False), False
        except OSError:  # Ollama is not running
            logging.exception("Ollama did not answer")
            answer, in_general = answering.Answer(NOT_AVAILABLE, []), False
        if guest(account) and answer.text in (answering.NOT_FOUND, answering.RESTRICTED):
            answer = answering.Answer(NOT_OPEN, [])
        return answer, asked.add(account["name"], question, answer, time.time() - start,
                                 any(s["document_id"] in restricted for s in answer.sources), in_general), in_general

    @app.get("/admin", response_class=HTMLResponse)
    def admin(account=Depends(admin_only)):
        docs = lib.documents()
        ready = sum(d["status"] == "Ready" for d in docs)
        return admin_page(account, "Documents", pages.documents(docs, ready, messages, ai.is_running()),
                          refresh=2 if ready < len(docs) else 0)

    def restricted_for(team):
        """The numbers of the restricted documents that a team can open. One without a number is shown by its name."""
        found = [d["name"] if d["number"] == "Not given" else d["number"] for d in lib.documents()
                 if d["access"] and library.EVERYONE not in d["access"] and team in d["access"]]
        return ", ".join(dict.fromkeys(found)) or "None"

    def opens_restricted(team):
        return restricted_for(team) != "None"

    def document(document_id):
        return next((d for d in lib.documents() if d["id"] == document_id), None)

    @app.get("/admin/documents/{document_id}/access", response_class=HTMLResponse)
    def access_page(document_id: int, account=Depends(admin_only)):
        doc = document(document_id)
        if not doc:
            return RedirectResponse("/admin", status_code=303)
        return admin_page(account, "Documents", pages.access(doc, [library.EVERYONE, library.GUEST, *TEAMS]))

    @app.post("/admin/documents/{document_id}/access")
    def change_access(document_id: int, access: list[str] = Form([]), account=Depends(admin_only)):
        doc = document(document_id)
        if doc and set(access) <= {library.EVERYONE, library.GUEST, *TEAMS}:
            # Open without signing in is possible only for a document that everyone on the staff can open
            new = ([library.EVERYONE] + [library.GUEST] * (library.GUEST in access) if library.EVERYONE in access
                   else sorted(set(access) - {library.GUEST}))
            old = doc["access"]
            if set(new) != set(old):
                gives_more = library.EVERYONE not in old and set(new) - set(old)
                restricted = any(teams and library.EVERYONE not in teams for teams in (old, new))
                # The row is saved first, so that no change can be missing from the list
                access_changes.add(account["name"], doc["name"], pages.access_text(old), pages.access_text(new),
                                   gives_more and restricted)
                lib.set_access(document_id, new)
        return RedirectResponse("/admin", status_code=303)

    def people_page(account, error="", typed={}):
        return admin_page(account, "People and access", pages.people(
            staff.all(), account["name"], clock(), restricted_for, TEAMS, error, typed))

    @app.get("/admin/people", response_class=HTMLResponse)
    def people(account=Depends(admin_only)):
        return people_page(account)

    @app.post("/admin/people", response_class=HTMLResponse)
    def add_account(name: str = Form(""), person: str = Form(""), job: str = Form(""), team: str = Form(""),
                    password: str = Form(""), account=Depends(admin_only)):
        name, person, job = name.strip(), " ".join(person.split()), " ".join(job.split())
        try:
            if team not in TEAMS:
                raise accounts.NotAdded("Choose a team from the list.")
            if job.casefold() in [title.casefold() for title in READS_HIDDEN_ANSWERS]:  # these two roles open extra pages
                raise accounts.NotAdded("Another account already has this role.")
            staff.add(name, person, job, team, password)
        except accounts.NotAdded as reason:
            return people_page(account, str(reason), {"name": name, "person": person, "job": job, "team": team})
        access_changes.add(account["name"], name, "No account", team, opens_restricted(team))
        return RedirectResponse("/admin/people", status_code=303)

    @app.get("/admin/people/{name}", response_class=HTMLResponse)
    def person_page(name: str, account=Depends(admin_only)):
        found = next((a for a in staff.all() if a["name"] == name), None)
        if not found or name == account["name"]:
            return RedirectResponse("/admin/people", status_code=303)
        return admin_page(account, "People and access", pages.person(found, TEAMS))

    @app.post("/admin/people/{name}", response_class=HTMLResponse)
    def change_account(name: str, team: str = Form(""), status: str = Form(""), account=Depends(admin_only)):
        if name == account["name"]:  # otherwise the app could be left without an Admin
            return people_page(account, "You cannot change your own account.")
        old = next((a for a in staff.all() if a["name"] == name), None)
        if old and team in TEAMS and status in dict(pages.STATUSES):
            if team != old["team"]:
                access_changes.add(account["name"], name, old["team"], team, status == "Active" and opens_restricted(team))
            if status != old["status"]:
                access_changes.add(account["name"], name, old["status"], status, status == "Active" and opens_restricted(team))
            staff.change(name, team, status)
        return RedirectResponse("/admin/people", status_code=303)

    @app.post("/admin/people/{name}/unlock")
    def unlock(name: str, account=Depends(admin_only)):
        if any(a["name"] == name and a["locked_until"] > clock() for a in staff.all()):
            access_changes.add(account["name"], name, "Locked for 15 minutes", "Active")
            staff.unlock(name)
        return RedirectResponse("/admin/people", status_code=303)

    @app.get("/access-changes", response_class=HTMLResponse)
    def access_changes_page(account=Depends(mlro_only)):
        return pages.page("Access changes", pages.changes(access_changes.all()), account, links_for(account), "Access changes")

    def result_of(entry):
        text = entry["answer"]
        if entry["general"]:
            return "General"
        if entry["sources"]:
            return "Documents disagree" if text.startswith(answering.DISAGREE) and not entry["restricted"] else "Answered"
        return {answering.NOT_FOUND: "Not found", answering.RESTRICTED: "Restricted"}.get(text, "Other")

    def day(text, more=0):
        """The start of a day in the filter, in seconds, or None when the box is empty or not a date."""
        try:
            return datetime.combine(date.fromisoformat(text) + timedelta(days=more), datetime.min.time()).timestamp()
        except (ValueError, OverflowError, OSError):
            return None

    @app.get("/admin/questions", response_class=HTMLResponse)
    def questions(person: str = "", team: str = "", since: str = "", until: str = "", result: str = "",
                  account=Depends(admin_only)):
        teams = {library.GUEST: library.GUEST, **{a["name"]: a["team"] for a in staff.all()}}
        first, end = day(since), day(until, 1)
        rows, entries = [], asked.entries()
        for entry in entries:
            values = entry["name"], teams.get(entry["name"], "No account"), result_of(entry)
            if any(chosen and chosen != value for chosen, value in zip((person, team, result), values)) or (
                    first and entry["asked"] < first) or (end and entry["asked"] >= end):
                continue
            details = [record.HIDDEN] * 2 + [""] if entry["restricted"] else [
                entry["question"], entry["answer"], "; ".join(f"{s['name']}, version {s['version']}" for s in entry["sources"])]
            rows.append([pages.when(entry["asked"]), *values[:2], *details, values[2], f"{entry['seconds']:.0f}"])
        return admin_page(account, "Questions", pages.questions(rows, len(entries), list(teams), TEAMS, {
            "person": person, "team": team, "since": since, "until": until, "result": result}))

    def problem_row(problem):
        """What the Admin may read. After a restricted answer, that is only the reason and the document number."""
        entry, hidden = problem["entry"], problem["entry"]["restricted"]
        names = [s["name"] for s in entry["sources"]]
        shown = {"who": "Hidden", "question": record.HIDDEN, "answer": record.HIDDEN, "comment": record.HIDDEN,
                 "documents": ", ".join(dict.fromkeys(re.match(r"\d*", name).group() or "No number" for name in names))
                 } if hidden else {
                 "who": entry["name"], "question": entry["question"], "answer": entry["answer"], "comment": problem["comment"],
                 "documents": "; ".join(dict.fromkeys(f"{s['name']}, version {s['version']}" for s in entry["sources"]))}
        return {key: problem[key] for key in ("id", "reported", "reason", "status", "done")} | shown | {"hidden": hidden}

    def problem_page(account, problem_id, error="", typed={}):
        problem = next((p for p in reported.all(asked.entries()) if p["id"] == problem_id), None)
        if not problem:
            return RedirectResponse("/admin/problems", status_code=303)
        return HTMLResponse(admin_page(account, "Problems", pages.problem(problem_row(problem) | typed, error)))

    @app.get("/admin/problems", response_class=HTMLResponse)
    def problems_tab(account=Depends(admin_only)):
        return admin_page(account, "Problems", pages.problems(list(map(problem_row, reported.all(asked.entries())))))

    @app.get("/admin/problems/{problem_id}", response_class=HTMLResponse)
    def one_problem(problem_id: int, account=Depends(admin_only)):
        return problem_page(account, problem_id)

    @app.post("/admin/problems/{problem_id}", response_class=HTMLResponse)
    def change_problem(problem_id: int, status: str = Form(""), done: str = Form(""), account=Depends(admin_only)):
        if status == problems.CLOSED and not done.strip():
            return problem_page(account, problem_id, "Write what was done before you close the report.", {"status": status})
        if status in problems.STATUSES:
            reported.change(problem_id, status, done)
        return RedirectResponse("/admin/problems", status_code=303)

    def can_read(row, account):
        """Without a restricted document, only the Admin reads a row. With one, only a person who can open it."""
        if not row["restricted"]:
            return account["team"] == "Admin"
        docs = lib.documents()
        found = [[d for d in docs if d["number"] == number] for number in row["restricted"]]
        return all(same and all(library.can_open(d, account["team"]) for d in same) for same in found)

    def test_row(row, readable, no_reason):
        if not readable:
            texts, suggestion = [record.HIDDEN] * 3 + [""], row["suggestion"]
        else:
            sources = "; ".join(f"{s['name']}, {s['section']}" for s in row["sources"])
            texts = [row["question"], f"{row['expected']} (document {row['expected_source']})", row["answer"], sources]
            suggestion = ": ".join([row["suggestion"], *["; ".join(row["problems"])] * bool(row["problems"])])
        cells = "".join(f'<td class="answer">{escape(text)}</td>' for text in
                        [row["question_id"], row["who"], *texts, f"{row['seconds']:.0f}", suggestion])
        chosen, reason = no_reason.get(row["question_id"]) or row["mark"], row["reason"] or ""
        if readable:
            id = escape(row["question_id"])
            mark = "".join(f'<label><input type="radio" name="mark_{id}" value="{choice}"'
                           f'{" checked" * (choice == chosen)}> {choice}</label> ' for choice in ("Pass", "Fail"))
            mark += f'<br><label>Reason<br><input name="reason_{id}" maxlength="300" value="{escape(reason)}"></label>'
            if row["question_id"] in no_reason:
                mark += "<br><strong>Not saved. Please write a reason, because your mark differs from the app's.</strong>"
        else:
            mark = row["mark"] or "Not marked yet"
        return f"<tr>{cells}<td>{mark}</td></tr>\n"

    def save_marks(run_id, form, account):
        """Saves the marks that this person may give. Gives back the ones that still need a reason."""
        no_reason = {}
        for row in tests.answers(run_id):
            id = row["question_id"]
            mark, reason = form.get(f"mark_{id}"), str(form.get(f"reason_{id}") or "").strip()[:300]
            if mark not in ("Pass", "Fail") or not can_read(row, account) or (mark, reason) == (row["mark"], row["reason"]):
                continue
            if mark != row["suggestion"] and not reason:
                no_reason[id] = mark
            else:
                tests.mark(run_id, id, mark, reason, account["name"])
        return no_reason

    def summary(run, rows):
        when = pages.when(run["started"])
        marks, suggested = [row["mark"] for row in rows], [row["suggestion"] for row in rows]
        times = sorted(row["seconds"] for row in rows)
        return (f"<h2>{run['name']} questions, {when}</h2>\n<p>{run['state']}. {len(rows)} of {run['total']} asked. "
                f"Model: {escape(run['model'])}</p>\n"
                f"<p><strong>Your marks: {marks.count('Pass')} Pass, {marks.count('Fail')} Fail, "
                f"{marks.count(None)} not marked yet</strong></p>\n"
                f"<p>The app suggests: {suggested.count('Pass')} Pass, {suggested.count('Fail')} Fail. "
                f"Answers that showed restricted content: {sum(row['leaked'] for row in rows)}</p>\n"
                + (f"<p>Middle time {times[len(times) // 2]:.0f} seconds, longest {times[-1]:.0f} seconds</p>\n" if times else "")
                + (f'<p class="row"><a class="button" href="/admin/tests/{run["id"]}/report">Open the test report</a></p>\n'
                   if run["state"] != testruns.RUNNING else ""))

    def tests_page(account, run_id=None, no_reason={}):
        runs = tests.all()
        run = next((r for r in runs if r["id"] == run_id), runs[0] if runs else None)
        rows = tests.answers(run["id"]) if run else []
        busy = bool(runs) and runs[0]["state"] == testruns.RUNNING
        links = "".join(f'<a href="/admin/tests?run={r["id"]}"{" aria-current=true" * (r == run)}>Run {r["id"]}</a>' for r in runs)
        # While questions are being asked, the page reloads itself, so marks can be given only when the run has ended
        table = "" if busy or not rows else pages.MARKS.format(
            address=f"/admin/tests/{run['id']}", rows="".join(test_row(r, can_read(r, account), no_reason) for r in rows))
        return admin_page(account, "Tests", pages.TESTS.format(
            heading="Tests", start=pages.START_TEST, table=table, message="".join(map(pages.message, test_message)),
            runs=f'<div class="views">{links}</div>\n' if runs else "", summary=summary(run, rows) if run else ""), refresh=5 if busy else 0)

    @app.get("/admin/tests", response_class=HTMLResponse)
    def tests_list(run: int | None = None, account=Depends(admin_only)):
        return tests_page(account, run)

    def start_run(name, questions):
        """Asks a question set in the background. The questions are read only when no other run is going."""
        def ask_all(run_id, questions):
            try:
                testruns.ask_all(tests, run_id, questions, lib, staff, ai, stopping.is_set, one_question,
                                 lambda: test_message.append(NOT_AVAILABLE))
            except OSError:
                logging.exception("Ollama did not answer")
            finally:
                one_test_run.release()

        if one_test_run.acquire(blocking=False):  # a second click does not start a second run
            try:
                test_message.clear()
                questions = questions()
                run_id = tests.start(name, gemma.MODEL, len(questions))
                threading.Thread(target=ask_all, args=(run_id, questions), daemon=True).start()
            except testruns.NotReady as reason:
                one_test_run.release()
                test_message.append(f"The final questions were not asked. {reason}")
            except Exception:
                one_test_run.release()
                raise
        return RedirectResponse("/admin/tests", status_code=303)

    @app.post("/admin/tests/run")
    def run_practice(account=Depends(admin_only)):
        return start_run("Practice", practice)

    def ready_final_questions():
        """The final set counts, so a mistake in the file is found before the first question is asked."""
        questions = final()
        if len(questions) != report.OUT_OF:
            raise testruns.NotReady(f"The file holds {len(questions)} questions, and {report.OUT_OF} are needed.")
        known = {a["name"] for a in staff.all()}
        unknown = [q["id"] for q in questions if q["who"] not in known]
        if unknown:
            raise testruns.NotReady(f"These questions have no known sign-in name: {', '.join(unknown)}.")
        return questions

    @app.get("/admin/tests/final", response_class=HTMLResponse)
    def final_page(account=Depends(admin_only)):
        return admin_page(account, "Tests", pages.START_FINAL)

    @app.post("/admin/tests/final")
    def run_final(account=Depends(admin_only)):
        return start_run("Final", ready_final_questions)

    def finished_run(run_id):
        return next((r for r in tests.all() if r["id"] == run_id and r["state"] != testruns.RUNNING), None)

    def report_row(row, account):
        """The Admin does not see what came from a restricted document, as on the Tests tab."""
        mark = row["mark"] or "Not marked yet"
        if not can_read(row, account):
            return [row["question_id"], row["who"], *[record.HIDDEN] * 3, "Hidden", mark, "Hidden"]
        expected = row["expected"] + (f" (document {row['expected_source']})" if row["expected_source"] else "")
        return [row["question_id"], row["who"], row["question"], expected, row["answer"],
                "; ".join(f"{s['name']}, {s['section']}" for s in row["sources"]), mark,
                row["reason"] or "; ".join(row["problems"]) * (row["mark"] == "Fail")]

    @app.get("/admin/tests/{run_id}/report", response_class=HTMLResponse)
    def report_page(run_id: int, account=Depends(admin_only)):
        run = finished_run(run_id)
        if not run:
            return RedirectResponse("/admin/tests", status_code=303)
        rows, checks = tests.answers(run_id), tests.checks(run_id)
        earlier = [r for r in tests.all() if r["name"] == run["name"] == "Final" and r["id"] < run_id and r["state"] == testruns.DONE]
        facts = {"Date": pages.when(run["started"]), "AI model": f"{run['model']}, an open model that runs on the laptop",
                 "Answers that passed": report.score(run, rows), "Target": report.target(run, rows),
                 "Answers that showed restricted content": sum(bool(row["leaked"]) for row in rows),
                 "Fixed checks": report.checks_score(checks)}
        if rows:
            facts["Answer times"] = report.times(rows)
        if run["state"] == testruns.STOPPED:
            facts["Not complete"] = f"The run stopped after {len(rows)} of {run['total']} questions"
        if earlier:
            facts["Earlier final runs"] = "; ".join(f"{pages.when(r['started'])}: {report.score(r, tests.answers(r['id']))}" for r in earlier)
        title = f"Test report, {run['name']} questions, {pages.when(run['started']).split(',')[0]}"  # also the name of the PDF
        return pages.page(title, pages.report(run, report.verdict(run, rows, checks), facts, checks,
                                              [report_row(row, account) for row in rows]), account, links_for(account), "Tests")

    @app.get("/admin/tests/{run_id}/checks", response_class=HTMLResponse)
    def checks_page(run_id: int, account=Depends(admin_only)):
        run = finished_run(run_id)
        if not run:
            return RedirectResponse("/admin/tests", status_code=303)
        return admin_page(account, "Tests", pages.checks_form(run, tests.checks(run_id)))

    @app.post("/admin/tests/{run_id}/checks")
    async def save_checks(run_id: int, request: Request, account=Depends(admin_only)):
        form = await request.form()
        for check in report.CHECKS if finished_run(run_id) else ():
            result = form.get(f"result_{check}")
            if result in ("Pass", "Fail"):
                tests.save_check(run_id, check, result, str(form.get(f"note_{check}") or "").strip()[:300])
        return RedirectResponse(f"/admin/tests/{run_id}/report", status_code=303)

    @app.post("/admin/tests/{run_id}", response_class=HTMLResponse)
    async def mark_tests(run_id: int, request: Request, account=Depends(admin_only)):
        return tests_page(account, run_id, save_marks(run_id, await request.form(), account))

    def hidden_page(account, run_id=None, no_reason={}):
        runs = [r for r in tests.all() if r["state"] != testruns.RUNNING]
        run = next((r for r in runs if r["id"] == run_id), runs[0] if runs else None)
        rows = [r for r in tests.answers(run["id"]) if r["restricted"] and can_read(r, account)] if run else []
        table = pages.MARKS.format(address=f"/hidden-test-answers/{run['id']}", rows="".join(
            test_row(r, True, no_reason) for r in rows)) if rows else "<p>There are no hidden test answers for you.</p>"
        links = "".join(f'<a href="/hidden-test-answers?run={r["id"]}"{" aria-current=true" * (r == run)}>Run {r["id"]}</a>' for r in runs)
        return pages.page("Hidden test answers", pages.TESTS.format(
            heading="Hidden test answers", message="", start="", runs=f'<div class="views">{links}</div>\n' if runs else "", summary="", table=table),
            account, links_for(account), "Hidden test answers")

    @app.get("/hidden-test-answers", response_class=HTMLResponse)
    def hidden_answers(run: int | None = None, account=Depends(hidden_answers_only)):
        return hidden_page(account, run)

    @app.post("/hidden-test-answers/{run_id}", response_class=HTMLResponse)
    async def mark_hidden_answers(run_id: int, request: Request, account=Depends(hidden_answers_only)):
        return hidden_page(account, run_id, save_marks(run_id, await request.form(), account))

    @app.post("/admin/documents")
    def add_documents(files: list[UploadFile], account=Depends(admin_only)):
        messages.clear()
        for file in files:
            try:
                lib.add(file.filename, file.file.read(library.LARGEST_FILE + 1))
            except reading.Refused as refused:
                messages.append(f"{file.filename}: {refused}")
        new_files.set()
        return RedirectResponse("/admin", status_code=303)

    @app.get("/admin/documents/{document_id}/remove", response_class=HTMLResponse)
    def remove_page(document_id: int, account=Depends(admin_only)):
        doc = document(document_id)
        if not doc:
            return RedirectResponse("/admin", status_code=303)
        return admin_page(account, "Documents", pages.REMOVE.format(name=escape(doc["name"]), id=document_id))

    @app.post("/admin/documents/{document_id}/remove")
    def remove(document_id: int, account=Depends(admin_only)):
        doc = document(document_id)
        if doc and doc["access"] and library.EVERYONE not in doc["access"]:
            access_changes.add(account["name"], doc["name"], pages.access_text(doc["access"]), "Removed")
        lib.remove(document_id)
        return RedirectResponse("/admin", status_code=303)

    return app


def serve():
    import uvicorn

    company_library = library.Library(DATA)
    uvicorn.run(create_app(company_library, accounts.Accounts(company_library.database)), host="127.0.0.1", port=8000,
                log_level="warning")


if __name__ == "__main__":
    serve()
