"""The simpler answer method that is on trial. The model is replaced, to see what the code around it does."""
import unittest
from unittest import mock

import helpers
from test_answering import WithLibrary

from app import answering, gemma, simple


class OneQuestion(WithLibrary):
    def ask(self, reply="It takes 5 working days.", question="How long does a withdrawal take?", closed=(), **replies):
        self.sent = []

        def write(messages, start):
            self.sent.append(messages[1]["content"])
            self.rules = messages[0]["content"]
            return reply
        return simple.ask(self.library, question, self.open, closed, helpers.FakeGemma(write, **replies))

    def test_the_model_is_asked_once_with_eight_short_passages(self):
        got = self.ask()
        self.assertEqual((got.text, len(self.sent)), ("It takes 5 working days.", 1))
        passages = self.sent[0].rsplit("\n\nQuestion:", 1)[0].split("## ")[1:]
        self.assertEqual(len(passages), 8)
        self.assertLessEqual(max(len(p.split("\n", 1)[1].split()) for p in passages), 220)
        self.assertIn("Withdrawals procedure, How long it takes, version 4, 3 March 2026", self.sent[0])

    def test_a_long_section_is_split_and_nothing_is_lost(self):
        text = "\n".join(f"Row {n}: " + "word " * 40 for n in range(12)) + "\n" + "long " * 500
        pieces = simple._pieces({"text": text})
        self.assertLessEqual(max(len(p["text"].split()) for p in pieces), 220)
        self.assertEqual(" ".join(p["text"] for p in pieces).split(), text.split())

    def test_the_source_is_the_passage_that_the_answer_comes_from(self):
        got = self.ask("Product: Investment Account; Paid within: 5 working days. Personal Pension: 10 working days.")
        self.assertEqual((got.sources[0]["name"], got.sources[0]["section"]),
                         ("11 Withdrawals procedure", "How long it takes"))

    PIECES = [
        {"document_id": 5, "section": "Taking money out", "text":
            "The earliest age to take money out is 55. It rises to 57 on 6 April 2028.\n"
            "Before a first withdrawal, tell the client about Pension Wise."},
        {"document_id": 4, "section": "How to claim", "text": "Send your claim within 60 days. The client pays nothing."},
        {"document_id": 6, "section": "Taking money out", "text":
            "A client can take money out of the ISA at any time, with no charge.\nOur ISA is not flexible."},
        {"document_id": 6, "section": "Who can open one", "text": "A client aged 18 or over can open an ISA."}]

    def test_each_sentence_of_the_answer_names_the_passage_it_comes_from(self):
        """An answer from two documents showed only one of them, the one with the most words in common."""
        got = simple._sources("You cannot take money out of a pension at 50, because the earliest age is 55, which rises to "
                              "57 on 6 April 2028. For an ISA, the client can take money out at any time with no charge. "
                              "Before a first pension withdrawal, tell the client about Pension Wise.", self.PIECES)
        self.assertEqual([(s["document_id"], s["section"]) for s in got], [(5, "Taking money out"), (6, "Taking money out")])

    def test_a_word_that_is_in_many_passages_does_not_make_a_passage_a_source(self):
        got = simple._sources("The client can take the money out of the ISA at any time. No.", self.PIECES)
        self.assertEqual([(s["document_id"], s["section"]) for s in got], [(6, "Taking money out")])

    def test_an_answer_always_has_a_source(self):
        self.assertEqual(simple._sources("Yes, at 55.", self.PIECES), self.PIECES[:1])

    def test_only_a_question_in_two_parts_may_say_that_the_rest_is_missing(self):
        self.ask()
        self.assertNotIn(answering.NO_REST, self.rules)
        got = self.ask("It takes 5 working days.\n\nI can\u2019t find the rest in the company documents.",
                       "How long does a withdrawal take, and who invented it?")
        self.assertIn(answering.NO_REST, self.rules)
        self.assertIn(answering.NO_REST, got.text)

    def test_not_found_when_the_model_knows_no_part(self):
        got = self.ask(answering.NO_REST, "How long does a holiday on the moon take, and who invented it?")
        self.assertEqual(got, answering.Answer(answering.NOT_FOUND, []))

    def test_each_part_is_asked_alone_when_the_whole_question_is_not_fully_answered(self):
        parts = ["How long does a withdrawal take?", "Who invented the withdrawal?"]

        def ask(whole):
            def write(messages, start):
                asked = messages[1]["content"].rsplit("Question: ", 1)[1]
                return "It takes 5 working days." if asked == parts[0] else "NOT FOUND" if asked == parts[1] else whole
            return simple.ask(self.library, "How long does a withdrawal take, and who invented it?", self.open, (),
                              helpers.FakeGemma(write, parts=lambda question: parts))
        for whole in ("NOT FOUND", answering.NO_REST, "You cannot find who invented it. It takes 5 working days."):
            with self.subTest(whole):
                got = ask(whole)
                self.assertEqual(got.text, "It takes 5 working days.\n\n" + answering.NO_REST)
                self.assertIn("11 Withdrawals procedure", [s["name"] for s in got.sources])
        self.assertEqual(ask("It takes 5 working days. Ann invented it.").text, "It takes 5 working days. Ann invented it.")

    def test_a_second_document_is_always_read(self):
        def piece(number, document):
            return {"document_id": document, "text": f"Text {number}"}
        one = [piece(n, 1) for n in range(9)]
        self.assertEqual(simple._best(one + [piece(9, 2), piece(10, 3)]), one[:8] + [piece(9, 2)])
        self.assertEqual(simple._best([piece(0, 2)] + one), [piece(0, 2)] + one[:7])
        self.assertEqual(simple._best(one), one[:8])

    def test_the_passages_together_stay_short_enough_for_the_model_to_read_all_of_them(self):
        """Gemma reads 4,096 word parts at most. What is over that is cut off without a warning."""
        long = [{"document_id": n, "text": "word " * 220} for n in range(8)]
        self.assertEqual(simple._best(long), long[:7])  # 7 times 220 words is 1,540, and one more is over 1,600
        short = [{"document_id": n, "text": "word " * 100} for n in range(8)]
        self.assertEqual(simple._best(short), short)

    def test_a_summary_is_written_from_the_whole_document_in_its_own_order(self):
        """The search brings the passages closest to the question. For a summary, that left sections out."""
        for question in ("Give me a summary of the withdrawals procedure.", "What are the main points of the "
                         "withdrawals procedure?", "Summarise the withdrawals procedure for me"):
            self.ask(question=question)
            procedure = next(d for d in self.library.documents() if d["number"] == "11")
            sections = list(dict.fromkeys(p["section"] for p in self.library.passages(procedure["id"])))
            places = [self.sent[0].index(f"## Withdrawals procedure, {section},") for section in sections]
            self.assertEqual(places, sorted(places), question)
            self.assertLess(places[-1], self.sent[0].index("\n\nQuestion:"))

    def test_short_forms_of_amounts_are_written_in_full(self):
        """The search and Gemma both did better with "30,000 pounds" than with "30k"."""
        for short, full in (("client wants 30k out", "client wants 30,000 pounds out"),
                            ("\u00a335k withdrawal - one approval or two?", "35,000 pounds withdrawal - one approval or two?"),
                            ("who signs \u00a31.2k for a complaint", "who signs 1,200 pounds for a complaint"),
                            ("a gift of \u00a3250", "a gift of 250 pounds"), ("fee on \u00a32,500?", "fee on 2,500 pounds?"),
                            ("What does client FW1001k pay in 2026?", "What does client FW1001k pay in 2026?")):
            self.assertEqual(simple._in_full(short), full)
        self.ask(question="Who approves a \u00a335k withdrawal?")
        self.assertTrue(self.sent[0].endswith("Question: Who approves a 35,000 pounds withdrawal?"))

    def test_not_found(self):
        self.assertEqual(self.ask("NOT FOUND"), answering.Answer(answering.NOT_FOUND, []))

    def test_the_model_is_asked_once_more_with_only_the_closest_passages(self):
        """With eight passages, Gemma sometimes said "not found" although the answer was in the first one."""
        replies = iter(["NOT FOUND", "Product: Investment Account; Paid within: 5 working days."])
        self.sent = []

        def write(messages, start):
            self.sent.append(messages[1]["content"])
            return next(replies)
        got = simple.ask(self.library, "How long does a withdrawal take?", self.open, (), helpers.FakeGemma(write))
        self.assertEqual(got.text, "Product: Investment Account; Paid within: 5 working days.")
        self.assertEqual([text.count("## ") for text in self.sent], [8, simple.CLOSEST])
        self.assertTrue(self.sent[0].endswith(self.sent[1].split("## ", 1)[1]))  # the same closest passages, last
        self.ask("NOT FOUND")
        self.assertEqual(len(self.sent), 2)  # and never a third time

    def test_the_app_works_out_a_charge_itself_from_the_table_of_bands(self):
        """Gemma had the rates and still gave the wrong total."""
        question, seen = "What is the yearly charge on 300,000 pounds in an Investment Account?", []
        got = self.ask(question=question, asks_for=lambda asked, table: seen.append((asked, table)) or True)
        self.assertEqual(got.text, "The yearly charge on 300,000 pounds in an Investment Account is 1,000 pounds.\n\n"
                                   "First 100,000 pounds at 0.40%: 400 pounds\nNext 200,000 pounds at 0.30%: 600 pounds")
        self.assertEqual([(s["name"], s["section"]) for s in got.sources], [("07 Fees and charges", "Yearly charge")])
        self.assertEqual((self.sent, seen), ([], [(question, "Yearly charge")]))
        self.assertEqual(self.ask(question=question).text, "It takes 5 working days.")  # Gemma: not about the charge

    def test_not_found_in_other_words_becomes_the_fixed_message(self):
        for reply in ("The passages do not state who keeps the list.",
                      "The cost of a check is not mentioned in the provided passages.",
                      "The provided information doesn't specify the price. The documents do not mention it.",
                      "There is no information about a canteen in the documents.",
                      "The document does not say who prints the letters."):
            with self.subTest(reply):
                self.assertEqual(self.ask(reply), answering.Answer(answering.NOT_FOUND, []))

    def test_an_answer_that_also_gives_a_fact_is_kept(self):
        for reply in ("The document does not state the price. Ask the Payments Manager.",
                      "You must not give the documents to anybody else.",
                      "If the client does not provide the documents, close the application.",
                      "If the form does not state a date, send the documents back."):
            with self.subTest(reply):
                self.assertTrue(self.ask(reply).text.startswith(reply))

    def test_messages_that_need_no_model(self):
        self.assertEqual(self.ask(question="What is the balance of client FW1001?").text, answering.CLIENT_RECORDS)
        closed = [d["id"] for d in self.library.documents() if d["number"] == "20"]
        got = self.ask(question="Show me the document about reporting suspicious activity.", closed=closed)
        self.assertEqual((got.text, self.sent), (answering.RESTRICTED, []))

    def test_no_passage_from_a_closed_document_reaches_the_model(self):
        closed = [d["id"] for d in self.library.documents() if d["number"] == "20"]
        for question in ("Who approves a withdrawal?", "What do I do if I am suspicious about a payment?"):
            self.ask(question=question, closed=closed)
            self.assertNotIn("Reporting suspicious activity,", "".join(self.sent))

    def test_the_older_version_is_named_but_not_read(self):
        got = self.ask("Send your claim within 60 days of spending the money.", "How long do I have to send in expenses?")
        self.assertTrue(got.text.endswith("An older version from 2024 is no longer in use."), got.text)
        self.assertNotIn("## Expenses policy 2024", self.sent[0])

    def test_two_documents_disagree_only_if_the_model_agrees(self):
        rules = (("Above 50,000 pounds", {"name": "11 Withdrawals procedure", "date": "3 March 2026",
                                          "document_id": 11, "section": "Approval limits"}),
                 ("Above 25,000 pounds", {"name": "23 Workshop notes", "date": "12 November 2026",
                                          "document_id": 23, "section": "Decisions"}))
        with mock.patch.object(simple, "_different_amounts", lambda question, pieces: [rules]):
            got = self.ask(disagree=lambda one, two: True)
            self.assertEqual(got.text, "Two documents disagree\n\n23 Workshop notes, 12 November 2026: Above 25,000 pounds"
                             "\n\n11 Withdrawals procedure, 3 March 2026: Above 50,000 pounds\n\n"
                             "The newer one is 23 Workshop notes."
                             "\n\nIt takes 5 working days.")
            self.assertEqual(self.ask("NOT FOUND", disagree=lambda one, two: True).text.count("\n\n"), 3)
            self.assertEqual(self.ask().text, "It takes 5 working days.")

    def test_after_the_two_rules_the_answer_is_written_without_the_passage_of_the_older_rule(self):
        """Gemma mixed the old limit into its answer when it could read both rules."""
        new = {"name": "23 Workshop notes", "date": "12 November 2026", "document_id": 0, "section": "Decisions"}

        def limits(question, pieces):
            old = next(p for p in pieces if p["section"] == "Approval limits")
            return [(("Above 50,000 pounds", old), ("Above 25,000 pounds", new))]
        with mock.patch.object(simple, "_different_amounts", limits):
            got = self.ask("Product: Investment Account; Paid within: 5 working days.", "Who approves a withdrawal?",
                           disagree=lambda one, two: True)
        self.assertNotIn("Withdrawals procedure, Approval limits,", self.sent[0])
        self.assertIn("Withdrawals procedure, How long it takes,", self.sent[0])
        self.assertTrue(got.text.startswith("Two documents disagree\n\n23 Workshop notes, 12 November 2026: Above 25,000"))
        self.assertTrue(got.text.endswith("The newer one is 23 Workshop notes.\n\nProduct: Investment Account; Paid "
                                          "within: 5 working days."))
        self.assertEqual([s["section"] for s in got.sources], ["Decisions", "Approval limits", "How long it takes"])

    def test_the_model_is_asked_once_if_two_rules_are_about_the_same_thing(self):
        """The words of the question are left out. With them, Gemma said that a rule for amounts above 50,000 pounds
        is not about a withdrawal of 40,000 pounds."""
        rules = [("Paid within: 3 working days", {"name": "11 Withdrawals procedure", "section": "How long it takes"}),
                 ("We aim to finish within 20 working days", {"name": "06 ISA guide", "section": "Moving an ISA to us"})]

        def disagree(score):
            seen = []
            ai = gemma.Gemma()
            ai._sure = lambda text, *words: seen.append(text) or score
            return ai.disagree(*rules), seen
        self.assertEqual((disagree(-1)[0], disagree(2)[0], len(disagree(2)[1])), (False, True, 1))
        self.assertIn('Rule 2, from "ISA guide", section "Moving an ISA to us": We aim to finish', disagree(2)[1][0])

    def test_a_rule_that_is_not_among_the_closest_texts_is_about_something_else(self):
        """A question about compensation also finds the withdrawal limits, further down. They are not compared."""
        other = [{"document_id": 4 + n, "section": "Who can offer money", "text": f"Up to {n},250 euros: team leader"}
                 for n in range(simple.CLOSEST - 1)]
        question = "Who approves a compensation payment of 1,200 pounds?"
        self.assertEqual(simple._different_amounts(question, other + self.LIMITS[::2]), [])
        self.assertEqual(len(simple._different_amounts(question, other[1:] + self.LIMITS[::2])), 1)

    def test_different_amounts_are_found_without_the_model(self):
        def piece(number, text):
            return {"document_id": number, "text": text}
        one, same, other = (piece(n, f"Limit for a second approval: {limit} pounds")
                            for n, limit in ((1, "50,000"), (2, "50,000"), (3, "25,000")))
        self.assertEqual(simple._different_amounts("What is the limit?", [one, same]), [])
        self.assertEqual(simple._different_amounts("What is the limit?", [one, same, other])[0][1][1], other)

    LIMITS = [
        {"document_id": 1, "section": "Approval limits", "text":
            "Amount: Up to 50,000 pounds; Who approves: Customer Services team leader\n"
            "Amount: Above 50,000 pounds; Who approves: Customer Services team leader, then a second approval from "
            "the Payments Manager"},
        {"document_id": 2, "section": "Who approves the money", "text":
            "Budget: Up to 10,000 pounds; Who approves: Head of Change"},
        {"document_id": 3, "section": "Decisions", "text":
            "1. From 1 December 2026, every withdrawal above 25,000 pounds needs a second approval.\n"
            "2. The second approver is still the Payments Manager.\n"
            "3. A withdrawal of exactly 25,000 pounds does not need a second approval."}]

    def test_the_two_lines_that_are_most_alike_are_compared_wherever_the_passages_are(self):
        """The rule that another document changed is not always in the best passage, or in its best line."""
        for pieces in (self.LIMITS, self.LIMITS[::-1], [self.LIMITS[1], self.LIMITS[0], self.LIMITS[2]]):
            pairs = simple._different_amounts("Does a withdrawal of 40,000 pounds need a second approval?", pieces)
            old, new = self.LIMITS[0]["text"].splitlines()[1], self.LIMITS[2]["text"].splitlines()[0]
            self.assertIn({old, new}, [{rule for rule, piece in pair} for pair in pairs])
            for pair in pairs:  # each pair of passages is compared once, with its two most alike lines
                self.assertEqual(len({piece["document_id"] for rule, piece in pair}), 2)
            self.assertEqual(len(pairs), len({frozenset(piece["section"] for rule, piece in pair) for pair in pairs}))

    def test_two_tables_that_agree_line_by_line_do_not_disagree(self):
        """The ISA line of one table must be compared with the ISA line of the other, not with another product."""
        pieces = [{"document_id": 1, "section": "How long it takes", "text":
                   "Product: Stocks and Shares ISA; Paid within: 3 working days\n"
                   "Product: Investment Account; Paid within: 5 working days"},
                  {"document_id": 2, "section": "Standards", "text":
                   "Task: Pay an ISA withdrawal; Time: 3 working days\n"
                   "Task: Pay an Investment Account withdrawal; Time: 5 working days"}]
        self.assertEqual(simple._different_amounts("How long does an ISA withdrawal take?", pieces), [])
        pieces[1]["text"] = pieces[1]["text"].replace("5 working", "7 working")
        self.assertEqual(len(simple._different_amounts("How long does an ISA withdrawal take?", pieces)), 1)

    def test_rules_that_share_only_a_few_words_are_about_two_things(self):
        """Gemma was unsure about these two, and said yes in one run and no in the next."""
        pieces = [{"document_id": 9, "section": "Products", "text":
                   "The smallest first payment into an Investment Account is 1,000 pounds."},
                  {"document_id": 6, "section": "Paying in", "text": "Rule: Smallest monthly payment; Amount: 25 pounds"}]
        self.assertEqual(simple._different_amounts("What is the smallest investment for a charity?", pieces), [])

    def test_lines_with_nothing_in_common_are_not_compared(self):
        pieces = [{"document_id": 1, "section": "Holiday", "text": "You get 26 days of holiday a year."},
                  {"document_id": 2, "section": "Deadlines", "text": "Send the acknowledgement within 2 working days."}]
        self.assertEqual(simple._different_amounts("How many days of holiday do I get?", pieces), [])

    def test_the_next_pair_is_tried_when_the_first_is_about_something_else(self):
        def source(name, date):
            return {"name": name, "date": date, "document_id": name, "section": "A"}
        budget = (("Up to 10,000 pounds", source("21 How we run change", "3 August 2026")),
                  ("Up to 50,000 pounds", source("11 Withdrawals procedure", "3 March 2026")))
        limit = (("Above 50,000 pounds", source("11 Withdrawals procedure", "3 March 2026")),
                 ("Above 25,000 pounds", source("23 Workshop notes", "12 November 2026")))
        asked = []
        with mock.patch.object(simple, "_different_amounts", lambda question, pieces: [budget, limit]):
            got = self.ask(disagree=lambda one, two: asked.append(one[0]) or (one, two) == limit)
        self.assertEqual(asked, ["Up to 10,000 pounds", "Above 50,000 pounds"])
        self.assertEqual(got.text, "Two documents disagree\n\n23 Workshop notes, 12 November 2026: Above 25,000 pounds"
                         "\n\n11 Withdrawals procedure, 3 March 2026: Above 50,000 pounds\n\n"
                         "The newer one is 23 Workshop notes.\n\nIt takes 5 working days.")


if __name__ == "__main__":
    unittest.main()
