#!/usr/bin/env python3
"""Enable CloudWatch Transaction Search + AgentCore runtime log/trace delivery.

AgentCore Evaluations (batch / online) read session spans from CloudWatch.
If Transaction Search is off, or runtime APPLICATION_LOGS/TRACES delivery is
missing, the Evaluations console stays empty even when InvokeHarness succeeds.

Requires IAM from iam-policies/02-data-plane.json (ObservabilitySetup + log read)
and iam-policies/03-bedrock-agentcore.json (AgentCoreEvaluations). Re-attach /
update those managed policies before running this script.

Delivery setup follows:
https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/observability-configure.html
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

import boto3
from botocore.exceptions import ClientError

ACCOUNT = "426084279197"
DEFAULT_REGION = "us-east-1"
DEFAULT_RUNTIME_ID = "harness_support_chatbot-b2I8wf34QK"
POLICY_NAME = "AgentCoreTransactionSearchXRayAccess"


def _account_resource_policy(region: str, account: str, runtime_log_group: str) -> str:
    """Account-level policy: X-Ray Transaction Search + CWL log delivery write."""
    return json.dumps(
        {
            "Version": "2012-10-17",
            "Statement": [
                {
                    "Sid": "TransactionSearchXRayAccess",
                    "Effect": "Allow",
                    "Principal": {"Service": "xray.amazonaws.com"},
                    "Action": "logs:PutLogEvents",
                    "Resource": [
                        f"arn:aws:logs:{region}:{account}:log-group:aws/spans:*",
                        f"arn:aws:logs:{region}:{account}:log-group:/aws/application-signals/data:*",
                        f"arn:aws:logs:{region}:{account}:log-group:{runtime_log_group}:*",
                    ],
                    "Condition": {
                        "ArnLike": {
                            "aws:SourceArn": f"arn:aws:xray:{region}:{account}:*"
                        },
                        "StringEquals": {"aws:SourceAccount": account},
                    },
                },
                {
                    "Sid": "AWSLogDeliveryWrite20150319",
                    "Effect": "Allow",
                    "Principal": {"Service": "delivery.logs.amazonaws.com"},
                    "Action": ["logs:CreateLogStream", "logs:PutLogEvents"],
                    "Resource": [
                        f"arn:aws:logs:{region}:{account}:log-group:{runtime_log_group}:*",
                        f"arn:aws:logs:{region}:{account}:log-group:/aws/bedrock-agentcore/*:*",
                    ],
                    "Condition": {
                        "StringEquals": {"aws:SourceAccount": account},
                        "ArnLike": {
                            "aws:SourceArn": f"arn:aws:logs:{region}:{account}:*"
                        },
                    },
                },
            ],
        }
    )


def _log_group_delivery_policy(
    region: str, account: str, runtime_log_group_arn: str
) -> str:
    """Log-group RESOURCE policy required before CreateDelivery to CWL."""
    return json.dumps(
        {
            "Version": "2012-10-17",
            "Statement": [
                {
                    "Sid": "AWSLogDeliveryWrite20150319",
                    "Effect": "Allow",
                    "Principal": {"Service": "delivery.logs.amazonaws.com"},
                    "Action": ["logs:CreateLogStream", "logs:PutLogEvents"],
                    "Resource": [f"{runtime_log_group_arn}:log-stream:*"],
                    "Condition": {
                        "StringEquals": {"aws:SourceAccount": account},
                        "ArnLike": {
                            "aws:SourceArn": f"arn:aws:logs:{region}:{account}:*"
                        },
                    },
                }
            ],
        }
    )


def _ensure_log_group_delivery_policy(
    logs: Any, *, region: str, account: str, runtime_log_group_arn: str
) -> None:
    """Allow delivery.logs.amazonaws.com to write into the runtime log group.

    Without this, CreateDelivery fails with:
    Access Denied for this Delivery Destination.
    """
    try:
        # RESOURCE-scoped policies must omit policyName.
        logs.put_resource_policy(
            policyDocument=_log_group_delivery_policy(
                region, account, runtime_log_group_arn
            ),
            resourceArn=runtime_log_group_arn,
        )
        print(f"OK put-resource-policy (RESOURCE) on {runtime_log_group_arn}")
    except ClientError as exc:
        print(f"WARN log-group resource policy: {exc}")


def _err_code(exc: ClientError) -> str:
    return exc.response.get("Error", {}).get("Code", "")


def _err_msg(exc: ClientError) -> str:
    return exc.response.get("Error", {}).get("Message", str(exc))


def _ensure_log_group(logs: Any, name: str) -> None:
    try:
        logs.create_log_group(logGroupName=name)
        print(f"OK create-log-group {name}")
    except ClientError as exc:
        if _err_code(exc) in {"ResourceAlreadyExistsException", "ResourceAlreadyExists"}:
            print(f"OK log-group {name} already exists")
            return
        raise


def _find_existing_source_name(
    logs: Any, *, resource_arn: str, log_type: str
) -> str | None:
    """Return the delivery-source name already bound to this runtime+logType."""
    try:
        paginator = logs.get_paginator("describe_delivery_sources")
        for page in paginator.paginate():
            for src in page.get("deliverySources", []):
                arns = src.get("resourceArns") or []
                if resource_arn in arns and src.get("logType") == log_type:
                    return src.get("name")
    except ClientError as exc:
        print(
            f"WARN describe-delivery-sources unavailable ({_err_code(exc)}); "
            "will try known source name candidates."
        )
    return None


def _ensure_delivery_source(
    logs: Any, *, preferred_name: str, resource_arn: str, log_type: str
) -> str:
    """Create or resolve the delivery source name for this runtime + log type.

    CloudWatch allows only one delivery source per (resourceArn, logType). A
    ConflictException about ResourceId means another *name* already owns it —
    that is not the same as preferred_name existing.
    """
    try:
        resp = logs.put_delivery_source(
            name=preferred_name, resourceArn=resource_arn, logType=log_type
        )
        name = (resp.get("deliverySource") or {}).get("name") or preferred_name
        print(f"OK put-delivery-source {name} ({log_type})")
        return name
    except ClientError as exc:
        code = _err_code(exc)
        msg = _err_msg(exc)
        if code in {"ResourceAlreadyExistsException"}:
            print(f"OK delivery-source {preferred_name} already exists")
            return preferred_name
        if code == "ConflictException" and "already been used" in msg.lower():
            existing = _find_existing_source_name(
                logs, resource_arn=resource_arn, log_type=log_type
            )
            if existing:
                print(
                    f"OK reuse existing delivery-source {existing} "
                    f"for {log_type} (preferred name {preferred_name} not used)"
                )
                return existing
            print(
                f"WARN {log_type} delivery-source already exists under an unknown name; "
                f"will probe candidates when creating the delivery."
            )
            return preferred_name
        raise


def _put_cwl_destination(logs: Any, *, name: str, log_group_arn: str) -> str:
    try:
        resp = logs.put_delivery_destination(
            name=name,
            deliveryDestinationType="CWL",
            deliveryDestinationConfiguration={
                "destinationResourceArn": log_group_arn
            },
            outputFormat="json",
        )
        arn = (resp.get("deliveryDestination") or resp).get("arn")
        print(f"OK put-delivery-destination {name} (CWL)")
        if arn:
            return arn
    except ClientError as exc:
        if _err_code(exc) not in {
            "ResourceAlreadyExistsException",
            "ConflictException",
        }:
            raise
        print(f"OK delivery-destination {name} already exists")

    resp = logs.get_delivery_destination(name=name)
    dest = resp.get("deliveryDestination") or resp
    arn = dest.get("arn")
    if not arn:
        raise RuntimeError(f"No ARN on delivery destination {name}: {resp}")
    return arn


def _put_xray_destination(logs: Any, *, name: str) -> str:
    try:
        resp = logs.put_delivery_destination(
            name=name,
            deliveryDestinationType="XRAY",
        )
        arn = (resp.get("deliveryDestination") or resp).get("arn")
        print(f"OK put-delivery-destination {name} (XRAY)")
        if arn:
            return arn
    except ClientError as exc:
        if _err_code(exc) not in {
            "ResourceAlreadyExistsException",
            "ConflictException",
        }:
            raise
        print(f"OK delivery-destination {name} already exists")

    resp = logs.get_delivery_destination(name=name)
    dest = resp.get("deliveryDestination") or resp
    arn = dest.get("arn")
    if not arn:
        raise RuntimeError(f"No ARN on delivery destination {name}: {resp}")
    return arn


def _create_delivery(
    logs: Any,
    *,
    source_names: list[str],
    destination_arn: str,
    label: str,
) -> None:
    last_exc: Exception | None = None
    tried: list[str] = []
    for source_name in source_names:
        if not source_name or source_name in tried:
            continue
        tried.append(source_name)
        try:
            logs.create_delivery(
                deliverySourceName=source_name,
                deliveryDestinationArn=destination_arn,
                tags={"project": "customer_chat"},
            )
            print(f"OK create-delivery {label} (source={source_name})")
            return
        except ClientError as exc:
            last_exc = exc
            code = _err_code(exc)
            msg = _err_msg(exc).lower()
            if code in {"ResourceAlreadyExistsException", "ConflictException"} or (
                "already exists" in msg
            ):
                print(
                    f"OK delivery {label} already linked "
                    f"(source={source_name})"
                )
                return
            if code == "ResourceNotFoundException":
                print(f"WARN delivery-source not found: {source_name}")
                continue
            if code == "AccessDeniedException" and "delivery destination" in msg:
                print(
                    f"WARN CreateDelivery AccessDenied for {source_name} "
                    f"(missing delivery.logs resource policy on the log group?)"
                )
                continue
            raise
    if last_exc:
        raise last_exc
    raise RuntimeError(f"No delivery-source candidates worked for {label}: {tried}")


def _source_name_candidates(runtime_id: str, kind: str) -> list[str]:
    """Official AgentCore names first, then leftovers from earlier script runs."""
    if kind == "logs":
        return [
            f"{runtime_id}-logs-source",
            f"agentcore-{runtime_id}-logs",
            f"{runtime_id}-logs",
        ]
    return [
        f"{runtime_id}-traces-source",
        f"agentcore-{runtime_id}-traces",
        f"{runtime_id}-traces",
    ]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--region", default=DEFAULT_REGION)
    parser.add_argument("--account", default=ACCOUNT)
    parser.add_argument("--runtime-id", default=DEFAULT_RUNTIME_ID)
    parser.add_argument(
        "--sampling-percent",
        type=float,
        default=1.0,
        help="X-Ray Transaction Search indexing percentage (1 = free tier).",
    )
    parser.add_argument(
        "--logs-source-name",
        default="",
        help="Existing APPLICATION_LOGS delivery-source name (CloudWatch → Delivery sources).",
    )
    parser.add_argument(
        "--traces-source-name",
        default="",
        help="Existing TRACES delivery-source name (CloudWatch → Delivery sources).",
    )
    args = parser.parse_args()

    region = args.region
    account = args.account
    runtime_id = args.runtime_id
    runtime_arn = f"arn:aws:bedrock-agentcore:{region}:{account}:runtime/{runtime_id}"
    runtime_log_group = f"/aws/bedrock-agentcore/runtimes/{runtime_id}-DEFAULT"
    runtime_log_group_arn = (
        f"arn:aws:logs:{region}:{account}:log-group:{runtime_log_group}"
    )

    logs = boto3.client("logs", region_name=region)
    xray = boto3.client("xray", region_name=region)

    print("=== 1) CloudWatch Logs resource policy (X-Ray + delivery.logs) ===")
    try:
        logs.put_resource_policy(
            policyName=POLICY_NAME,
            policyDocument=_account_resource_policy(
                region, account, runtime_log_group
            ),
        )
        print(f"OK put-resource-policy {POLICY_NAME} (ACCOUNT)")
    except ClientError as exc:
        print(f"FAIL put-resource-policy: {exc}", file=sys.stderr)
        print(
            "Update/attach iam-policies/02-data-plane.json (ObservabilitySetup), then retry.",
            file=sys.stderr,
        )
        return 1

    print("=== 2) X-Ray trace segment destination = CloudWatchLogs ===")
    try:
        dest = xray.get_trace_segment_destination()
        print(
            f"current destination={dest.get('Destination')} status={dest.get('Status')}"
        )
        if dest.get("Destination") != "CloudWatchLogs" or dest.get("Status") != "ACTIVE":
            xray.update_trace_segment_destination(Destination="CloudWatchLogs")
            print("OK update-trace-segment-destination CloudWatchLogs")
        else:
            print("OK Transaction Search already ACTIVE -> CloudWatchLogs")
    except ClientError as exc:
        print(f"WARN get-trace-segment-destination: {exc}")
        try:
            xray.update_trace_segment_destination(Destination="CloudWatchLogs")
            print("OK update-trace-segment-destination CloudWatchLogs")
        except ClientError as update_exc:
            print(f"FAIL xray destination: {update_exc}", file=sys.stderr)
            print(
                "Re-attach iam-policies/02-data-plane.json including xray:* "
                "Transaction Search actions, or enable Transaction Search in "
                "CloudWatch console (Settings → X-Ray traces).",
                file=sys.stderr,
            )
            return 1

    print("=== 3) Optional indexing rule sampling ===")
    try:
        xray.update_indexing_rule(
            Name="Default",
            Rule={
                "Probabilistic": {
                    "DesiredSamplingPercentage": args.sampling_percent
                }
            },
        )
        print(f"OK update-indexing-rule Default -> {args.sampling_percent}%")
    except ClientError as exc:
        print(f"WARN update-indexing-rule skipped: {exc}")

    print("=== 4) Runtime delivery (APPLICATION_LOGS -> CWL, TRACES -> XRAY) ===")
    try:
        _ensure_log_group(logs, runtime_log_group)
        _ensure_log_group_delivery_policy(
            logs,
            region=region,
            account=account,
            runtime_log_group_arn=runtime_log_group_arn,
        )

        if args.logs_source_name:
            logs_source = args.logs_source_name
            print(f"OK using --logs-source-name {logs_source}")
        else:
            logs_source = _ensure_delivery_source(
                logs,
                preferred_name=f"{runtime_id}-logs-source",
                resource_arn=runtime_arn,
                log_type="APPLICATION_LOGS",
            )
        if args.traces_source_name:
            traces_source = args.traces_source_name
            print(f"OK using --traces-source-name {traces_source}")
        else:
            traces_source = _ensure_delivery_source(
                logs,
                preferred_name=f"{runtime_id}-traces-source",
                resource_arn=runtime_arn,
                log_type="TRACES",
            )

        logs_dest_arn = _put_cwl_destination(
            logs,
            name=f"{runtime_id}-logs-destination",
            log_group_arn=runtime_log_group_arn,
        )
        traces_dest_arn = _put_xray_destination(
            logs,
            name=f"{runtime_id}-traces-destination",
        )

        _create_delivery(
            logs,
            source_names=[logs_source, *_source_name_candidates(runtime_id, "logs")],
            destination_arn=logs_dest_arn,
            label="APPLICATION_LOGS",
        )
        _create_delivery(
            logs,
            source_names=[
                traces_source,
                *_source_name_candidates(runtime_id, "traces"),
            ],
            destination_arn=traces_dest_arn,
            label="TRACES",
        )
    except ClientError as exc:
        print(f"FAIL delivery setup: {exc}", file=sys.stderr)
        msg = _err_msg(exc)
        if "Delivery Destination" in msg or "delivery destination" in msg.lower():
            print(
                "\nCreateDelivery needs a log-group resource policy allowing "
                "delivery.logs.amazonaws.com (CreateLogStream/PutLogEvents). "
                "Re-run this script (it now sets that policy), or check IAM for "
                "logs:PutResourcePolicy on the runtime log group.\n",
                file=sys.stderr,
            )
        else:
            print(
                "\nIf sources cannot be listed, re-attach ObservabilitySetup from "
                "iam-policies/02-data-plane.json, or pass:\n"
                "  --logs-source-name <NAME> --traces-source-name <NAME>\n",
                file=sys.stderr,
            )
        return 1

    print("=== 5) Sanity: log group + AgentCore eval IAM ===")
    try:
        groups = logs.describe_log_groups(logGroupNamePrefix=runtime_log_group)
        for g in groups.get("logGroups", []):
            print(
                f"logGroup={g.get('logGroupName')} storedBytes={g.get('storedBytes')}"
            )
    except ClientError as exc:
        print(f"WARN describe-log-groups: {exc}")

    try:
        ctrl = boto3.client("bedrock-agentcore-control", region_name=region)
        configs = ctrl.list_online_evaluation_configs()
        print(
            "OK list-online-evaluation-configs "
            f"count={len(configs.get('onlineEvaluationConfigs', configs.get('onlineEvaluationConfigSummaries', [])))}"
        )
    except ClientError as exc:
        print(f"WARN list-online-evaluation-configs: {exc}")
        print(
            "Attach updated iam-policies/03-bedrock-agentcore.json for Evaluations APIs."
        )

    print(
        "\nNext:\n"
        f"  1. Wait ~10 minutes after first enable.\n"
        f"  2. Generate traffic: python generate-eval-dataset.py ...\n"
        f"  3. Confirm spans/logs (storedBytes > 0) on {runtime_log_group} "
        f"and/or aws/spans.\n"
        f"  4. Start a batch eval in AgentCore → Evaluations targeting runtime "
        f"{runtime_id}.\n"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
