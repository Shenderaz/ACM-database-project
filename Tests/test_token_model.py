import hashlib
import unittest

from datetime import datetime, timezone

from Model.token_model import (
    Token,
    IssuedToken,
    TOKEN_TYPES,
    TOKEN_RANDOM_BYTES,
    PASSWORD_RESET_EXPIRATION_MINUTES,
    EMAIL_VERIFICATION_EXPIRATION_MINUTES
)


# ============================================================
# TOKEN CONFIGURATION TESTS
# ============================================================

class TestTokenConfiguration(unittest.TestCase):

    def test_supported_token_types(self):

        self.assertEqual(
            TOKEN_TYPES,
            (
                "PasswordReset",
                "EmailVerification"
            )
        )

    def test_token_random_bytes(self):

        self.assertEqual(
            TOKEN_RANDOM_BYTES,
            32
        )

    def test_password_reset_expiration(self):

        self.assertEqual(
            PASSWORD_RESET_EXPIRATION_MINUTES,
            30
        )

        self.assertEqual(
            Token.get_expiration_minutes(
                "PasswordReset"
            ),
            30
        )

    def test_email_verification_expiration(self):

        self.assertEqual(
            EMAIL_VERIFICATION_EXPIRATION_MINUTES,
            1440
        )

        self.assertEqual(
            Token.get_expiration_minutes(
                "EmailVerification"
            ),
            1440
        )


# ============================================================
# TOKEN GENERATION TESTS
# ============================================================

class TestTokenGeneration(unittest.TestCase):

    def test_generated_token_type(self):

        token = Token.generate_token()

        self.assertIsInstance(
            token,
            str
        )

    def test_generated_token_length(self):

        token = Token.generate_token()

        self.assertEqual(
            len(token),
            43
        )

    def test_generated_token_format(self):

        token = Token.generate_token()

        self.assertRegex(
            token,
            r"^[A-Za-z0-9_-]{43}$"
        )

    def test_generated_token_validation(self):

        token = Token.generate_token()

        self.assertEqual(
            Token.validate_raw_token(token),
            token
        )

    def test_generated_tokens_are_unique(self):

        tokens = {
            Token.generate_token()
            for _ in range(1000)
        }

        self.assertEqual(
            len(tokens),
            1000
        )


# ============================================================
# TOKEN HASHING TESTS
# ============================================================

class TestTokenHashing(unittest.TestCase):

    def test_token_hash_length(self):

        token = Token.generate_token()

        token_hash = Token.hash_token(token)

        self.assertEqual(
            len(token_hash),
            64
        )

    def test_token_hash_format(self):

        token = Token.generate_token()

        token_hash = Token.hash_token(token)

        self.assertRegex(
            token_hash,
            r"^[a-f0-9]{64}$"
        )

    def test_token_hash_uses_sha256(self):

        token = Token.generate_token()

        expected_hash = hashlib.sha256(
            token.encode("utf-8")
        ).hexdigest()

        self.assertEqual(
            Token.hash_token(token),
            expected_hash
        )

    def test_token_hash_is_deterministic(self):

        token = Token.generate_token()

        self.assertEqual(
            Token.hash_token(token),
            Token.hash_token(token)
        )

    def test_different_tokens_have_different_hashes(self):

        first_token = "A" * 43

        second_token = "B" * 43

        self.assertNotEqual(
            Token.hash_token(first_token),
            Token.hash_token(second_token)
        )

    def test_invalid_token_cannot_be_hashed(self):

        with self.assertRaises(ValueError):

            Token.hash_token(
                "invalid-token"
            )


# ============================================================
# TOKEN VALIDATION TESTS
# ============================================================

class TestTokenValidation(unittest.TestCase):

    def test_valid_token_ids(self):

        for token_id in (1, 10, 1000):

            with self.subTest(token_id=token_id):

                self.assertEqual(
                    Token.validate_token_id(token_id),
                    token_id
                )

    def test_invalid_token_ids(self):

        invalid_ids = (
            None,
            True,
            False,
            0,
            -1,
            1.5,
            "1"
        )

        for token_id in invalid_ids:

            with self.subTest(token_id=token_id):

                with self.assertRaises(ValueError):

                    Token.validate_token_id(
                        token_id
                    )

    def test_valid_token_types(self):

        for token_type in TOKEN_TYPES:

            with self.subTest(token_type=token_type):

                self.assertEqual(
                    Token.validate_token_type(
                        token_type
                    ),
                    token_type
                )

    def test_invalid_token_types(self):

        invalid_types = (
            None,
            "",
            "SMSVerification",
            "PhoneVerification",
            "passwordreset",
            "Admin",
            123
        )

        for token_type in invalid_types:

            with self.subTest(token_type=token_type):

                with self.assertRaises(ValueError):

                    Token.validate_token_type(
                        token_type
                    )

    def test_invalid_raw_tokens(self):

        invalid_tokens = (
            None,
            "",
            123,
            "A" * 42,
            "A" * 44,
            "A" * 42 + "!",
            "A" * 42 + " ",
            "A" * 42 + "\n"
        )

        for token in invalid_tokens:

            with self.subTest(token=token):

                with self.assertRaises(ValueError):

                    Token.validate_raw_token(
                        token
                    )

    def test_valid_token_hash(self):

        token_hash = Token.hash_token(
            Token.generate_token()
        )

        self.assertEqual(
            Token.validate_token_hash(token_hash),
            token_hash
        )

    def test_invalid_token_hashes(self):

        invalid_hashes = (
            None,
            "",
            123,
            "a" * 63,
            "a" * 65,
            "A" * 64,
            "g" * 64
        )

        for token_hash in invalid_hashes:

            with self.subTest(token_hash=token_hash):

                with self.assertRaises(ValueError):

                    Token.validate_token_hash(
                        token_hash
                    )

    def test_invalid_expiration_token_type(self):

        with self.assertRaises(ValueError):

            Token.get_expiration_minutes(
                "InvalidTokenType"
            )


# ============================================================
# TOKEN TABLE MAPPING TESTS
# ============================================================

class TestTokenTableMapping(unittest.TestCase):

    def test_password_reset_table(self):

        self.assertEqual(
            Token._get_table_name(
                "PasswordReset"
            ),
            "password_reset_tokens"
        )

    def test_email_verification_table(self):

        self.assertEqual(
            Token._get_table_name(
                "EmailVerification"
            ),
            "email_verification_tokens"
        )

    def test_invalid_token_table_selection(self):

        with self.assertRaises(ValueError):

            Token._get_table_name(
                "users"
            )


# ============================================================
# ISSUED TOKEN SECURITY TESTS
# ============================================================

class TestIssuedTokenSecurity(unittest.TestCase):

    def setUp(self):

        self.raw_token = Token.generate_token()

        self.email = "test@example.com"

        self.issued_token = IssuedToken(
            id=1,
            user_id=1,
            token_type="EmailVerification",
            raw_token=self.raw_token,
            email=self.email,
            expires_at=datetime(
                2030,
                1,
                1,
                tzinfo=timezone.utc
            )
        )

    def test_raw_token_excluded_from_repr(self):

        representation = repr(
            self.issued_token
        )

        self.assertNotIn(
            self.raw_token,
            representation
        )

    def test_email_excluded_from_repr(self):

        representation = repr(
            self.issued_token
        )

        self.assertNotIn(
            self.email,
            representation
        )

    def test_raw_token_available_for_delivery(self):

        self.assertEqual(
            self.issued_token.raw_token,
            self.raw_token
        )

    def test_email_available_for_delivery(self):

        self.assertEqual(
            self.issued_token.email,
            self.email
        )

    def test_issued_token_is_immutable(self):

        from dataclasses import FrozenInstanceError

        with self.assertRaises(FrozenInstanceError):

            self.issued_token.user_id = 2


# ============================================================
# TEST ENTRY POINT
# ============================================================

if __name__ == "__main__":

    unittest.main(
        verbosity=2
    )