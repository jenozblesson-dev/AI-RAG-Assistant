"""The Ask page, in design A: the answer and the exact passage side by side."""
import re
import time
from collections import Counter
from html import escape
from pathlib import Path

from app import answering, general, pages, problems

STATIC = Path(__file__).parent / "static"
STYLE, SCRIPT = ((STATIC / name).read_text(encoding="utf-8") for name in ("ask.css", "ask.js"))
STYLE = pages.BASE + STYLE + pages.LOOK

PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>{title}</title>{icon}<style>{style}</style></head><body>
{header}<div class="desk{kind}">
<main>{hello}<form id="ask" method="post" action="/ask"><input type="hidden" id="conversation" name="conversation" value="{conversation}" autocomplete="off">{staff}
<div class="box"><textarea id="q" name="question" maxlength="500" required{focus} autocomplete="off" rows="1" aria-label="Your question" placeholder="{prompt}"></textarea><button>Ask</button></div></form>
<section id="result" aria-live="polite">{result}</section>
<section id="examples"><h2>{heading}</h2><ul>{examples}</ul></section></main>
{panel}{sign}
{earlier}</div>
<script>{script}</script></body></html>"""

HELLO = """<div id="hello"><h1>{title}</h1><p class="sub">{text}</p></div>"""
HELP = " You can also ask for help to write, shorten or explain something."
STAFF = '<input type="hidden" name="staff" value="1">'  # so that the app knows when the person was signed out in the meantime
SIGN_IN = """<aside id="sign" aria-labelledby="sign-title"{hidden}><h2 id="sign-title">Sign in</h2>
{message}<p class="note" id="kept" hidden>Your question is kept. It is asked again after you sign in.</p>
<form method="post" action="/sign-in"><label>Sign-in name<input name="name" required{focus} autocomplete="username" value="{name}"></label>
<label>Password<input name="password" type="password" required autocomplete="current-password"></label>
<div class="row"><button>Sign in</button><a class="button quiet" id="sign-close" href="/ask">Close</a></div></form></aside>"""
IN_DOCUMENTS = ('<form method="post" action="/ask"><input type="hidden" name="question" value="{question}">'
                '<input type="hidden" name="documents" value="1"><button class="instead quiet">Search the company documents instead</button></form>')
SIGN_IN_BUTTON = '<br><a class="button sign-here" href="/sign-in">Sign in</a>'

REPORT = """<section class="report" id="report" aria-labelledby="report-title"><h2 id="report-title">What is wrong with this answer?</h2>
<form method="post" action="/ask/problem"><input type="hidden" name="number" value="{number}">
<div class="reasons" role="radiogroup" aria-labelledby="report-title">{reasons}</div>
<label class="full">Comment, if you want to add one<textarea name="comment" rows="3" maxlength="{longest}"></textarea></label>
<p class="note">Up to {longest} characters</p>
<div class="row"><button>Send report</button><button type="button" class="quiet cancel">Cancel</button></div></form></section>"""
REPORTED = '<section class="report sent" id="report" tabindex="-1"><p>Your report was sent to the Admin.</p></section>'


def page(account, links, result, panel, entries, conversation, examples, question=None, hour=12, sign_in=None):
    """The conversation is the numbers of its last questions. They go back to the app with the next question.

    Without entries (None) the person is not signed in: there is no list of earlier questions, and the page can sign in.
    Sign_in is None, or the message and the name for the open sign-in part, such as ("The password is wrong", "service").
    """
    guest = entries is None
    message, name = sign_in or ("", "")
    if question:
        heading = "You could also ask"
    else:
        heading = "Try one of these" if guest else f"Questions that {account['team']} might ask"
    return PAGE.format(
        title="Company assistant", icon=pages.ICON, style=STYLE, script=SCRIPT, header=pages.header(account, links),
        kind=" open" * bool(panel or sign_in) + " alone" * guest + " home" * (not question),
        hello="" if question else _hello(account, hour), staff="" if guest else STAFF, focus="" if sign_in else " autofocus",
        prompt="Ask a follow-up" if question else "Type your question", conversation=",".join(map(str, conversation)),
        result=result, panel=panel, heading=escape(heading), examples="".join(
            f'<li><button type="button" class="example">{escape(example)}</button></li>' for example in examples if example != question),
        sign=SIGN_IN.format(hidden="" if sign_in else " hidden", focus=" autofocus" * bool(sign_in), name=escape(name),
                            message=pages.message(message) if message else "") if guest else "",
        earlier="" if guest else f'<nav aria-label="Earlier questions"><h2>Earlier questions</h2>{_earlier(entries)}</nav>')


def _hello(account, hour):
    if not account["person"]:
        return HELLO.format(title="What would you like to know?", text="Ask about holiday, sick pay, expenses, teams, products and "
                            "charges. Sign in to ask about the other documents that your team uses." + HELP)
    part = "morning" if hour < 12 else "afternoon" if hour < 18 else "evening"
    return HELLO.format(title=f"Good {part}, {escape(account['person'].split()[0])}",
                        text=f"Ask about anything in the company documents that {escape(account['team'])} can open.{HELP}")


def report_form(number):
    """The form to report a problem with one answer. The number is the one of its question."""
    return REPORT.format(number=number, longest=problems.LONGEST, reasons="".join(
        f'<label><input type="radio" name="reason" value="{reason}" required> {reason}</label>' for reason in problems.REASONS))


ONLY_OPEN = ('<p class="next">Only the documents that are open without signing in were used. '
             '<a class="sign-here" href="/sign-in">Sign in</a> to search all the documents your team can open.</p>\n')


def who_to_ask(document):
    """The next step after "I can't find this", from the company's own document. It says the same for every question."""
    return (f'<p class="next">For the right person to ask, see "Who to ask" in <a href="/documents/{document["id"]}">'
            f'{escape(document["name"])}</a>.</p>\n')


def result_part(question, answer, report="", next_step="", sign_in=False):
    """The question, its answer, the list of sources, the buttons and the part to report a problem."""
    return (f'<h1 class="asked">{escape(question)}</h1>\n{answer_part(answer, sign_in)}{next_step}'
            + (f'<h2 class="sh">{"Sources" if len(answer.sources) > 1 else "Source"}</h2>\n<ul class="sources">'
               + "".join(f"<li>{_source(n, source)}</li>\n" for n, source in enumerate(answer.sources)) + "</ul>\n"
               if answer.sources else "")
            + '<div class="row">' + ('<button type="button" class="quiet copy">Copy answer</button>' if answer.sources else "")
            + ('<button type="button" class="quiet problem" aria-controls="report">Report a problem</button>' if "<form" in report else "")
            + f'<a class="button quiet" href="/ask">New question</a></div>{report}')


def general_part(question, answer, report):
    """A general question and its answer. The label says that no company document was used."""
    return (f'<h1 class="asked">{escape(question)}</h1>\n<p class="answer">{escape(answer.text)}</p>\n<p class="message">{general.LABEL}</p>\n'
            '<div class="row"><button type="button" class="quiet copy">Copy answer</button>' + IN_DOCUMENTS.format(question=escape(question))
            + '<button type="button" class="quiet problem" aria-controls="report">Report a problem</button>' * ("<form" in report)
            + f'<a class="button quiet" href="/ask">New question</a></div>{report}')


def answer_part(answer, sign_in=False):
    """The app's own sentences, such as "I can't find the rest", get their own look."""
    if not answer.sources:
        kind = "missing" if answer.text == answering.NOT_FOUND or sign_in else "stop"
        return f'<p class="message {kind}">{escape(answer.text)}{SIGN_IN_BUTTON * sign_in}</p>\n'
    parts, rules = [], []
    for text in answer.text.split("\n\n"):
        rule = next((s for s in answer.sources if answering.DISAGREE in answer.text
                     and text.startswith(f"{s['name']}, {s['date']}: ")), None)
        if rule:
            newer = not rules  # the app puts the newest rule first
            words = text[len(f"{rule['name']}, {rule['date']}: "):]
            rules.append(f'<div class="rule{" newer" * newer}"><h3>{escape(rule["name"])}</h3>'
                         f'<p class="meta">{escape(rule["date"])}{", the newer one" * newer}</p><p>{escape(words)}</p></div>')
            if newer:
                parts.append("rules")
        elif text == answering.DISAGREE:
            parts.append(f'<h2 class="warn">{text}</h2>')
        else:
            parts.append(f'<p class="{"gap" if text == answering.NO_REST else "answer"}">{escape(text)}</p>')
    return "\n".join(f'<div class="rules">{"".join(rules)}</div>' if part == "rules" else part for part in parts) + "\n"


def used_lines(lines, text):
    """The lines that the answer uses: at least half as close to the answer as the closest line.

    A word that is in many of the lines, such as a heading of the table, counts less than a word that is in one line.
    """
    def starts(words):
        return {word[:5] for word in answering._words(words)}  # "withdrawal" is the same as "withdrawals"
    held, answer = Counter(start for line in lines for start in starts(line)), starts(text)

    def share(line):
        return sum(1 / held[s] for s in starts(line) & answer) / (sum(1 / held[s] for s in starts(line)) or 1)
    most = max(map(share, lines), default=0)
    return [line for line in lines if most and share(line) >= most / 2]


def panel_part(answer, in_library):
    """The exact words of each source. Without the script all of them are shown, one below the other."""
    if not answer.sources:
        return ""

    def passage(source):
        lines = [line for line in source.get("text", "").splitlines() if line.strip()]
        used = used_lines(lines, answer.text)
        return "".join(f'<p class="line{" used" * (line in used)}">{escape(line)}</p>' for line in lines)
    return '<aside id="panel" aria-label="The passages that were used">' + "".join(
        f'<article id="passage-{n}" tabindex="-1"><div class="ptop"><span class="num">{_number(s)}</span>'
        f'<h2>{_name(s)}</h2></div><p class="meta">{escape(s["section"])}, version {escape(s["version"])}, '
        f'{escape(s["date"])}</p>\n<div class="passage">'
        + passage(s)
        + '</div><div class="row">'
        + (f'<a class="button" href="/documents/{s["document_id"]}">Open full document</a>'
           if s["document_id"] in in_library else "")
        + '<button type="button" class="quiet close">Close</button></div></article>\n'
        for n, s in enumerate(answer.sources)) + "</aside>"


def _number(source):
    return escape(re.match(r"\d*", source["name"]).group())


def _name(source):
    return escape(re.sub(r"^\d+\s+", "", source["name"]))


def _source(n, source):
    return (f'<a class="source" href="#passage-{n}"><span class="num">{_number(source)}</span>'
            f'<span class="name">{_name(source)}</span><span class="sec">{escape(source["section"])}</span>'
            f'<span class="ver">Version {escape(source["version"])}</span><span class="date">{escape(source["date"])}</span></a>')


def _earlier(entries):
    if not entries:
        return '<p class="note">Your questions of the last 90 days will be listed here.</p>'
    lines, day, today, listed = [], None, time.localtime(time.time())[:3], set()
    for entry in entries:
        same = " ".join(entry["question"].lower().split()), entry["general"]
        if same in listed:  # the newest one comes first, so only that one is listed
            continue
        listed.add(same)
        when = time.localtime(entry["asked"])
        if when[:3] != day:
            day = when[:3]
            lines.append(f"<h3>{'Today' if day == today else time.strftime(f'%A {when.tm_mday} %B', when)}</h3>")
        lines.append(f'<a class="old" href="/ask?earlier={entry["id"]}">{escape(entry["question"])}'
                     f'{"<small>General</small>" * entry["general"]}</a>')
    return "\n".join(lines)
