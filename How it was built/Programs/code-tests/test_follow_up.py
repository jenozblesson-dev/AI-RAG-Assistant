"""Follow-up questions (story 8). The model is replaced, to see what the code around it does."""
import unittest

import helpers

from app import followup


class FullQuestion(unittest.TestCase):
    def full(self, question, *earlier, reply=""):
        self.asked = []

        def full_question(question, earlier, only_a_part):
            self.asked.append((earlier, only_a_part))
            return reply
        return followup.full_question(question, list(earlier), helpers.FakeGemma(full_question=full_question))

    def test_a_part_of_a_question_is_completed_from_the_earlier_question(self):
        got = self.full("What about a bonus?", "When is my salary paid?", reply="When is my bonus paid?")
        self.assertEqual(got, "When is my bonus paid?")
        self.assertEqual(self.asked, [(["When is my salary paid?"], True)])

    def test_a_word_such_as_it_is_filled_in(self):
        got = self.full("And who approves it?", "How do I claim a train ticket?", reply="Who approves a train ticket claim?")
        self.assertEqual(got, "Who approves a train ticket claim?")
        self.assertEqual(self.asked[0][1], False)

    def test_a_full_question_is_not_changed_and_the_model_is_not_asked(self):
        question = "Which countries are on the list of high risk countries?"
        self.assertEqual(self.full(question, "When is my salary paid?", reply="Something else?"), question)
        self.assertEqual(self.asked, [])

    def test_only_a_part_with_nothing_before_it_is_too_short(self):
        for question in ("And a cat?", "what about a bonus?", "And what about a bonus?", "How long does it take?", "And then?", "Why?", "?",
                         "And who can I ask about it on a Sunday?"):
            with self.subTest(question):
                self.assertIsNone(self.full(question))
        self.assertEqual(self.asked, [])

    def test_a_short_full_question_is_not_too_short(self):
        for question in ("Who is the CEO?", "Holiday?", "What if a client dies?", "And how do I pay a withdrawal?"):
            with self.subTest(question):
                self.assertEqual(self.full(question), question)

    def test_the_questions_are_put_together_when_the_model_loses_the_subject(self):
        earlier = "When is my salary paid?", "And overtime?"
        for reply in ("And a bonus?", "When is my salary paid?", ""):
            with self.subTest(reply):
                self.assertEqual(self.full("And a bonus?", *earlier, reply=reply),
                                 "When is my salary paid? And overtime? And a bonus?")

    def test_a_question_about_a_client_number_is_not_changed(self):
        self.assertEqual(self.full("And FW1002?", "What does a withdrawal cost?", reply="What does it cost?"), "And FW1002?")
        self.assertEqual(self.full("And FW1002?"), "And FW1002?")


if __name__ == "__main__":
    unittest.main()
