import tempfile
import unittest
from pathlib import Path

import helpers

from app import accounts

STAFF = helpers.PROJECT.parent / "Shared" / "staff-accounts.xlsx"


class Accounts(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.now = 1_000_000.0
        self.accounts = accounts.Accounts(self.folder / "library.db", clock=lambda: self.now)
        self.passwords = self.accounts.set_up(STAFF)

    def sign_in(self, name, password=None):
        return self.accounts.sign_in(name, self.passwords[name] if password is None else password)

    def test_set_up_creates_all_ten_accounts_with_different_passwords(self):
        self.assertEqual(len(self.passwords), 10)
        self.assertEqual(len(set(self.passwords.values())), 10)
        self.assertTrue(all(len(p) >= 12 for p in self.passwords.values()))

    def test_set_up_works_only_once(self):
        with self.assertRaises(accounts.AlreadySetUp):
            self.accounts.set_up(STAFF)

    def test_the_right_password_opens_the_account(self):
        person = self.sign_in("service")
        self.assertEqual((person["person"], person["team"]), ("Farah Linton", "Customer Services"))

    def test_wrong_password_unknown_name_and_closed_account_are_all_refused(self):
        self.assertIsNone(self.sign_in("service", "wrong"))
        self.assertIsNone(self.accounts.sign_in("nobody", "wrong"))
        self.assertIsNone(self.sign_in("leaver"))

    def test_a_new_password_replaces_the_old_one_and_unlocks_the_account(self):
        for _ in range(5):
            self.sign_in("service", "wrong")
        self.accounts.set_password("service", "a new one")
        self.assertIsNotNone(self.sign_in("service", "a new one"))
        self.assertIsNone(self.sign_in("service"))
        self.assertIsNotNone(self.sign_in("mlro"))

    def test_no_password_is_in_the_data_files(self):
        stored = b"".join(p.read_bytes() for p in self.folder.rglob("*") if p.is_file())
        self.assertIn(b"Farah Linton", stored)
        for password in self.passwords.values():
            self.assertNotIn(password.encode(), stored)

    def test_five_wrong_passwords_lock_the_account_for_15_minutes(self):
        for _ in range(5):
            self.sign_in("service", "wrong")
        self.assertIsNone(self.sign_in("service"))
        self.now += 15 * 60 - 1
        self.assertIsNone(self.sign_in("service"))
        self.now += 2
        self.assertIsNotNone(self.sign_in("service"))

    def test_four_wrong_passwords_do_not_lock_and_a_right_one_starts_the_count_again(self):
        for _ in range(2):
            for _ in range(4):
                self.sign_in("service", "wrong")
            self.assertIsNotNone(self.sign_in("service"))

    def test_after_a_lock_ends_the_count_starts_again(self):
        for _ in range(5):
            self.sign_in("service", "wrong")
        self.now += 15 * 60 + 1
        self.sign_in("service", "wrong")
        self.assertIsNotNone(self.sign_in("service"))

    def test_a_change_of_team_and_a_closed_account_count_at_once(self):
        self.accounts.change("amlanalyst", team="Customer Services")
        self.assertEqual(self.accounts.get("amlanalyst")["team"], "Customer Services")
        self.accounts.change("amlanalyst", status="Closed")
        self.assertIsNone(self.accounts.get("amlanalyst"))


if __name__ == "__main__":
    unittest.main()
