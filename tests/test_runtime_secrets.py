import json
import os
import unittest
from unittest.mock import patch

from src.runtime_secrets import SecretConfigurationError, _cached_settings, load_runtime_settings, read_settings, validate_settings


class RuntimeSecretsTest(unittest.TestCase):
    def setUp(self):
        _cached_settings.cache_clear()
        self.addCleanup(_cached_settings.cache_clear)
        self.settings = {
            "TELEGRAM_BOT_TOKEN": "bot-token",
            "TELEGRAM_SECRET_TOKEN": "webhook-secret",
            "OPENAI_API_KEY": "api-key",
            "AUTHORIZED_USER_ID": "123",
            "NOTION_DATABASE_ID": "database",
            "NOTION_TOKEN": "notion-token",
        }

    @patch.dict(os.environ, {
        "APP_ENV": "dev",
        "SSM_PARAMETER_PATH": "/feirinha-notion-bot/dev/bot-config",
    }, clear=True)
    @patch("src.runtime_secrets._read_parameter")
    def test_loads_single_user_and_caches_per_window(self, read):
        read.return_value = {"Type": "SecureString", "Value": json.dumps(self.settings)}
        with patch("src.runtime_secrets.time.monotonic", side_effect=(10, 20, 310)):
            self.assertEqual(load_runtime_settings()["AUTHORIZED_USER_ID"], "123")
            self.assertEqual(load_runtime_settings()["TELEGRAM_BOT_TOKEN"], "bot-token")
            read.return_value["Value"] = json.dumps({**self.settings, "OPENAI_API_KEY": "rotated-key"})
            self.assertEqual(load_runtime_settings()["OPENAI_API_KEY"], "rotated-key")
        self.assertEqual(read.call_count, 2)
        read.assert_called_with("/feirinha-notion-bot/dev/bot-config")

    @patch.dict(os.environ, {
        "APP_ENV": "dev",
        "SSM_PARAMETER_PATH": "/feirinha-notion-bot/prod/bot-config",
        "TELEGRAM_BOT_TOKEN": "legacy-token",
    }, clear=True)
    @patch("src.runtime_secrets._read_parameter")
    def test_mismatched_path_rejects_request_without_fallback(self, read):
        with self.assertRaises(SecretConfigurationError):
            load_runtime_settings()["TELEGRAM_BOT_TOKEN"]
        read.assert_not_called()

    @patch.dict(os.environ, {"APP_ENV": "dev", "TELEGRAM_BOT_TOKEN": "legacy-token"}, clear=True)
    def test_missing_path_fails_even_if_local_token_exists(self):
        with self.assertRaises(SecretConfigurationError):
            load_runtime_settings()

    @patch("src.runtime_secrets._read_parameter")
    def test_rejects_malformed_json(self, read):
        read.return_value = {"Type": "SecureString", "Value": "{invalid"}
        with self.assertRaises(SecretConfigurationError):
            read_settings("dev")

    @patch("src.runtime_secrets._read_parameter")
    def test_rejects_unencrypted_parameter(self, read):
        read.return_value = {"Type": "String", "Value": json.dumps(self.settings)}
        with self.assertRaises(SecretConfigurationError):
            read_settings("prod")

    def test_rejects_list_of_user_ids(self):
        settings = {**self.settings, "AUTHORIZED_USER_ID": "123,456"}
        with self.assertRaises(SecretConfigurationError):
            validate_settings(settings)
