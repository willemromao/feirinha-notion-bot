import json
import os
import unittest
from unittest.mock import patch

from src.telegram.security import get_user_notion_config, is_authorized_user


class UserConfigurationTest(unittest.TestCase):
    @patch.dict(os.environ, {
        "AUTHORIZED_USER_ID": "123",
        "NOTION_DATABASE_ID": "dev-db",
        "NOTION_TOKEN": "dev-token",
        "AUTHORIZED_USER_IDS": "456",
        "NOTION_CONFIG_BY_USER": '{"456":{"database_id":"prod-db","token":"prod-token"}}',
    }, clear=True)
    def test_single_user_configuration_takes_precedence(self):
        self.assertTrue(is_authorized_user(123))
        self.assertFalse(is_authorized_user(456))
        self.assertIsNone(get_user_notion_config(456))
        self.assertEqual(
            get_user_notion_config(123),
            {"database_id": "dev-db", "token": "dev-token"},
        )

    @patch.dict(os.environ, {
        "AUTHORIZED_USER_IDS": "123,456",
        "NOTION_CONFIG_BY_USER": json.dumps({
            "456": {"database_id": "prod-db", "token": "prod-token"},
        }),
    }, clear=True)
    def test_legacy_settings_remain_compatible(self):
        self.assertTrue(is_authorized_user(123))
        self.assertTrue(is_authorized_user(456))
        self.assertEqual(
            get_user_notion_config(456),
            {"database_id": "prod-db", "token": "prod-token"},
        )

    @patch.dict(os.environ, {
        "AUTHORIZED_USER_ID": "123,456",
        "AUTHORIZED_USER_IDS": "123",
    }, clear=True)
    def test_invalid_single_user_does_not_fall_back(self):
        self.assertFalse(is_authorized_user(123))
