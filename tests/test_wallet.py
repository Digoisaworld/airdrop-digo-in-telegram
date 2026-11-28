import unittest

from app.solana_wallet import is_valid_solana_address


class SolanaWalletValidationTests(unittest.TestCase):
    def test_accepts_valid_solana_addresses(self):
        for address in (
            "11111111111111111111111111111111",
            "So11111111111111111111111111111111111111112",
        ):
            with self.subTest(address=address):
                self.assertTrue(is_valid_solana_address(address))

    def test_rejects_invalid_solana_addresses(self):
        for address in (
            "",
            "not-a-wallet",
            "0" * 32,
            "1111111111111111111111111111111",
            "111111111111111111111111111111111111111111111",
        ):
            with self.subTest(address=address):
                self.assertFalse(is_valid_solana_address(address))


if __name__ == "__main__":
    unittest.main()
