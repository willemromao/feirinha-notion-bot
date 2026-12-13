import unittest
from unittest.mock import MagicMock, patch

from src.notion.client import NotionClient, _NotionSession


class NotionClientSchemaTests(unittest.TestCase):
    def setUp(self):
        session = patch("src.notion.client._session", _NotionSession())
        session.start()
        self.addCleanup(session.stop)

    def test_validate_database_properties_accepts_expected_schema(self):
        database_properties = {
            "Produto": {"type": "title"},
            "Data": {"type": "date"},
            "Categoria": {"type": "select"},
            "Tipo": {"type": "rich_text"},
            "Qnt.": {"type": "number"},
            "Valor": {"type": "number"},
            "Desconto": {"type": "number"},
            "Forma de Pagamento": {"type": "select"},
            "ID de Processamento": {"type": "rich_text"},
        }

        mocked_sdk_client = MagicMock()
        mocked_sdk_client.databases.retrieve.return_value = {"properties": database_properties}

        with patch("src.notion.client.Client", return_value=mocked_sdk_client):
            NotionClient(database_id="db123", token="secret")

        mocked_sdk_client.databases.retrieve.assert_called_once_with("db123")

    def test_validate_database_properties_rejects_wrong_type(self):
        database_properties = {
            "Produto": {"type": "title"},
            "Data": {"type": "date"},
            "Categoria": {"type": "select"},
            "Tipo": {"type": "rich_text"},
            "Qnt.": {"type": "number"},
            "Valor": {"type": "rich_text"},
            "Desconto": {"type": "number"},
            "Forma de Pagamento": {"type": "select"},
            "ID de Processamento": {"type": "rich_text"},
        }

        mocked_sdk_client = MagicMock()
        mocked_sdk_client.databases.retrieve.return_value = {"properties": database_properties}

        with patch("src.notion.client.Client", return_value=mocked_sdk_client):
            with self.assertRaises(ValueError) as exc:
                NotionClient(database_id="db123", token="secret")

        self.assertIn("Valor", str(exc.exception))


class NotionSessionTests(unittest.TestCase):
    @patch("src.notion.client.Client")
    def test_reuses_connection_and_closes_it_on_rotation(self, client):
        original = MagicMock()
        rotated = MagicMock()
        client.side_effect = [original, rotated]
        session = _NotionSession()

        self.assertIs(session.client_for("first"), original)
        self.assertIs(session.client_for("first"), original)
        original.close.assert_not_called()
        self.assertIs(session.client_for("second"), rotated)
        original.close.assert_called_once_with()
        rotated.close.assert_not_called()
        self.assertEqual(client.call_count, 2)


if __name__ == "__main__":
    unittest.main()
