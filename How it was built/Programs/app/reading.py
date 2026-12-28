"""Reads Word, PDF, Excel and PowerPoint files and cuts them into passages.

A passage is one section of a document, one slide, or one Excel row with its headings.
"""
import io
import re
from collections import Counter, namedtuple
from pathlib import Path

import docx
import openpyxl
import pdfplumber
from docx.table import Table
from pdfminer.pdfdocument import PDFPasswordIncorrect
from pptx import Presentation

WRONG_TYPE = "Only Word, PDF, Excel and PowerPoint files can be added."
HAS_PASSWORD = "This file has a password. Remove the password and add it again."
NO_TEXT = "No text could be read from this file."

LONGEST_PASSAGE = 3000  # characters. The search model can only take in a limited length

Passage = namedtuple("Passage", "section text")
Reading = namedtuple("Reading", "details passages")


class Refused(Exception):
    """The file cannot be used. The text of the error is the message for the Admin."""


def read(name, data):
    readers = {".docx": _word, ".pdf": _pdf, ".xlsx": _excel, ".pptx": _powerpoint}
    reader = readers.get(Path(name).suffix.lower())
    if reader is None:
        raise Refused(WRONG_TYPE)
    if "EncryptedPackage".encode("utf-16-le") in data and data.startswith(b"\xd0\xcf\x11\xe0"):
        raise Refused(HAS_PASSWORD)
    try:
        details, sections = reader(data)
    except Exception as error:
        if _is_password_error(error):
            raise Refused(HAS_PASSWORD) from error
        raise Refused(NO_TEXT) from error
    passages = [Passage(section or Path(name).stem, part)
                for section, lines in sections for part in _split(lines)]
    if not passages:
        raise Refused(NO_TEXT)
    return Reading(details, passages)


def _is_password_error(error):
    return isinstance(error, PDFPasswordIncorrect) or any(
        isinstance(arg, PDFPasswordIncorrect) for arg in error.args)


def _split(lines):
    """Joins the lines of a section, and starts a new passage when it gets too long."""
    parts, current = [], ""
    for line in "\n".join(lines).splitlines():
        while len(line) > LONGEST_PASSAGE:
            parts += [current, line[:LONGEST_PASSAGE]]
            current, line = "", line[LONGEST_PASSAGE:]
        if len(current) + len(line) + 1 > LONGEST_PASSAGE:
            parts.append(current)
            current = ""
        current = f"{current}\n{line}" if current else line
    return [p.strip() for p in parts + [current] if p.strip()]


def _table_rows(rows):
    """Writes each row with its headings: 'Amount: Up to 50,000 pounds; Who approves: ...'."""
    rows = [[" ".join(str(cell or "").split()) for cell in row] for row in rows]
    if len(rows) < 2:
        return ["; ".join(c for c in row if c) for row in rows]
    return ["; ".join(f"{h}: {c}" if h else c for h, c in zip(rows[0], row) if c) for row in rows[1:]]


def _details_from_table(rows):
    if len(rows) > 1 and [str(c) for c in rows[0][:4]] == ["Document", "Version", "Date", "Owner"]:
        return dict(zip(("number", "version", "date", "owner"), (" ".join(c.split()) for c in rows[1])))
    return {}


def _word(data):
    details, sections, counts = {}, [("", [])], Counter()
    for block in docx.Document(io.BytesIO(data)).iter_inner_content():
        lines = sections[-1][1]
        if isinstance(block, Table):
            rows = [[cell.text for cell in row.cells] for row in block.rows]
            details = details or _details_from_table(rows)
            lines += _table_rows(rows)
            continue
        text, style = block.text.strip(), block.style.name
        if not text:
            continue
        if style == "Title" or style.startswith("Heading"):
            sections.append((text, []))
        elif style.startswith("List Number"):
            numbering = block._p.pPr.numPr if block._p.pPr is not None else None
            which = numbering.numId.val if numbering is not None and numbering.numId is not None else style
            counts[which] += 1
            lines.append(f"{counts[which]}. {text}")
        else:
            lines.append(f"- {text}" if style.startswith("List") else text)
    return details, sections


def _pdf(data):
    details, sections = {}, [("", [])]
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        pages = [(page.extract_text_lines(), page.find_tables()) for page in pdf.pages]
    sizes = Counter()
    for lines, _ in pages:
        for line in lines:
            sizes[_size(line)] += len(line["text"])
    if not sizes:
        return details, sections
    normal = sizes.most_common(1)[0][0]
    repeated = Counter(_without_numbers(line) for lines, _ in pages for line in lines[:1] + lines[-1:])
    for lines, tables in pages:
        items = [(table.bbox[1], table) for table in tables]
        for line in lines:
            middle = (line["top"] + line["bottom"]) / 2
            in_table = any(t.bbox[1] <= middle <= t.bbox[3] for t in tables)
            is_footer = len(pages) > 1 and repeated[_without_numbers(line)] == len(pages)
            if not in_table and not is_footer:
                items.append((line["top"], line))
        last_bottom, in_list = None, False
        left_edge = min((line["x0"] for line in lines), default=0)
        for _, item in sorted(items, key=lambda pair: pair[0]):
            current = sections[-1][1]
            if not isinstance(item, dict):
                rows = item.extract()
                details = details or _details_from_table(rows)
                current += _table_rows(rows)
                last_bottom = None
                continue
            text = item["text"].replace("\uf0b7", "-").strip()
            if _size(item) > normal * 1.2:
                sections.append((text, []))
                last_bottom = None
                continue
            starts_point = re.match(r"(-|\d+\.) ", text)
            left_the_list = in_list and item["x0"] <= left_edge + 2
            same_paragraph = (last_bottom is not None and item["top"] - last_bottom < normal * 0.5
                              and not starts_point and not left_the_list)
            if starts_point or not same_paragraph:
                in_list = bool(starts_point)
            if same_paragraph:
                current[-1] += " " + text
            else:
                current.append(text)
            last_bottom = item["bottom"]
    return details, sections


def _size(line):
    return round(line["chars"][-1]["size"], 1)


def _without_numbers(line):
    return re.sub(r"\d+", "", line["text"])


def _excel(data):
    details, sections = {}, []
    for sheet in openpyxl.load_workbook(io.BytesIO(data), data_only=True):
        rows = [[_cell(cell) for cell in row] for row in sheet.iter_rows()]
        rows = [row for row in rows if any(row)]
        if not rows:
            continue
        if sum(bool(c) for c in rows[0]) > 1:  # the first row holds the column headings
            sections += [(sheet.title, [line]) for line in _table_rows(rows)]
            continue
        lines = [": ".join(c for c in row if c) for row in rows]
        sections.append((sheet.title, lines))
        found = {row[0]: row[1] for row in rows if len(row) > 1 and row[0]}
        if "Document" in found and "Version" in found:
            details = {"number": found["Document"], "version": found["Version"],
                       "date": found.get("Date", ""), "owner": found.get("Owner", "")}
    return details, sections


def _cell(cell):
    """Writes a cell the way Excel shows it, for example 0.45% and not 0.0045."""
    value, shown = cell.value, cell.number_format.split(";")[0]
    if value is None:
        return ""
    if hasattr(value, "strftime"):
        return f"{value.day} {value:%B %Y}" if hasattr(value, "day") else f"{value:%H:%M}"
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return str(value)
    decimals = len(re.search(r"\.?(0*)%?$", shown).group(1)) if "." in shown else 0
    if "%" in shown:
        return f"{value * 100:.{decimals}f}%"
    if float(value).is_integer():
        return f"{int(value):,}" if "," in shown else str(int(value))
    return f"{value:,.{decimals}f}" if "," in shown else str(value)


def _powerpoint(data):
    details, sections = {}, []
    for number, slide in enumerate(Presentation(io.BytesIO(data)).slides, 1):
        title = " ".join(s.text_frame.text for s in slide.placeholders if _is(s, "TITLE")).strip()
        lines = _shape_lines(slide.shapes)
        if slide.has_notes_slide and slide.notes_slide.notes_text_frame is not None:
            lines += [slide.notes_slide.notes_text_frame.text]
        if title or any(line.strip() for line in lines):
            sections.append((f"Slide {number}: {title}" if title else f"Slide {number}", [title] + lines))
        found = re.search(r"Document (\S+), version (\S+), (\d+ \w+ \d{4})\. Owner: ([^.]+)\.", "\n".join(lines))
        if found and not details:
            details = dict(zip(("number", "version", "date", "owner"), found.groups()))
    return details, sections


def _is(shape, kind):
    return shape.is_placeholder and kind in str(shape.placeholder_format.type)


def _shape_lines(shapes):
    lines = []
    for shape in shapes:
        if _is(shape, "TITLE") or _is(shape, "SLIDE_NUMBER"):
            continue
        if hasattr(shape, "shapes"):
            lines += _shape_lines(shape.shapes)
        elif shape.has_text_frame:
            lines += [p.text for p in shape.text_frame.paragraphs if p.text.strip()]
        elif getattr(shape, "has_table", False):
            lines += _table_rows([[cell.text for cell in row.cells] for row in shape.table.rows])
    return lines
