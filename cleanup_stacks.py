#!/usr/bin/env python3
"""Empty S3 buckets, then delete the standout, testing, and tool stacks.

Run cleanup_agentcore.py first only if a previous Python-created gateway
or harness is still around. CloudFormation-managed resources are deleted
with the standout stack.
"""
from __future__ import annotations

import argparse
import subprocess
import sys

from botocore.exceptions import ClientError

from agentcore_common import (
    BOOTSTRAP_STACK_NAME,
    REGION,
    STANDOUT_STACK_NAME,
    TESTING_STACK_NAME,
    TOOL_STACK_NAME,
    cfn_execution_role_arn,
    stack_exists,
    stack_outputs,
)


def _empty_bucket(bucket: str, region: str) -> None:
    cmd = [
        "aws",
        "s3",
        "rm",
        f"s3://{bucket}",
        "--recursive",
        "--region",
        region,
    ]
    print(" ".join(cmd))
    subprocess.run(cmd, check=True)
    print(f"Emptied s3://{bucket}")


def _delete_stack(stack_name: str, region: str, *, role_arn: str | None = None) -> None:
    if not stack_exists(stack_name, region):
        print(f"Stack {stack_name} is not present; skipping")
        return
    cmd = [
        "aws",
        "cloudformation",
        "delete-stack",
        "--stack-name",
        stack_name,
        "--region",
        region,
    ]
    if role_arn:
        cmd.extend(["--role-arn", role_arn])
    print(" ".join(cmd))
    subprocess.run(cmd, check=True)
    wait = [
        "aws",
        "cloudformation",
        "wait",
        "stack-delete-complete",
        "--stack-name",
        stack_name,
        "--region",
        region,
    ]
    print(" ".join(wait))
    subprocess.run(wait, check=True)


def _empty_stack_bucket(stack_name: str, output_key: str, region: str) -> None:
    try:
        outputs = stack_outputs(stack_name, region)
    except SystemExit as exc:
        print(exc)
        return
    except ClientError as exc:
        print(f"Could not read {stack_name} outputs ({exc}); continuing")
        return
    bucket = outputs.get(output_key)
    if not bucket:
        return
    print(f"Emptying {output_key} bucket {bucket}")
    _empty_bucket(bucket, region)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--region", default=REGION)
    args = parser.parse_args()

    role_arn = cfn_execution_role_arn(args.region)
    _empty_stack_bucket(STANDOUT_STACK_NAME, "FaqBucketName", args.region)
    try:
        _delete_stack(STANDOUT_STACK_NAME, args.region, role_arn=role_arn)
    except subprocess.CalledProcessError:
        print(f"Failed to delete {STANDOUT_STACK_NAME} — empty the FAQ bucket and retry.")
        raise

    _empty_stack_bucket(TESTING_STACK_NAME, "EvalDatasetBucketName", args.region)
    try:
        _delete_stack(TESTING_STACK_NAME, args.region, role_arn=role_arn)
    except subprocess.CalledProcessError:
        print(f"Failed to delete {TESTING_STACK_NAME} — empty the bucket and retry.")
        raise

    _delete_stack(TOOL_STACK_NAME, args.region, role_arn=role_arn)
    _delete_stack(BOOTSTRAP_STACK_NAME, args.region)
    print("CloudFormation stacks deleted.")


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as exc:
        sys.exit(exc.returncode)
