"""Tests for writing and migrating the SSM configuration."""
import importlib.util
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "put-parameter-store-config.py"
spec = importlib.util.spec_from_file_location("parameter_writer", SCRIPT)
writer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(writer)

SETTINGS = {
    "TELEGRAM_BOT_TOKEN": "test-token",
    "TELEGRAM_SECRET_TOKEN": "test-secret",
    "OPENAI_API_KEY": "test-key",
    "AUTHORIZED_USER_ID": "123",
    "NOTION_DATABASE_ID": "test-db",
    "NOTION_TOKEN": "test-notion",
}


class ParameterWriterTests(unittest.TestCase):
    def test_migration_preserves_settings_and_uses_managed_key(self):
        with patch.object(sys, "argv", [str(SCRIPT), "dev", "--migrate-key"]), \
             patch.object(writer, "read_settings", return_value=SETTINGS) as read, \
             patch.object(writer.boto3, "client") as client, \
             patch.object(writer.getpass, "getpass") as prompt:
            client.return_value.put_parameter.return_value = {"Version": 2}
            self.assertEqual(writer.main(), 0)
            read.assert_called_once_with("dev")
            prompt.assert_not_called()
            request = client.return_value.put_parameter.call_args.kwargs
            self.assertEqual(request["Name"], "/feirinha-notion-bot/dev/bot-config")
            self.assertEqual(request["KeyId"], "alias/aws/ssm")
            self.assertEqual(request["Tier"], "Standard")
            self.assertTrue(request["Overwrite"])
            self.assertEqual(json.loads(request["Value"]), SETTINGS)

    def test_failed_read_does_not_write(self):
        with patch.object(sys, "argv", [str(SCRIPT), "prod", "--migrate-key"]), \
             patch.object(writer, "read_settings", side_effect=writer.SecretConfigurationError()), \
             patch.object(writer.boto3, "client") as client:
            self.assertEqual(writer.main(), 1)
            client.assert_not_called()

    def test_new_configuration_does_not_overwrite(self):
        with patch.object(sys, "argv", [str(SCRIPT), "prod"]), \
             patch.object(writer.getpass, "getpass", return_value=json.dumps(SETTINGS)), \
             patch.object(writer.boto3, "client") as client:
            client.return_value.put_parameter.return_value = {"Version": 1}
            self.assertEqual(writer.main(), 0)
            request = client.return_value.put_parameter.call_args.kwargs
            self.assertEqual(request["KeyId"], "alias/aws/ssm")
            self.assertFalse(request["Overwrite"])


if __name__ == "__main__":
    unittest.main()
