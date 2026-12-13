"""Ensure the deployment fails closed at the release and approval boundaries."""
import base64
import hashlib
import json
import unittest
from unittest.mock import Mock, patch

from scripts.ci.deploy_release import deploy, pause_deploydev_transition, promote_prod, verify_approval, verify_release
from src import lambda_handler, worker_handler


class ReleaseTest(unittest.TestCase):
    def setUp(self):
        self.bundle = b"zip from build"
        self.manifest = {
            "commit": "abc", "execution": "execution",
            "sha256": hashlib.sha256(self.bundle).hexdigest(),
            "queue_contract": 1, "checkpoint_contract": 1,
        }

    def test_bad_bundle_or_contract_fails_before_actions(self):
        with self.assertRaisesRegex(ValueError, "checksum"):
            verify_release(self.manifest, b"tampered", "execution", "abc")
        with self.assertRaisesRegex(ValueError, "migration"):
            verify_release({**self.manifest, "queue_contract": 2}, self.bundle, "execution", "abc")
        with self.assertRaisesRegex(ValueError, "identity"):
            verify_release(self.manifest, self.bundle, "another execution", "abc")
        verify_release(self.manifest, self.bundle, "execution", "abc")

    def test_wrong_approval_execution_or_stale_dev_is_rejected(self):
        pipeline = Mock()
        pipeline.get_pipeline_state.return_value = {"stageStates": [{
            "stageName": "DeployDEV", "inboundTransitionState": {"enabled": False},
        }]}
        action = {"stageName": "Approval", "actionName": "ApprovePROD", "status": "Succeeded",
                  "pipelineExecutionId": "another execution"}
        pipeline.get_paginator.return_value.paginate.return_value = [{"actionExecutionDetails": [action]}]
        lam = Mock()
        lam.get_alias.return_value = {"FunctionVersion": "9"}
        evidence = {"release": self.manifest, "versions": {"worker": "8", "webhook": "7"}, "status": "healthy"}
        functions = {"worker": "dev-worker", "webhook": "dev-webhook"}

        with self.assertRaisesRegex(ValueError, "native approval"):
            verify_approval(pipeline, lam, "pipeline", "execution", functions, evidence, self.manifest)
        action["pipelineExecutionId"] = "execution"
        with self.assertRaisesRegex(ValueError, "no longer"):
            verify_approval(pipeline, lam, "pipeline", "execution", functions, evidence, self.manifest)
        pipeline.get_pipeline_state.return_value["stageStates"][0]["inboundTransitionState"]["enabled"] = True
        with self.assertRaisesRegex(ValueError, "paused during PROD"):
            verify_approval(pipeline, lam, "pipeline", "execution", functions, evidence, self.manifest)

    def test_prod_transition_is_paused_and_restored_around_promotion(self):
        pipeline = Mock()
        pipeline.get_pipeline_state.side_effect = [
            {"stageStates": [{"stageName": "DeployDEV", "inboundTransitionState": {"enabled": True}}]},
            {"stageStates": [{"stageName": "DeployDEV", "inboundTransitionState": {"enabled": False}}]},
        ]
        events = []
        pipeline.disable_stage_transition.side_effect = lambda **_: events.append("pause")
        pipeline.enable_stage_transition.side_effect = lambda **_: events.append("resume")

        with patch("scripts.ci.deploy_release.verify_approval", side_effect=lambda *args: events.append("verify")), \
                patch("scripts.ci.deploy_release.deploy", side_effect=lambda *args: events.append("deploy") or {"status": "healthy"}):
            result = promote_prod(
                pipeline, Mock(), "pipeline", "execution", {"worker": "prod-worker"},
                {"worker": "dev-worker"}, b"bundle", self.manifest, {"status": "healthy"}, Mock(),
            )

        self.assertEqual(events, ["pause", "verify", "deploy", "resume"])
        self.assertEqual(result, {"status": "healthy"})
        pipeline.disable_stage_transition.assert_called_once_with(
            pipelineName="pipeline", stageName="DeployDEV", transitionType="Inbound",
            reason="Promoting the approved release to PROD",
        )

    def test_previously_paused_transition_is_preserved(self):
        pipeline = Mock()
        pipeline.get_pipeline_state.return_value = {
            "stageStates": [{"stageName": "DeployDEV", "inboundTransitionState": {"enabled": False}}],
        }

        with pause_deploydev_transition(pipeline, "pipeline"):
            pass

        pipeline.disable_stage_transition.assert_not_called()
        pipeline.enable_stage_transition.assert_not_called()

    def test_prod_transition_is_restored_when_promotion_fails(self):
        pipeline = Mock()
        pipeline.get_pipeline_state.side_effect = [
            {"stageStates": [{"stageName": "DeployDEV", "inboundTransitionState": {"enabled": True}}]},
            {"stageStates": [{"stageName": "DeployDEV", "inboundTransitionState": {"enabled": False}}]},
        ]

        with patch("scripts.ci.deploy_release.verify_approval"), \
                patch("scripts.ci.deploy_release.deploy", side_effect=RuntimeError("deploy failed")), \
                self.assertRaisesRegex(RuntimeError, "deploy failed"):
            promote_prod(
                pipeline, Mock(), "pipeline", "execution", {"worker": "prod-worker"},
                {"worker": "dev-worker"}, b"bundle", self.manifest, {"status": "healthy"}, Mock(),
            )

        pipeline.enable_stage_transition.assert_called_once_with(
            pipelineName="pipeline", stageName="DeployDEV", transitionType="Inbound",
        )

    def test_active_dev_deployment_blocks_prod_and_reopens_transition(self):
        pipeline = Mock()
        pipeline.get_pipeline_state.side_effect = [
            {"stageStates": [{"stageName": "DeployDEV", "inboundTransitionState": {"enabled": True}}]},
            {"stageStates": [{"stageName": "DeployDEV", "inboundTransitionState": {"enabled": False}}]},
            {"stageStates": [{"stageName": "DeployDEV", "inboundTransitionState": {"enabled": False}}]},
        ]
        active_dev = {"stageName": "DeployDEV", "status": "InProgress"}
        pipeline.get_paginator.return_value.paginate.return_value = [{"actionExecutionDetails": [active_dev]}]
        lam = Mock()
        evidence = {"release": self.manifest, "versions": {}, "status": "healthy"}

        with self.assertRaisesRegex(ValueError, "DEV deployment is still running"), \
                patch("scripts.ci.deploy_release.deploy"):
            promote_prod(
                pipeline, lam, "pipeline", "execution", {}, {}, b"bundle", self.manifest, evidence, Mock(),
            )

        pipeline.enable_stage_transition.assert_called_once_with(
            pipelineName="pipeline", stageName="DeployDEV", transitionType="Inbound",
        )

    @patch("scripts.ci.deploy_release.probe")
    def test_partial_alias_update_records_actual_state_and_fails(self, _probe):
        client = Mock()
        functions = {"worker": "dev-worker", "webhook": "dev-webhook"}
        baseline = {"FunctionVersion": "2", "RevisionId": "lock", "Description": "queue=1;checkpoint=1;baseline"}
        client.get_alias.side_effect = [baseline, baseline, {**baseline, "FunctionVersion": "3"}, baseline]
        expected = base64.b64encode(bytes.fromhex(self.manifest["sha256"])).decode()
        client.get_function_configuration.return_value = {"CodeSha256": expected, "RevisionId": "rv",
                                                         "Environment": {"Variables": {"APP_ENV": "dev"}}}
        client.publish_version.return_value = {"CodeSha256": expected, "Version": "3"}
        client.update_alias.side_effect = [None, RuntimeError("conflict")]
        record = Mock()
        with self.assertRaisesRegex(RuntimeError, "conflict"):
            deploy(client, functions, self.bundle, self.manifest, "dev", record)
        self.assertEqual([c.kwargs["FunctionName"] for c in client.update_alias.call_args_list],
                         ["dev-worker", "dev-webhook"])
        self.assertEqual([c.args[0] for c in record.call_args_list], ["intent", "failed"])
        self.assertEqual(record.call_args.args[1]["observed"], {"worker": "3", "webhook": "2"})


    @patch("scripts.ci.deploy_release.probe")
    def test_waits_using_function_configuration_permission(self, _probe):
        client = Mock()
        expected = base64.b64encode(bytes.fromhex(self.manifest["sha256"])).decode()
        old = {"CodeSha256": "old", "RevisionId": "rev"}
        current = {"CodeSha256": expected, "RevisionId": "new",
                   "Environment": {"Variables": {"APP_ENV": "dev"}}}
        client.get_function_configuration.side_effect = [old, current, old, current]
        baseline = {"FunctionVersion": "1", "RevisionId": "lock", "Description": "queue=1;checkpoint=1;baseline"}
        client.get_alias.side_effect = [baseline, baseline, {"FunctionVersion": "2"}, {"FunctionVersion": "2"}]
        client.publish_version.return_value = {"CodeSha256": expected, "Version": "2"}

        deploy(client, {"worker": "dev-worker", "webhook": "dev-webhook"},
               self.bundle, self.manifest, "dev", Mock())

        self.assertEqual(client.get_waiter.call_count, 2)
        self.assertTrue(all(waiter.args == ("function_updated",) for waiter in client.get_waiter.call_args_list))


class ProbeIsolationTest(unittest.TestCase):
    @patch.object(lambda_handler, "load_runtime_settings", return_value={"TELEGRAM_SECRET_TOKEN": "test"})
    @patch.object(lambda_handler, "probe")
    def test_probe_is_not_available_inside_http_body(self, probe, load):
        response = lambda_handler.lambda_handler({"body": json.dumps({"feirinha_release_probe": 1})}, None)
        self.assertEqual(json.loads(response["body"])["error"], "Unauthorized")
        probe.assert_not_called()

    @patch.object(worker_handler, "probe")
    def test_direct_worker_probe_uses_read_only_dispatch(self, probe):
        context = Mock()
        self.assertIs(worker_handler.lambda_handler({"feirinha_release_probe": 1}, context), probe.return_value)
        probe.assert_called_once_with("worker", context)
