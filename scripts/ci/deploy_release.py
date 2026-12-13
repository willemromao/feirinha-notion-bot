"""Publish a verified pipeline release and move the two live aliases."""
import base64
import hashlib
import json
import os
import re
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

import boto3

KINDS = ("worker", "webhook")
CONTRACT = {"queue_contract": 1, "checkpoint_contract": 1}


def require(condition, error):
    if not condition:
        raise ValueError(error)


@contextmanager
def pause_deploydev_transition(pipeline, name):
    state = pipeline.get_pipeline_state(name=name)
    stage, = [stage for stage in state["stageStates"] if stage["stageName"] == "DeployDEV"]
    enabled = stage.get("inboundTransitionState", {}).get("enabled")
    require(isinstance(enabled, bool), "Could not determine DeployDEV transition state")
    changed = enabled
    failed = False
    try:
        if changed:
            pipeline.disable_stage_transition(
                pipelineName=name,
                stageName="DeployDEV",
                transitionType="Inbound",
                reason="Promoting the approved release to PROD",
            )
            state = pipeline.get_pipeline_state(name=name)
            stage, = [stage for stage in state["stageStates"] if stage["stageName"] == "DeployDEV"]
            require(stage.get("inboundTransitionState", {}).get("enabled") is False,
                    "Could not pause the DeployDEV transition")
        yield
    except BaseException:
        failed = True
        raise
    finally:
        if changed:
            try:
                pipeline.enable_stage_transition(
                    pipelineName=name, stageName="DeployDEV", transitionType="Inbound",
                )
            except Exception as error:
                if failed:
                    print(f"URGENT: could not restore DeployDEV transition; re-enable it manually: {error}")
                else:
                    raise RuntimeError(
                        "PROD deployment finished, but DeployDEV transition could not be restored"
                    ) from error


def verify_release(manifest, bundle, execution, commit):
    require(manifest["execution"] == execution and manifest["commit"] == commit, "Release identity mismatch")
    require(hashlib.sha256(bundle).hexdigest() == manifest["sha256"], "ZIP checksum mismatch")
    require(all(manifest[key] == value for key, value in CONTRACT.items()),
            "Queue or DynamoDB checkpoint contract requires a manual migration")


def aliases(client, functions):
    return {kind: client.get_alias(FunctionName=name, Name="live") for kind, name in functions.items()}


def versions(pair):
    return {kind: alias["FunctionVersion"] for kind, alias in pair.items()}


def probe(client, function, qualifier, kind, environment, version):
    response = client.invoke(
        FunctionName=function, Qualifier=qualifier,
        Payload=json.dumps({"feirinha_release_probe": 1}).encode(),
    )
    require(response["StatusCode"] == 200 and not response.get("FunctionError"), f"{kind} probe invocation failed")
    require(json.load(response["Payload"]) == {
        "ok": True, "kind": kind, "environment": environment, "version": version, **CONTRACT,
    }, f"{kind} probe did not verify the published version")


def verify_live_sources(client, gateway, functions, api_id, integration_id, mapping_id):
    integration = gateway.get_integration(ApiId=api_id, IntegrationId=integration_id)
    mapping = client.get_event_source_mapping(UUID=mapping_id)
    webhook_arn = client.get_function_configuration(FunctionName=functions["webhook"])["FunctionArn"]
    worker_arn = client.get_function_configuration(FunctionName=functions["worker"])["FunctionArn"]
    require(integration["IntegrationUri"] in {
        webhook_arn + ":live",
        f"arn:{webhook_arn.split(':')[1]}:apigateway:{webhook_arn.split(':')[3]}:lambda:path/2015-03-31/functions/{webhook_arn}:live/invocations",
    }, "API Gateway is not routed to the live webhook")
    require(mapping["FunctionArn"] == worker_arn + ":live" and mapping["State"] == "Enabled",
            "SQS is not routed to the live worker")


def verify_approval(pipeline, client, name, execution, dev_functions, evidence, manifest):
    require(evidence["release"] == manifest and evidence["status"] == "healthy", "DEV evidence mismatch")
    stage, = [stage for stage in pipeline.get_pipeline_state(name=name)["stageStates"] if stage["stageName"] == "DeployDEV"]
    require(stage.get("inboundTransitionState", {}).get("enabled") is False,
            "DeployDEV transition must be paused during PROD promotion")
    actions = [
        action for page in pipeline.get_paginator("list_action_executions").paginate(pipelineName=name)
        for action in page["actionExecutionDetails"]
    ]
    require(not any(action["stageName"] == "DeployDEV" and action["status"] == "InProgress" for action in actions),
            "A DEV deployment is still running")
    require(any(action["stageName"] == "Approval" and action["actionName"] == "ApprovePROD"
                and action["pipelineExecutionId"] == execution and action["status"] == "Succeeded"
                for action in actions), "This execution does not have a native approval")
    require(versions(aliases(client, dev_functions)) == evidence["versions"], "DEV is no longer on the approved release")
    expected_sha = base64.b64encode(bytes.fromhex(manifest["sha256"])).decode()
    for kind, function in dev_functions.items():
        config = client.get_function_configuration(FunctionName=function, Qualifier=evidence["versions"][kind])
        require(config["CodeSha256"] == expected_sha, "DEV published checksum does not match")


def deploy(client, functions, bundle, manifest, environment, record):
    previous = aliases(client, functions)
    require(not any(alias.get("RoutingConfig", {}).get("AdditionalVersionWeights") for alias in previous.values()),
            "Weighted aliases must be resolved before deployment")
    require(len({alias.get("Description") for alias in previous.values()}) == 1,
            "A partially applied live release must be reconciled before this deployment")
    for kind, alias in previous.items():
        description = alias.get("Description", "")
        require(description == "queue=1;checkpoint=1;baseline" or description.startswith("queue=1;checkpoint=1;execution="),
                f"Unrecognized live {kind} contract")

    expected = base64.b64encode(bytes.fromhex(manifest["sha256"])).decode()
    candidates = {}
    for kind in KINDS:
        function = functions[kind]
        latest = client.get_function_configuration(FunctionName=function)
        if latest["CodeSha256"] != expected:
            client.update_function_code(FunctionName=function, ZipFile=bundle, RevisionId=latest["RevisionId"])
            client.get_waiter("function_updated").wait(FunctionName=function)
            latest = client.get_function_configuration(FunctionName=function)
        require(latest["CodeSha256"] == expected and latest["Environment"]["Variables"]["APP_ENV"] == environment,
                "Unexpected Lambda code or environment before publishing")
        candidate = client.publish_version(FunctionName=function, RevisionId=latest["RevisionId"], CodeSha256=expected)
        require(candidate["CodeSha256"] == expected, "Published version has unexpected checksum")
        candidates[kind] = candidate["Version"]
        probe(client, function, candidate["Version"], kind, environment, candidate["Version"])

    record("intent", {"release": manifest, "previous": versions(previous), "versions": candidates})
    try:
        for kind in KINDS:
            client.update_alias(
                FunctionName=functions[kind], Name="live", FunctionVersion=candidates[kind],
                RevisionId=previous[kind]["RevisionId"],
                Description=f"queue=1;checkpoint=1;execution={manifest['execution']}",
            )
        require(versions(aliases(client, functions)) == candidates, "Live aliases do not match the candidates")
        for kind, function in functions.items():
            probe(client, function, "live", kind, environment, candidates[kind])
    except Exception:
        observed = versions(aliases(client, functions))
        print(f"Alias update requires inspection: previous={versions(previous)} observed={observed} target={candidates}")
        record("failed", {"release": manifest, "previous": versions(previous), "versions": candidates, "observed": observed})
        raise
    evidence = {"release": manifest, "previous": versions(previous), "versions": candidates, "status": "healthy"}
    record("healthy", evidence)
    return evidence


def promote_prod(pipeline, client, name, execution, functions, dev_functions, bundle, manifest, evidence, record):
    with pause_deploydev_transition(pipeline, name):
        verify_approval(pipeline, client, name, execution, dev_functions, evidence, manifest)
        return deploy(client, functions, bundle, manifest, "prod", record)


def main():
    environment = os.environ["DEPLOY_ENV"]
    pipeline_name = os.environ["PIPELINE_NAME"]
    execution = os.environ["EXECUTION_ID"]
    commit = os.environ["SOURCE_COMMIT"]
    require(environment in {"dev", "prod"}, "Invalid deploy environment")
    require(os.environ["CODEBUILD_INITIATOR"] == f"codepipeline/{pipeline_name}", "Direct CodeBuild runs cannot deploy")
    require(re.fullmatch(r"[0-9a-f-]{36}", execution) and re.fullmatch(r"[0-9a-f]{40}", commit),
            "Invalid release identifiers")
    prefix = f"releases/{execution}/{commit}"
    s3 = boto3.client("s3")
    bucket = os.environ["RELEASE_BUCKET"]
    manifest = json.load(s3.get_object(Bucket=bucket, Key=f"{prefix}/manifest.json")["Body"])
    require(manifest == json.loads(Path("manifest.json").read_text()), "Build output differs from S3 manifest")
    bundle = s3.get_object(Bucket=bucket, Key=f"{prefix}/lambda.zip", VersionId=manifest["version"])["Body"].read()
    verify_release(manifest, bundle, execution, commit)
    functions = {kind: os.environ[kind.upper() + "_FUNCTION"] for kind in KINDS}
    client = boto3.client("lambda")
    verify_live_sources(
        client, boto3.client("apigatewayv2"), functions, os.environ["API_ID"],
        os.environ["API_INTEGRATION_ID"], os.environ["QUEUE_MAPPING_ID"],
    )
    attempt = uuid4().hex

    def record(status, evidence):
        s3.put_object(
            Bucket=bucket, Key=f"{prefix}/{environment}/{attempt}-{status}.json",
            Body=json.dumps(evidence, sort_keys=True).encode(), IfNoneMatch="*",
        )

    if environment == "prod":
        evidence = json.load(s3.get_object(Bucket=bucket, Key=f"{prefix}/dev/verified.json")["Body"])
        evidence = promote_prod(
            boto3.client("codepipeline"), client, pipeline_name, execution, functions,
            {kind: os.environ["DEV_" + kind.upper() + "_FUNCTION"] for kind in KINDS},
            bundle, manifest, evidence, record,
        )
    else:
        evidence = deploy(client, functions, bundle, manifest, environment, record)
    if environment == "dev":
        s3.put_object(
            Bucket=bucket, Key=f"{prefix}/dev/verified.json", Body=json.dumps(evidence).encode(), IfNoneMatch="*",
        )
    output = evidence["versions"]
    Path("/tmp/feirinha-deploy-result").write_text(f"{output['worker']} {output['webhook']} {manifest['sha256']}\n")
    print(f"{environment}: release {execution} commit {commit} sha256 {manifest['sha256']} versions {output}")


if __name__ == "__main__":
    main()
