"""Store the one release bundle produced by CodeBuild."""
import hashlib
import json
import os
import re
from pathlib import Path

import boto3

from src.release_health import CHECKPOINT_CONTRACT, QUEUE_CONTRACT


def main() -> None:
    commit = os.environ["SOURCE_COMMIT"]
    execution = os.environ["EXECUTION_ID"]
    if not re.fullmatch(r"[0-9a-f]{40}", commit) or commit != os.environ["CODEBUILD_RESOLVED_SOURCE_VERSION"]:
        raise ValueError("Source revision does not match the pipeline commit")
    if not re.fullmatch(r"[0-9a-f-]{36}", execution):
        raise ValueError("Invalid pipeline execution ID")
    bundle = Path("build/lambda.zip").read_bytes()
    checksum = hashlib.sha256(bundle).hexdigest()
    key = f"releases/{execution}/{commit}/lambda.zip"
    s3 = boto3.client("s3")
    bucket = os.environ["RELEASE_BUCKET"]
    response = s3.put_object(Bucket=bucket, Key=key, Body=bundle, IfNoneMatch="*")
    manifest = {
        "execution": execution, "commit": commit, "sha256": checksum, "version": response["VersionId"],
        "queue_contract": QUEUE_CONTRACT, "checkpoint_contract": CHECKPOINT_CONTRACT,
    }
    payload = json.dumps(manifest, sort_keys=True).encode()
    s3.put_object(Bucket=bucket, Key=f"releases/{execution}/{commit}/manifest.json", Body=payload, IfNoneMatch="*")
    Path("build/manifest.json").write_bytes(payload)
    print(f"Release {execution} commit {commit} sha256 {checksum}")


if __name__ == "__main__":
    main()
