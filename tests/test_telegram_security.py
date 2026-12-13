import unittest

from src.telegram.security import is_authorized_user, validate_telegram_request


class UserConfigurationTest(unittest.TestCase):
    def test_only_configured_user_can_use_bot(self):
        self.assertTrue(is_authorized_user(123, " 123 "))
        self.assertFalse(is_authorized_user(456, "123"))

    def test_webhook_checks_configured_secret(self):
        header = "x-telegram-bot-api-secret-token"
        self.assertTrue(validate_telegram_request({header: "token"}, "token"))
        self.assertFalse(validate_telegram_request({header: "wrong"}, "token"))
        self.assertFalse(validate_telegram_request({header: 123}, "token"))
        self.assertFalse(validate_telegram_request({}, ""))
