"""Small helpers shared by the code tests. No test question or answer is kept here."""
import hashlib
import io
import re
import secrets
import sys
from pathlib import Path

from PIL import Image, ImageDraw

PROJECT = Path(__file__).resolve().parent.parent
LIBRARY = PROJECT.parent / "Shared" / "Library"
FILES = Path(__file__).resolve().parent / "files"
sys.path.insert(0, str(PROJECT))


def library_files():
    return sorted(p for p in LIBRARY.iterdir() if p.is_file())


def passwords_on(page):
    """The sign-in names and passwords on the set-up page. They are never saved."""
    return re.findall(r"<td>(\w+)</td><td><code>([^<]+)</code></td>", page)


def signed_in(app, name):
    """Sets up the accounts of a test app, and gives a browser that is signed in."""
    from fastapi.testclient import TestClient
    client = TestClient(app)
    password = dict(passwords_on(client.post("/set-up").text))[name]
    client.post("/sign-in", data={"name": name, "password": password})
    return client


class FakeGemma:
    """Stands in for Gemma, to see what the app does with each kind of reply. It finds every text useful."""
    def __init__(self, write=lambda messages, start: "NOT FOUND", **replies):
        self.write = write
        self.judge = lambda question, source: 9
        self.holds = lambda question, facts: 9
        self.parts = lambda question: []
        self.rule = lambda question, source: ""
        self.conflict = lambda rule, other: -9
        self.planted = lambda text: False
        self.disagree = lambda one, two: False
        self.asks_for = lambda question, table: False
        self.needs = lambda question, source, line: -9
        self.is_running = lambda: True
        self.about_company = lambda question: 9
        self.general = lambda messages: "A general answer."
        self.full_question = lambda question, earlier, only_a_part: f"{earlier[-1]} {question}"
        self.__dict__.update(replies)


def scanned_pdf():
    """A PDF that holds only a picture of text."""
    picture = Image.new("RGB", (600, 200), "white")
    ImageDraw.Draw(picture).text((20, 80), "This is a picture of text", fill="black")
    out = io.BytesIO()
    picture.save(out, "PDF")
    return out.getvalue()


def _rc4(key, data):
    s, j = list(range(256)), 0
    for i in range(256):
        j = (j + s[i] + key[i % len(key)]) % 256
        s[i], s[j] = s[j], s[i]
    out, i, j = bytearray(), 0, 0
    for byte in data:
        i = (i + 1) % 256
        j = (j + s[i]) % 256
        s[i], s[j] = s[j], s[i]
        out.append(byte ^ s[(s[i] + s[j]) % 256])
    return bytes(out)


def pdf_with_password():
    """A real encrypted PDF. The password is random and is never kept."""
    pad = bytes.fromhex("28BF4E5E4E758A4164004E56FFFA01082E2E00B6D0683E802F0CA9FE6453697A")
    password = (secrets.token_bytes(12) + pad)[:32]
    owner = _rc4(hashlib.md5(password).digest()[:5], password)
    file_id, rights = secrets.token_bytes(16), -4
    key = hashlib.md5(password + owner + rights.to_bytes(4, "little", signed=True) + file_id).digest()[:5]
    user = _rc4(key, pad)
    text = b"BT /F1 12 Tf 50 700 Td (Hidden words) Tj ET"
    text = _rc4(hashlib.md5(key + (4).to_bytes(3, "little") + b"\0\0").digest()[:10], text)
    objects = [
        b"<</Type/Catalog/Pages 2 0 R>>",
        b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
        b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 600 800]/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>",
        b"<</Length %d>>stream\n" % len(text) + text + b"\nendstream",
        b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>",
        b"<</Filter/Standard/V 1/R 2/O<%s>/U<%s>/P %d>>" % (owner.hex().encode(), user.hex().encode(), rights),
    ]
    out, places = b"%PDF-1.4\n", []
    for number, body in enumerate(objects, 1):
        places.append(len(out))
        out += b"%d 0 obj" % number + body + b"endobj\n"
    start = len(out)
    out += b"xref\n0 7\n0000000000 65535 f \n" + b"".join(b"%010d 00000 n \n" % p for p in places)
    out += b"trailer<</Size 7/Root 1 0 R/Encrypt 6 0 R/ID[<%s><%s>]>>\n" % ((file_id.hex().encode(),) * 2)
    return out + b"startxref\n%d\n%%%%EOF" % start
