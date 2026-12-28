import io
import re
import unittest
import zipfile
from xml.etree import ElementTree

import helpers
import docx
import openpyxl
import pdfplumber

from app import reading


def read(name):
    return reading.read(name, (helpers.LIBRARY / name).read_bytes())


def words(text):
    return set(re.findall(r"\w+", text))


def words_in_file(path):
    """Every word in the file, found without using the app's own reader."""
    if path.suffix == ".pdf":
        with pdfplumber.open(path) as pdf:
            lines = [l for page in pdf.pages for l in page.extract_text().splitlines()]
        return words(" ".join(l for l in lines if "created for a personal project. Page" not in l))
    main = {".docx": r"word/document\.xml", ".pptx": r"ppt/slides/slide\d+\.xml",
            ".xlsx": r"xl/(sharedStrings|worksheets/sheet\d+)\.xml"}[path.suffix]
    found = []
    with zipfile.ZipFile(path) as z:
        for part in z.namelist():
            if re.fullmatch(main, part):
                for box in ElementTree.fromstring(z.read(part)).iter():
                    if box.tag.endswith("}fld"):  # the slide number
                        for t in box.iter():
                            t.text = None
                    if box.tag.endswith(("}p", "}si", "}is")):
                        found.append("".join(t.text or "" for t in box.iter() if t.tag.endswith("}t")))
    return words(" ".join(found))


class LibraryFiles(unittest.TestCase):
    def test_every_file_gives_details_and_passages(self):
        files = helpers.library_files()
        self.assertEqual(len(files), 27)
        for path in files:
            with self.subTest(path.name):
                got = read(path.name)
                self.assertEqual(got.details["number"], path.name[:2])
                for field in ("version", "date", "owner"):
                    self.assertTrue(got.details[field])
                self.assertGreater(len(got.passages), 0)

    def test_no_word_is_lost(self):
        for path in helpers.library_files():
            with self.subTest(path.name):
                kept = words(" ".join(p.section + " " + p.text for p in read(path.name).passages))
                self.assertEqual(words_in_file(path) - kept, set())


class Excel(unittest.TestCase):
    def test_row_keeps_its_headings_and_sheet_name(self):
        rows = [p for p in read("07 Fees and charges.xlsx").passages if "company or trust" in p.text]
        self.assertEqual(rows, [reading.Passage(
            "Other charges",
            "Service: Opening an Investment Account for a company or trust; Charge (pounds): 150; "
            "When it applies: Once, when the account opens")])

    def test_percentages_and_money_look_the_same_as_in_excel(self):
        fees = [p.text for p in read("07 Fees and charges.xlsx").passages if p.section == "Yearly charge"]
        self.assertEqual(fees[0], "Band: First 100,000; From (pounds): 0; To (pounds): 100,000; "
                                  "Personal Pension: 0.45%; Stocks and Shares ISA: 0.45%; Investment Account: 0.40%")
        projects = " ".join(p.text for p in read("24 Project list and budgets.xlsx").passages)
        self.assertIn("Budget: 210,000; Spent: 223,000; Left: -13,000", projects)


class Word(unittest.TestCase):
    def test_a_section_is_one_passage_with_numbered_steps_and_table_headings(self):
        sections = {p.section: p.text for p in read("11 Withdrawals procedure.docx").passages}
        self.assertTrue(sections["Steps"].startswith("1. Confirm who the client is."))
        self.assertIn("\n7. Send the client a confirmation the same day.", sections["Steps"])
        self.assertIn("Amount: Up to 50,000 pounds; Who approves: Customer Services team leader",
                      sections["Approval limits"])
        self.assertTrue(sections["If the bank details are new or have changed"].startswith("1. Call"))

    def test_a_very_long_section_is_split_and_nothing_is_lost(self):
        d = docx.Document()
        d.add_heading("Long part", 1)
        for i in range(400):
            d.add_paragraph(f"Sentence number {i} is here.")
        out = io.BytesIO()
        d.save(out)
        got = reading.read("long.docx", out.getvalue()).passages
        self.assertGreater(len(got), 1)
        self.assertTrue(all(len(p.text) <= reading.LONGEST_PASSAGE for p in got))
        self.assertEqual("\n".join(p.text for p in got).count("Sentence number"), 400)


class Pdf(unittest.TestCase):
    def test_sections_tables_and_lines(self):
        sections = {p.section: p.text for p in read("04 Expenses policy 2026.pdf").passages}
        self.assertIn("Cost: Hotel in London, per night; Limit: 135 pounds", sections["Limits"])
        self.assertIn("- Alcohol, unless", sections["What you cannot claim"])
        self.assertIn("\n3. Send it within 60 days of spending the money.", sections["How to claim"])
        self.assertIn("worth more than 25 pounds in the gifts register", sections["Gifts and hospitality"])
        self.assertNotIn("made-up company", " ".join(sections.values()))

    def test_text_after_a_list_is_not_joined_to_the_last_point(self):
        sections = {p.section: p.text for p in read("16 Anti-money laundering policy.pdf").passages}
        self.assertIn("\nThe papers needed are in the client document checklist", sections["Client checks"])
        self.assertIn("a new country or a large payment", sections["Client checks"])  # a point on two lines


class PowerPoint(unittest.TestCase):
    def test_a_slide_is_one_passage(self):
        got = read("01 Welcome guide.pptx").passages
        self.assertEqual(len(got), 8)
        self.assertEqual(got[5].section, "Slide 6: Your first week")


class RefusedFiles(unittest.TestCase):
    def refused(self, name, data):
        with self.assertRaises(reading.Refused) as caught:
            reading.read(name, data)
        return str(caught.exception)

    def test_other_file_type(self):
        self.assertEqual(self.refused("notes.txt", b"hello"),
                         "Only Word, PDF, Excel and PowerPoint files can be added.")

    def test_password(self):
        message = "This file has a password. Remove the password and add it again."
        self.assertEqual(self.refused("locked.pdf", helpers.pdf_with_password()), message)
        locked = (helpers.FILES / "word-with-password.docx").read_bytes()
        self.assertEqual(self.refused("locked.docx", locked), message)

    def test_no_text(self):
        message = "No text could be read from this file."
        self.assertEqual(self.refused("scan.pdf", helpers.scanned_pdf()), message)
        for name in ("empty.docx", "empty.pdf", "empty.xlsx", "empty.pptx"):
            with self.subTest(name):
                self.assertEqual(self.refused(name, b""), message)
        self.assertEqual(self.refused("damaged.docx", b"not really a Word file"), message)
        for name, new in (("blank.docx", docx.Document()), ("blank.xlsx", openpyxl.Workbook())):
            out = io.BytesIO()
            new.save(out)
            with self.subTest(name):
                self.assertEqual(self.refused(name, out.getvalue()), message)


if __name__ == "__main__":
    unittest.main()
