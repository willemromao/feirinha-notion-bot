import os
import unittest
from unittest.mock import patch

from src.telegram.security import get_user_notion_config, is_authorized_user


class UserConfigurationTest(unittest.TestCase):
    @patch.dict(os.environ, {
        "AUTHORIZED_USER_ID": "123",
        "NOTION_DATABASE_ID": "dev-db",
        "NOTION_TOKEN": "dev-token",
    }, clear=True)
    def test_only_configured_user_can_use_bot_and_notion(self):
        self.assertTrue(is_authorized_user(123))
        self.assertFalse(is_authorized_user(456))
        self.assertIsNone(get_user_notion_config(456))
        self.assertEqual(
            get_user_notion_config(123),
            {"database_id": "dev-db", "token": "dev-token"},
        )

    @patch.dict(os.environ, {
        "AUTHORIZED_USER_ID": "123,456",
    }, clear=True)
    def test_rejects_invalid_user_id(self):
        self.assertFalse(is_authorized_user(123))
