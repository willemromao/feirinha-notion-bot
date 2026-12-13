import os
import time
import unittest
from unittest.mock import Mock, patch

from src import worker_handler
from src.domain.receipt_job import JOB_MAX_AGE, ReceiptJob
from src.services.errors import ReceiptNeedsReview, RetryableReceiptError
from tests.test_lambda_handler import SETTINGS


@patch.dict(os.environ, {"APP_ENV": "dev", "RECEIPT_QUEUE_ARN": "dev-arn", "DYNAMODB_TABLE_NAME": "updates"})
@patch.object(worker_handler, "DynamoDBClient")
@patch.object(worker_handler, "load_runtime_settings", return_value=SETTINGS)
@patch.object(worker_handler, "ReceiptProcessingService")
class WorkerHandlerTest(unittest.TestCase):
    def event(self, age=0, arn="dev-arn"):
        job = ReceiptJob(123, 789, 456, 321, int(time.time()) - age, "full", "Pix", None)
        return {"Records": [{"messageId": "message", "eventSource": "aws:sqs", "eventSourceARN": arn, "body": job.encode()}]}

    def test_reports_retryable_and_review_failures_to_sqs(self, service, load, store):
        for exception in (RetryableReceiptError, ReceiptNeedsReview):
            service.return_value.process.side_effect = exception("test")
            result = worker_handler.lambda_handler(self.event(), Mock())
            self.assertEqual(result, {"batchItemFailures": [{"itemIdentifier": "message"}]})

    def test_refuses_other_queue_and_stale_redrive_without_opening_store(self, service, load, store):
        with self.assertRaises(ValueError):
            worker_handler.lambda_handler(self.event(arn="prod-arn"), Mock())
        result = worker_handler.lambda_handler(self.event(age=JOB_MAX_AGE), Mock())
        self.assertEqual(result, {"batchItemFailures": [{"itemIdentifier": "message"}]})
        store.assert_not_called()
