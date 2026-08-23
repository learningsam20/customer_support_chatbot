#!/usr/bin/env python3
"""Deploy the CloudFormation stacks with the default AWS CLI credentials.

Uses whatever identity `aws sts get-caller-identity` returns (not a
hard-coded iam_customer_chat user). IAM roles and Bedrock policies live
in the templates. If bug-report-bootstrap-stack exists, later stacks are
deployed with --role-arn so CloudFormation assumes the Bedrock-capable
execution role from that template.
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

from generate_cloudformation_tool import main as generate_tool_template
from agentcore_common import (
    BOOTSTRAP_STACK_NAME,
    GATEWAY_NAME,
    HARNESS_NAME,
    HERE,
    REGION,
    STANDOUT_STACK_NAME,
    TESTING_STACK_NAME,
    TOOL_STACK_NAME,
    cfn_execution_role_arn,
    client,
    find_gateway,
    find_harness,
    print_caller_identity,
    stack_exists,
    stack_outputs,
    tool_stack_identity,
)


def _deploy(
    template: Path,
    stack_name: str,
    region: str,
    *,
    parameter_overrides: list[str] | None = None,
    role_arn: str | None = None,
) -> None:
    cmd = [
        "aws",
        "cloudformation",
        "deploy",
        "--template-file",
        str(template),
        "--stack-name",
        stack_name,
        "--capabilities",
        "CAPABILITY_IAM",
        "CAPABILITY_NAMED_IAM",
        "--region",
        region,
    ]
    if role_arn:
        cmd.extend(["--role-arn", role_arn])
    if parameter_overrides:
        cmd.extend(["--parameter-overrides", *parameter_overrides])
    print(" ".join(cmd))
    subprocess.run(cmd, check=True, cwd=HERE)


def _ensure_no_api_created_agentcore(region: str) -> None:
    """Standout names collide if a previous Python script already created them."""
    if stack_exists(STANDOUT_STACK_NAME, region):
        return
    try:
        control = client("bedrock-agentcore-control", region)
        gateway = find_gateway(control, GATEWAY_NAME)
        harness = find_harness(control, HARNESS_NAME)
    except Exception as exc:
        print(f"Could not check for leftover AgentCore resources ({exc}); continuing")
        return
    leftovers = []
    if gateway:
        leftovers.append(f"gateway {gateway.get('gatewayId')}")
    if harness:
        leftovers.append(f"harness {harness.get('harnessId')}")
    if leftovers:
        raise SystemExit(
            "Found AgentCore resources created outside CloudFormation: "
            + ", ".join(leftovers)
            + ". Delete them first with: python cleanup_agentcore.py"
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--region", default=REGION)
    parser.add_argument(
        "--stack",
        choices=("bootstrap", "tool", "testing", "standout", "all"),
        default="all",
        help="Which stack to deploy (default: bootstrap, tool, testing, and standout)",
    )
    args = parser.parse_args()

    print_caller_identity()

    if args.stack in {"bootstrap", "all"}:
        # Bootstrap must use the caller's credentials so CloudFormation can
        # create the execution role. Do not pass --role-arn here.
        _deploy(HERE / "cloudformation-bootstrap.yaml", BOOTSTRAP_STACK_NAME, args.region)

    role_arn = cfn_execution_role_arn(args.region)
    if role_arn:
        print(f"Later stacks will use CloudFormation role {role_arn}")

    if args.stack in {"tool", "all"}:
        print("Embedding create_bug_report.py into cloudformation-tool.yaml")
        generate_tool_template()
        _deploy(
            HERE / "cloudformation-tool.yaml",
            TOOL_STACK_NAME,
            args.region,
            role_arn=role_arn,
        )
    if args.stack in {"testing", "all"}:
        _deploy(
            HERE / "cloudformation-testing.yaml",
            TESTING_STACK_NAME,
            args.region,
            role_arn=role_arn,
        )
    if args.stack in {"standout", "all"}:
        _ensure_no_api_created_agentcore(args.region)
        identity_map = tool_stack_identity(stack_outputs(TOOL_STACK_NAME, args.region))
        lambda_arn = identity_map.get("lambda_function_arn")
        if not lambda_arn:
            raise SystemExit(
                f"{TOOL_STACK_NAME} is missing LambdaFunctionArn. "
                "Deploy the tool stack first."
            )
        _deploy(
            HERE / "cloudformation-standout.yaml",
            STANDOUT_STACK_NAME,
            args.region,
            parameter_overrides=[f"LambdaFunctionArn={lambda_arn}"],
            role_arn=role_arn,
        )
    print("Deploy finished.")


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as exc:
        sys.exit(exc.returncode)
