"""The sums that the app works out itself. The tables here are made up for these tests, with other numbers than the library."""
import unittest

import helpers  # noqa: F401, it makes the app folder known

from app import sums

BANDS = {"document_id": 7, "section": "Yearly charge", "text":
         "Band: First 50,000; From (pounds): 0; To (pounds): 50,000; Gold Account: 1.00%; Silver ISA: 0.50%\n"
         "Band: 50,000 to 200,000; From (pounds): 50,000; To (pounds): 200,000; Gold Account: 0.50%; Silver ISA: 0.25%\n"
         "Band: Above 200,000; From (pounds): 200,000; To (pounds): No limit; Gold Account: 0.10%; Silver ISA: 0.05%"}
OTHER = {"document_id": 7, "section": "Other charges", "text": "Charge: Same-day payment; Amount: 25 pounds"}


class Charge(unittest.TestCase):
    def test_each_band_has_its_own_rate(self):
        got = sums.charge("What is the yearly charge on 120,000 pounds in a Gold Account?", [OTHER, BANDS])
        self.assertEqual((got.total, got.source), (850, BANDS))
        self.assertEqual(got.text, "The yearly charge on 120,000 pounds in a Gold Account is 850 pounds.\n\n"
                                   "First 50,000 pounds at 1.00%: 500 pounds\n"
                                   "Next 70,000 pounds at 0.50%: 350 pounds")

    def test_the_amount_can_be_in_the_first_band_or_the_last(self):
        self.assertEqual(sums.charge("Charge for 20,000 pounds in the silver isa?", [BANDS]).total, 100)
        self.assertEqual(sums.charge("Charge for 50,000 pounds in the silver isa?", [BANDS]).total, 250)
        got = sums.charge("Charge for 1,200,000 pounds in the Silver ISA?", [BANDS])
        self.assertEqual(got.total, 250 + 375 + 500)
        self.assertTrue(got.text.endswith("Next 1,000,000 pounds at 0.05%: 500 pounds"))

    def test_pence_are_shown_only_when_there_are_any(self):
        got = sums.charge("Charge for 50,150 pounds in a Gold Account?", [BANDS])
        self.assertIn("is 500.75 pounds.", got.text)
        self.assertIn("Next 150 pounds at 0.50%: 0.75 pounds", got.text)

    def test_nothing_is_worked_out_when_the_question_does_not_give_what_is_needed(self):
        for question in ("What is the yearly charge on 120,000 pounds?",  # no product
                         "What is the yearly charge on a Gold Account?",  # no amount
                         "Charge on 120,000 pounds in a Gold Account or a Silver ISA?",  # two products
                         "Charge on 120,000 pounds or 90,000 pounds in a Gold Account?"):  # two amounts
            self.assertIsNone(sums.charge(question, [BANDS]), question)
        self.assertIsNone(sums.charge("What is the yearly charge on 120,000 pounds in a Gold Account?", [OTHER]))


if __name__ == "__main__":
    unittest.main()
