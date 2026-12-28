import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import helpers

from app import accounts, gemma, library, main, reading


def add(client, *files):
    return client.post("/admin/documents", files=[("files", f) for f in files])


def wait_until_ready(lib, seconds=120):
    end = time.time() + seconds
    while time.time() < end and any(d["status"] != "Ready" for d in lib.documents()):
        time.sleep(0.2)


class GraphicsCard(unittest.TestCase):
    def test_gemma_4_does_not_think_and_ollama_shares_it_out_while_the_search_model_stays_off_the_card(self):
        with mock.patch.object(library, "ollama", return_value={"embeddings": [], "message": {"content": ""}}) as sent:
            library.ollama_embed(["a"])
            gemma.Gemma().write([], "")
        search, write = [call.args[1] for call in sent.call_args_list]
        self.assertEqual(search["options"]["num_gpu"], 0)
        self.assertEqual(write["model"], "gemma4:e4b")
        self.assertIs(write["think"], False)
        self.assertNotIn("num_gpu", write["options"])

    def test_gemma_4_starts_its_reply_itself(self):
        messages = [{"role": "user", "content": "Question"}]
        with mock.patch.object(library, "ollama", return_value={"message": {"content": "Answer:\nThree days."}}) as sent:
            self.assertEqual(gemma.Gemma().write(messages, "Answer:\n"), "Three days.")
            gemma.Gemma().write(messages, "Facts:\n")
        answer, facts = [call.args[1] for call in sent.call_args_list]
        self.assertEqual((answer["messages"], facts["messages"]), (messages, messages))
        self.assertNotIn("stop", answer["options"])
        self.assertEqual(facts["options"]["stop"], ["Answer:"])


class WithLibrary(unittest.TestCase):
    embed = staticmethod(library.ollama_embed)

    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.library = library.Library(Path(folder.name), lambda texts: self.embed(texts))
        self.client = helpers.signed_in(
            main.create_app(self.library, accounts.Accounts(self.library.database), retry_seconds=0.2), "admin")
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)


class RealFiles(WithLibrary):
    def test_all_27_library_files_become_ready(self):
        files = helpers.library_files()
        add(self.client, *[(p.name, p.read_bytes()) for p in files])
        wait_until_ready(self.library)
        rows = self.library.documents()
        self.assertEqual(sorted(r["name"] for r in rows), sorted(p.stem for p in files))
        self.assertEqual({r["status"] for r in rows}, {"Ready"})
        for row in rows:
            with self.subTest(row["name"]):
                self.assertGreater(row["passages"], 0)
                self.assertEqual(len(self.library.passages(row["id"])), row["passages"])
        page = self.client.get("/admin").text
        self.assertEqual(page.count(">Ready<"), 27)
        self.assertIn("27 files, 27 ready", page)

    def test_stored_passage_keeps_its_source_details(self):
        name = "11 Withdrawals procedure.docx"
        add(self.client, (name, (helpers.LIBRARY / name).read_bytes()))
        wait_until_ready(self.library)
        limits = [p for p in self.library.passages(1) if p["section"] == "Approval limits"][0]
        self.assertEqual((limits["number"], limits["version"], limits["date"]), ("11", "4", "3 March 2026"))
        self.assertIn("Above 50,000 pounds", limits["text"])


class SmallFiles(WithLibrary):
    embed = staticmethod(lambda texts: [[1.0, 0.0] for _ in texts])
    good = ("15 Service standards.xlsx", (helpers.LIBRARY / "15 Service standards.xlsx").read_bytes())

    def test_refused_files_show_the_message_and_are_not_added(self):
        add(self.client, self.good)
        refused = [
            (("notes.txt", b"hello"), reading.WRONG_TYPE),
            (("scan.pdf", helpers.scanned_pdf()), reading.NO_TEXT),
            (("locked.pdf", helpers.pdf_with_password()), reading.HAS_PASSWORD),
            (("same file, new name.xlsx", self.good[1]), "This file is already in the library."),
        ]
        for file, message in refused:
            with self.subTest(file[0]):
                page = add(self.client, file).text
                self.assertIn(f"{file[0]}: {message}", page)
                self.assertEqual(len(self.library.documents()), 1)

    def test_20_mb_is_the_largest_size(self):
        size = 20 * 1024 * 1024
        self.assertNotIn(library.TOO_BIG, add(self.client, ("a.docx", b"x" * size)).text)
        self.assertIn(library.TOO_BIG, add(self.client, ("b.docx", b"x" * (size + 1))).text)
        self.assertEqual(self.library.documents(), [])

    def test_a_file_name_cannot_put_code_on_the_page(self):
        self.assertNotIn("<script>", add(self.client, ("<script>.txt", b"x")).text)

    def test_all_files_are_read_again_after_a_change_of_search_model(self):
        def opened(numbers):
            return library.Library(Path(folder), lambda texts: [numbers for _ in texts])
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            with mock.patch.object(library, "SEARCH_MODEL", "old-model"):
                old = opened([1.0, 0.0])
                old.add(*self.good)
                old.set_access(old.documents()[0]["id"], ["Compliance"])
                old.finish_reading()
            new = opened([1.0, 0.0, 0.0])
            self.assertEqual(new.documents()[0]["status"], "Being read")
            new.finish_reading()
            document = new.documents()[0]
            self.assertEqual((document["status"], document["access"]), ("Ready", ["Compliance"]))
            self.assertEqual(len(new.closest("How fast?", [document["id"]], 1)), 1)
            self.assertEqual(opened([1.0, 0.0, 0.0]).documents()[0]["status"], "Ready")

    def test_file_stays_being_read_while_ollama_is_off_and_is_ready_later(self):
        def off(texts):
            raise OSError("Ollama is not running")
        self.embed = off
        page = add(self.client, self.good).text
        self.assertIn("Being read", page)
        time.sleep(0.5)
        self.assertEqual(self.library.documents()[0]["status"], "Being read")
        self.embed = lambda texts: [[1.0, 0.0] for _ in texts]
        wait_until_ready(self.library, 10)
        self.assertEqual(self.library.documents()[0]["status"], "Ready")


if __name__ == "__main__":
    unittest.main()
