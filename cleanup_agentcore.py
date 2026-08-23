#!/usr/bin/env python3
"""Delete leftover AgentCore resources that were not created by CloudFormation.

If bug-report-standout-stack exists, the gateway and harness belong to that
stack — do not delete them here. Use cleanup_stacks.py / teardown.py instead.
"""
from __future__ import annotations

import argparse

from botocore.exceptions import ClientError

from agentcore_common import (
    REGION,
    STANDOUT_STACK_NAME,
    client,
    find_gateway,
    find_gateway_target,
    find_harness,
    load_config,
    save_config,
    stack_exists,
    wait_until_gone,
)


def _ignore_missing(operation, description: str) -> None:
    try:
        operation()
    except ClientError as exc:
        code = exc.response.get("Error", {}).get("Code", "")
        if code in {"ResourceNotFoundException", "ResourceNotFound"}:
            print(f"  {description} already gone")
            return
        raise


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--region", default=REGION)
    args = parser.parse_args()

    if stack_exists(STANDOUT_STACK_NAME, args.region):
        print(
            f"{STANDOUT_STACK_NAME} owns the gateway, harness, guardrail, and "
            "knowledge base. Delete them with: python cleanup_stacks.py"
        )
        return

    config = load_config()
    control = client("bedrock-agentcore-control", args.region)

    harness_id = config.get("harness_id")
    if not harness_id:
        found = find_harness(control)
        harness_id = (found or {}).get("harnessId")
    if harness_id:
        print(f"Deleting leftover harness {harness_id}")
        _ignore_missing(
            lambda: control.delete_harness(harnessId=harness_id, deleteManagedMemory=True),
            "harness",
        )
        wait_until_gone(
            lambda: control.get_harness(harnessId=harness_id),
            description="harness",
        )
    else:
        print("No leftover harness id found; skipping")

    gateway_id = config.get("gateway_id")
    if not gateway_id:
        found = find_gateway(control)
        gateway_id = (found or {}).get("gatewayId")

    target_id = config.get("gateway_target_id")
    if gateway_id and not target_id:
        found = find_gateway_target(control, gateway_id)
        target_id = (found or {}).get("targetId")

    if gateway_id and target_id:
        print(f"Deleting leftover gateway target {target_id}")
        _ignore_missing(
            lambda: control.delete_gateway_target(
                gatewayIdentifier=gateway_id,
                targetId=target_id,
            ),
            "gateway target",
        )
        wait_until_gone(
            lambda: control.get_gateway_target(
                gatewayIdentifier=gateway_id,
                targetId=target_id,
            ),
            description="gateway target",
        )
    else:
        print("No leftover gateway target id found; skipping")

    if gateway_id:
        print(f"Deleting leftover gateway {gateway_id}")
        _ignore_missing(
            lambda: control.delete_gateway(gatewayIdentifier=gateway_id),
            "gateway",
        )
        wait_until_gone(
            lambda: control.get_gateway(gatewayIdentifier=gateway_id),
            description="gateway",
        )
    else:
        print("No leftover gateway id found; skipping")

    for key in (
        "harness_id",
        "harness_arn",
        "gateway_id",
        "gateway_arn",
        "gateway_url",
        "gateway_target_id",
    ):
        config.pop(key, None)
    save_config(config)
    print("Leftover AgentCore resources deleted.")


if __name__ == "__main__":
    main()
