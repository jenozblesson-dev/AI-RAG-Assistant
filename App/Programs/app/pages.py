"""All pages except Ask: Sign in, set-up, the Admin tabs, and the two pages for other roles. main.py decides who sees what."""
import time
from html import escape
from pathlib import Path

from app import library
from app.problems import CLOSED, LONGEST, STATUSES as PROBLEM_STATUSES
from app.report import CHECKS

STATIC = Path(__file__).parent / "static"
TOOL = "Company assistant"
WHAT_FOR = "Answers from the company documents, with their source"
MADE_UP = "Made-up company and data. Personal project."
ICON = '<link rel="icon" href="/favicon.ico">'

# The frame of every page. base.css, staff.css and staff.js are the same files in every staff tool of Fernhaven; ask.css and admin.css are this tool's own
PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>{icon}{refresh}<link rel="stylesheet" href="/static/base.css"><link rel="stylesheet" href="/static/staff.css"><link rel="stylesheet" href="/static/{styles}.css"><script src="/static/staff.js" defer></script></head><body>
<a class="skip" href="#main">Go to the content</a>
<header><a class="brand" href="/ask" title="Go to the homepage"><span class="logo"></span><span><strong>Fernhaven Wealth</strong><span>{tool}</span></span></a>
{who}</header>
<div class="desk{kind}">
{menu}<main id="main" tabindex="-1">
{body}</main>
{beside}</div>
<footer>{made_up}</footer>{script}</body></html>"""

SIGN_OUT = '<form method="post" action="/sign-out"><button class="quiet">Sign out</button></form>'
WHO = """<div class="who">{person}<span>{team}</span></div>{out}
<button id="open" type="button" aria-expanded="false" aria-controls="pages">Menu</button>"""
MENU = """<nav class="menu" id="pages" aria-label="Pages">{links}{more}
<div class="me"><strong>{person}</strong><br><span class="note">{team}</span>{out}</div></nav>
"""

# The sign-in page of every Fernhaven tool. sign-in.css and sign-in.js are the shared files; the two with "own" keep the question of the person
SIGN_IN = """<!doctype html>
<html lang="en-GB"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Sign in - {tool}</title>{icon}<link rel="stylesheet" href="/static/sign-in.css"><link rel="stylesheet" href="/static/sign-in-own.css"></head>
<body>
<div class="back" aria-hidden="true"><svg viewBox="80 40 132 180"><path class="stem" d="M92 212V96C92 66 112 48 146 48H204C204 78 184 96 152 96H122V212Z"/><path class="fern" d="M134 158C134 132 150 116 176 116H190C190 142 174 158 148 158Z"/></svg></div>
<a class="top" href="/ask" title="Go to the homepage"><svg viewBox="0 0 256 256" aria-hidden="true"><rect width="256" height="256" rx="58" fill="#1f5b3f"/><g transform="translate(-14 -2)"><path d="M92 212V96C92 66 112 48 146 48H204C204 78 184 96 152 96H122V212Z" fill="#fff"/><path d="M134 158C134 132 150 116 176 116H190C190 142 174 158 148 158Z" fill="#8fd0ae"/></g></svg><strong>Fernhaven Wealth</strong></a>
<main class="gate first"><div class="hello"><h2>{what_for}</h2></div><form class="leaf" method="post" action="/sign-in">
<h1>{tool}</h1>
{message}<p id="kept" hidden>Your question is kept. It is asked again after you sign in.</p>
<label>Sign-in name<input name="name" required autofocus autocomplete="username" value="{name}"></label>
<div class="pass"><label>Password<input id="password" name="password" type="password" required autocomplete="current-password"></label><button type="button" id="show" hidden>Show</button></div>
<button class="go">Sign in</button>
<p class="without"><a href="/ask">Ask without signing in</a></p></form></main>
<footer class="foot"><p>{made_up}</p></footer>
<script src="/static/sign-in.js"></script><script src="/static/sign-in-own.js"></script></body></html>"""

TABS = (("/admin", "Documents"), ("/admin/people", "People and access"), ("/admin/questions", "Questions"),
        ("/admin/problems", "Problems"), ("/admin/tests", "Tests"))
TYPES = {"docx": "Word", "pdf": "PDF", "xlsx": "Excel", "pptx": "PowerPoint"}
RESULTS = ("Answered", "Not found", "Restricted", "Documents disagree", "General", "Other")

SET_UP = """<section class="small"><h1>Set up the accounts</h1>
<p>This creates a password for each of the ten made-up people. The passwords are shown once, on the next page.
Have your password manager or a sheet of paper ready.</p>
<form method="post" action="/set-up"><button>Create the passwords</button></form></section>
"""

PASSWORDS = """<section class="small"><h1>The passwords</h1>
<p><strong>This page cannot be opened again.</strong> Copy the passwords to a safe place now, not into a file in
the project folder. The app keeps only a scrambled form of them.</p>
<table class="list"><thead><tr><th scope="col">Sign-in name</th><th scope="col">Password</th></tr></thead><tbody>
{rows}</tbody></table>
<p><a href="/sign-in">Go to Sign in</a></p></section>
"""

DOCUMENTS = """<h1>Documents</h1>
{messages}<form method="post" action="/admin/documents" enctype="multipart/form-data" class="bar box mist">
<label>Add files <input type="file" name="files" multiple required accept=".docx,.pdf,.xlsx,.pptx"></label>
<button>Add documents</button>
<p class="note">Word, PDF, Excel or PowerPoint, up to 20 MB. Nobody can use a new document until you choose who can open it.</p></form>
<p class="note">{total} files, {ready} ready</p>
<div class="wide" tabindex="0" role="region" aria-label="The documents"><table class="list"><thead><tr><th scope="col">Name</th><th scope="col">Type</th><th scope="col">Version</th><th scope="col">Date</th><th scope="col">Owner</th><th scope="col">Who can open it</th><th scope="col">Status</th><th scope="col">Passages</th><th scope="col">Actions</th></tr></thead><tbody>
{rows}</tbody></table></div>
"""

REMOVE = """<section class="small"><h1>Remove {name}?</h1>
<p>It will not be used from the next question onwards.</p>
<form method="post" action="/admin/documents/{id}/remove" class="row"><button>Remove</button>
<a class="button quiet" href="/admin">Keep it</a></form></section>
"""

ACCESS = """<section class="small"><h1>Who can open {name}?</h1>
<form method="post" action="/admin/documents/{id}/access">
<fieldset><legend>Choose Everyone, or one or more teams</legend>
{choices}</fieldset>
<p class="note">With nothing chosen, nobody gets answers from it. The change counts from the next question, and is saved in the
list "Access changes".</p>
<div class="row"><button>Save access</button><a class="button quiet" href="/admin">Cancel</a></div></form></section>
"""

PEOPLE = """<h1>People and access</h1>
<div class="wide" tabindex="0" role="region" aria-label="The accounts"><table class="list"><thead><tr><th scope="col">Sign-in name</th><th scope="col">Name</th><th scope="col">Role</th><th scope="col">Team</th><th scope="col">Restricted documents</th><th scope="col">Status</th><th scope="col">Actions</th></tr></thead><tbody>
{rows}</tbody></table></div>
<div class="two"><section><h2 id="add">Add an account</h2>
{message}<form method="post" action="/admin/people#add">
<label>Sign-in name<input name="name" maxlength="30" required autocomplete="off" value="{name}"></label>
<label>Name<input name="person" maxlength="60" required autocomplete="off" value="{person}"></label>
<label>Role<input name="job" maxlength="80" required autocomplete="off" value="{job}"></label>
<label>Team<select name="team" required><option value="">Choose a team</option>{teams}</select></label>
<label>First password<input name="password" type="password" maxlength="100" required autocomplete="new-password"></label>
<button>Add account</button></form></section>
<section><h2>Restricted documents by team</h2>
<table class="list short"><thead><tr><th scope="col">Team</th><th scope="col">Can open</th></tr></thead><tbody>
{by_team}</tbody></table>
<p class="note">Every active person can also open the documents marked "Everyone".</p></section></div>
"""

PERSON = """<section class="small"><h1>{person}</h1>
<p>{name}, {job}</p>
<form method="post" action="/admin/people/{name}">
<label>Team<select name="team">{teams}</select></label>
<fieldset><legend>Account</legend>
{statuses}</fieldset>
<p class="note">The change counts from this person's next question, and is saved in the list "Access changes".</p>
<div class="row"><button>Save account</button><a class="button quiet" href="/admin/people">Cancel</a></div></form></section>
"""
STATUSES = (("Active", "can sign in"), ("Locked", "cannot sign in until you make it active again"), ("Closed", "has left"))

QUESTIONS = """<h1>Questions</h1>
<form method="get" action="/admin/questions" class="bar">
<label>Person<select name="person"><option value="">All</option>{people}</select></label>
<label>Team now<select name="team"><option value="">All</option>{teams}</select></label>
<label>From<input type="date" name="since" value="{since}"></label>
<label>To<input type="date" name="until" value="{until}"></label>
<label>Result<select name="result"><option value="">All</option>{results}</select></label>
<button>Show</button><a class="button quiet" href="/admin/questions">Show all</a></form>
<p class="note">{shown} of {total} questions. Each one is deleted 90 days after it was asked.</p>
{table}
"""
QUESTION_TABLE = """<div class="tall" tabindex="0" role="region" aria-label="The questions">
<table class="list"><thead><tr><th scope="col">Date and time</th><th scope="col">Sign-in name</th><th scope="col">Team now</th><th scope="col">Question</th><th scope="col">Answer</th><th scope="col">Sources</th><th scope="col">Result</th><th scope="col">Seconds</th></tr></thead><tbody>
{rows}</tbody></table></div>"""

PROBLEMS = """<h1>Problems</h1>
<p class="note">{total} {reports}, {open} not closed. Each one is deleted together with its question, 90 days after the question was asked.</p>
{table}
"""
PROBLEM_TABLE = """<div class="tall" tabindex="0" role="region" aria-label="The reported problems">
<table class="list"><thead><tr><th scope="col">Reported</th><th scope="col">Reported by</th><th scope="col">Reason</th><th scope="col">Question</th><th scope="col">Answer</th><th scope="col">Documents</th><th scope="col">Comment</th><th scope="col">Status</th><th scope="col">What was done</th><th scope="col">Actions</th></tr></thead><tbody>
{rows}</tbody></table></div>"""

PROBLEM = """<section class="small"><h1>{reason}</h1>
<dl><dt>Reported<dd>{reported}<dt>Reported by<dd>{who}<dt>Question<dd>{question}<dt>Answer<dd>{answer}<dt>{label}<dd>{documents}
<dt>Comment<dd>{comment}</dl>
{note}{message}<form method="post" action="/admin/problems/{id}">
<fieldset><legend>Status</legend>
{statuses}</fieldset>
<label>What was done<textarea name="done" rows="3" maxlength="{longest}">{done}</textarea></label>
<div class="row"><button>Save</button><a class="button quiet" href="/admin/problems">Cancel</a></div></form></section>
"""
ASK_OWNER = """<p class="note">Ask the owner of the restricted document to check this answer. The Documents tab shows who the owner is.</p>
"""

CHANGES = """<h1>Access changes</h1>
<p class="note">Changes to who can open a document and to accounts, since the accounts were set up. Nobody can edit this list.</p>
{table}
"""
CHANGE_TABLE = """<div class="wide" tabindex="0" role="region" aria-label="The changes"><table class="list"><thead><tr><th scope="col">Date and time</th><th scope="col">Changed by</th><th scope="col">Document or account</th><th scope="col">Old</th><th scope="col">New</th><th scope="col">Mark</th></tr></thead><tbody>
{rows}</tbody></table></div>"""

TESTS = """<h1>{heading}</h1>
{start}{message}{runs}{summary}
{table}
"""
START_TEST = """<form method="post" action="/admin/tests/run" class="bar"><button>Run practice questions</button>
<a class="button quiet" href="/admin/tests/final">Run final questions</a>
<p class="note">Every practice question is asked, each one as the named account. This takes a few minutes.</p></form>
"""
START_FINAL = """<section class="small"><h1>Run the final questions?</h1>
<p><strong>Only when the build is finished.</strong> The app opens the file final-questions.xlsx and asks every question in it. This is the
test that decides whether version 1 passes, so nothing may be improved with these questions.</p>
<form method="post" action="/admin/tests/final" class="row"><button>Run final questions</button>
<a class="button quiet" href="/admin/tests">Not yet</a></form></section>
"""

REPORT = """<div class="test-report"><h1>Test report: {name} questions</h1>
<div class="on-screen"><p class="row"><button type="button" onclick="print()">Save as PDF</button>
<a class="button quiet" href="/admin/tests/{id}/checks">Fill in the fixed checks</a>
<a class="button quiet" href="/admin/tests?run={id}">Back to the answers</a></p>
<p class="note">After "Save as PDF", a print window opens. Choose "Save as PDF" as the printer there.</p></div>
<p>The company assistant of Fernhaven Wealth, a made-up company, answered these questions from the company's documents. Each question was
asked with the access of the named account. A person reads each answer and decides Pass or Fail.</p>
<p class="verdict">{verdict}</p>
<table class="facts">{facts}</table>
<h2>Fixed checks</h2>
<ul class="checks">{checks}</ul>
<h2 class="new-page">The answers</h2>
<table class="answers">
<thead><tr><th>ID<th>Who asks<th>Question<th>Expected answer<th>Actual answer<th>Source shown<th>Pass or Fail<th>Reason</tr></thead>
<tbody>{rows}</tbody></table></div>
"""

CHECKS_FORM = """<h1>Fixed checks: {name} questions, {date}</h1>
<p class="note">Fill in only what was really tested. The results are shown in the test report of this run.</p>
<form method="post" action="/admin/tests/{id}/checks"><div class="wide" tabindex="0" role="region" aria-label="The fixed checks"><table class="list"><thead><tr><th scope="col">Check</th><th scope="col">What is checked</th><th scope="col">Result</th><th scope="col">How it was tested, or what went wrong</th></tr></thead><tbody>
{rows}</tbody></table></div>
<p class="row"><button>Save the results</button><a class="button quiet" href="/admin/tests/{id}/report">Cancel</a></p></form>
"""

MARKS = """<form method="post" action="{address}"><div class="tall" tabindex="0" role="region" aria-label="The answers"><table class="list"><thead><tr><th scope="col">ID</th><th scope="col">Who asks</th><th scope="col">Question</th><th scope="col">Expected answer</th><th scope="col">Actual answer</th><th scope="col">Sources</th><th scope="col">Seconds</th><th scope="col">The app suggests</th><th scope="col">Your mark</th></tr></thead><tbody>
{rows}</tbody></table></div><p class="row"><button>Save marks</button></p></form>"""

MODEL_OFF = ("The AI model is not running, so nobody gets answers. To start it, open Ollama from the Windows Start menu. "
             "Then reload this page.")


def page(title, body, account=None, links=(), tab=None, refresh=0):
    """One full page. The links are the menu at the left, and tab is the name of the present one."""
    return frame(title, body, account, links, tab, refresh=f'<meta http-equiv="refresh" content="{refresh}">' if refresh else "")


def frame(title, body, account, links=(), tab=None, refresh="", styles="admin", kind="", more="", beside="", script=""):
    """More stands in the menu below the links, and beside is the part at the right of the page."""
    who = menu = ""
    if account and not account["person"]:  # not signed in
        who = '<a class="button quiet" id="sign-open" href="/sign-in">Sign in</a>'
    elif account:
        person = {"person": escape(account["person"]), "team": escape(account["team"]), "out": SIGN_OUT}
        who = WHO.format(**person)
        menu = MENU.format(**person, more=more, links="".join(
            f'<a href="{address}"{" aria-current=page" * (name == tab)}>{name}</a>' for address, name in links))
    return PAGE.format(title=escape(title), icon=ICON, refresh=refresh, styles=styles, tool=TOOL, who=who, kind=" alone" * (not menu) + kind,
                       menu=menu, body=body, beside=beside, made_up=MADE_UP, script=script)


def sign_in(message="", name=""):
    return SIGN_IN.format(tool=TOOL, icon=ICON, what_for=WHAT_FOR, made_up=MADE_UP, name=escape(name),
                          message=f'<p class="wrong" role="alert">{escape(message)}</p>\n' if message else "")


def message(text):
    return f'<p class="alert" role="alert">{escape(text)}</p>\n'


def when(seconds):
    moment = time.localtime(seconds)
    return f"{moment.tm_mday} {time.strftime('%B %Y, %H:%M', moment)}"


def cells(values, kind=""):
    return "".join(f"<td{kind}>{escape(str(value))}</td>" for value in values)


def options(values, chosen):
    return "".join(f'<option{" selected" * (value == chosen)}>{escape(value)}</option>' for value in values)


def access_text(access):
    return ", ".join("also without signing in" if team == library.GUEST else team for team in access) or "Nobody yet"


def documents(docs, ready, messages, model_is_running):
    def row(d):
        name, link = escape(d["name"]), f'/admin/documents/{d["id"]}'
        access = cells([access_text(d["access"])], "" if d["access"] else ' class="todo"')
        return (f'<tr>{cells([d["name"], TYPES[d["type"]], d["version"], d["date"], d["owner"]])}{access}'
                f'{cells([d["status"], d["passages"]])}<td class="actions"><a href="{link}/access" aria-label="Change access: {name}">'
                f'Change access</a> <a href="{link}/remove" aria-label="Remove: {name}">Remove</a></td></tr>\n')
    return DOCUMENTS.format(messages="".join(map(message, [MODEL_OFF] * (not model_is_running) + messages)),
                            total=len(docs), ready=ready, rows="".join(map(row, docs)))


def access(doc, choices):
    return ACCESS.format(name=escape(doc["name"]), id=doc["id"], choices="".join(
        f'<label class="pick"><input type="checkbox" name="access" value="{escape(choice)}"{" checked" * (choice in doc["access"])}>'
        f" {'Also without signing in (only together with Everyone)' if choice == library.GUEST else escape(choice)}</label>\n"
        for choice in choices))


def people(staff, own_name, now, opens, teams, error="", typed={}):
    """Opens gives the numbers of the restricted documents that a team can open, as text."""
    def row(a):
        locked = a["status"] == "Active" and a["locked_until"] > now
        status = f"Locked until {time.strftime('%H:%M', time.localtime(a['locked_until']))}" if locked else a["status"]
        actions = "Your account" if a["name"] == own_name else (
            f'<a href="/admin/people/{a["name"]}" aria-label="Change account: {a["name"]}">Change account</a>')
        if locked:
            actions += (f' <form method="post" action="/admin/people/{a["name"]}/unlock"><button class="quiet" '
                        f'aria-label="Unlock: {a["name"]}">Unlock</button></form>')
        reach = opens(a["team"]) if a["status"] == "Active" else "None"
        return (f'<tr>{cells([a["name"], a["person"], a["job"], a["team"], reach, status])}'
                f'<td class="actions">{actions}</td></tr>\n')
    return PEOPLE.format(
        rows="".join(map(row, staff)), message=message(error) if error else "", teams=options(teams, typed.get("team")),
        by_team="".join(f"<tr>{cells([team, opens(team)])}</tr>\n" for team in teams),
        **{key: escape(typed.get(key, "")) for key in ("name", "person", "job")})


def person(account, teams):
    return PERSON.format(
        name=account["name"], person=escape(account["person"]), job=escape(account["job"]), teams=options(teams, account["team"]),
        statuses="".join(f'<label class="pick"><input type="radio" name="status" value="{status}"'
                         f'{" checked" * (status == account["status"])}> {status}: {meaning}</label>\n' for status, meaning in STATUSES))


def questions(rows, total, people, teams, chosen):
    """Each row holds the text of its eight cells."""
    table = QUESTION_TABLE.format(rows="".join(f'<tr>{cells(row, " class=answer")}</tr>\n' for row in rows))
    return QUESTIONS.format(
        shown=len(rows), total=total, table=table if rows else "<p>No questions match.</p>" if total else "<p>No questions yet.</p>",
        people=options(people, chosen["person"]), teams=options(teams, chosen["team"]), results=options(RESULTS, chosen["result"]),
        since=escape(chosen["since"]), until=escape(chosen["until"]))


def problems(rows):
    def row(p):
        actions = f'<td class="actions"><a href="/admin/problems/{p["id"]}" aria-label="Check report {p["id"]}">Check</a></td>'
        return "<tr>" + cells([when(p["reported"]), p["who"], p["reason"], p["question"], p["answer"], p["documents"], p["comment"],
                               p["status"], p["done"]], " class=answer") + actions + "</tr>\n"
    return PROBLEMS.format(total=len(rows), reports="report" if len(rows) == 1 else "reports",
                           open=sum(p["status"] != CLOSED for p in rows),
                           table=PROBLEM_TABLE.format(rows="".join(map(row, rows))) if rows else
                           "<p>There are no reported problems yet.</p>")


def problem(p, error=""):
    texts = {key: escape(p[key] or "None") for key in ("reason", "who", "question", "answer", "documents", "comment")}
    return PROBLEM.format(
        **texts, id=p["id"], reported=when(p["reported"]), label="Document number" if p["hidden"] else "Documents",
        done=escape(p["done"]), longest=LONGEST, note=ASK_OWNER if p["hidden"] else "", message=message(error) if error else "",
        statuses="".join(f'<label class="pick"><input type="radio" name="status" value="{status}" required'
                         f'{" checked" * (status == p["status"])}> {status}</label>\n' for status in PROBLEM_STATUSES))


def report(run, verdict, facts, checks, rows):
    def check(id, text):
        found = checks.get(id, {})
        result, note = found.get("result") or "Not checked yet", found.get("note")
        return (f'<li><strong>{id}</strong><span>{escape(text)}{f"<br><em>{escape(note)}</em>" if note else ""}</span>'
                f'<strong class="{result[:4].lower()}">{result}</strong></li>\n')
    return REPORT.format(
        id=run["id"], name=run["name"], verdict=escape(verdict), checks="".join(check(*c) for c in CHECKS.items()),
        facts="".join(f"<tr><th>{name}</th>{cells([value])}</tr>\n" for name, value in facts.items()),
        rows="".join(f'<tr>{cells(row, " class=answer")}</tr>\n' for row in rows))


def checks_form(run, checks):
    def row(id, text):
        found = checks.get(id, {})
        choices = " ".join(f'<label><input type="radio" name="result_{id}" value="{choice}"{" checked" * (choice == found.get("result"))}>'
                           f" {choice}</label>" for choice in ("Pass", "Fail"))
        return (f'<tr>{cells([id, text])}<td class="actions result" role="radiogroup" aria-label="Result of {id}">{choices}</td><td>'
                f'<input name="note_{id}" maxlength="300" aria-label="Note for {id}" value="{escape(found.get("note") or "")}"></td></tr>\n')
    return CHECKS_FORM.format(id=run["id"], name=run["name"], date=when(run["started"]), rows="".join(row(*c) for c in CHECKS.items()))


def changes(rows):
    table = CHANGE_TABLE.format(rows="".join("<tr>" + cells([
        when(r["changed"]), r["name"], r["what"], r["old"], r["new"], "Restricted" * r["restricted"]]) + "</tr>\n" for r in rows))
    return CHANGES.format(table=table + "<p>There are no changes yet.</p>" * (not rows))
