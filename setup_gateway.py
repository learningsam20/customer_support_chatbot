#!/usr/bin/env python3
"""Record AgentCore IDs from the standout CloudFormation stack.

The gateway and its targets are created only by cloudformation-standout.yaml.
This script never calls create_gateway or create_gateway_target.
"""
from __future__ import annotations

import argparse

from botocore.exceptions import ClientError

from setup_standout import sync_config
from agentcore_common import GATEWAY_TARGET_NAME, REGION, TOOL_NAME


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--region", default=REGION)
    args = parser.parse_args()

    config = sync_config(args.region)
    print(
        "Gateway is managed by CloudFormation. "
        f"Tool name the model sees: {GATEWAY_TARGET_NAME}___{TOOL_NAME}"
    )
    print(f"Gateway ARN: {config.get('gateway_arn')}")
    print("Wrote agentcore_config.json")


if __name__ == "__main__":
    try:
        main()
    except ClientError as exc:
        raise SystemExit(f"AWS error: {exc}") from exc
