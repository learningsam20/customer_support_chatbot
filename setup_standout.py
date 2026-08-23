#!/usr/bin/env python3
"""Upload the FAQ, ingest the knowledge base, and record stack outputs.

The guardrail, S3 bucket, knowledge base, gateway, and harness are created
only by cloudformation-standout.yaml. This script never calls create_*.
"""
from __future__ import annotations

import argparse

from botocore.exceptions import ClientError

from agentcore_common import (
    FAQ_OBJECT_KEY,
    FAQ_PATH,
    REGION,
    STANDOUT_STACK_NAME,
    TOOL_STACK_NAME,
    client,
    save_config,
    stack_exists,
    stack_outputs,
    standout_config,
    tool_stack_identity,
    wait_until,
)


def _upload_faq(bucket: str, region: str) -> None:
    if not FAQ_PATH.exists():
        raise SystemExit(f"Missing {FAQ_PATH.name}")
    s3 = client("s3", region)
    body = FAQ_PATH.read_bytes()
    print(f"Uploading {FAQ_PATH.name} to s3://{bucket}/{FAQ_OBJECT_KEY}")
    s3.put_object(
        Bucket=bucket,
        Key=FAQ_OBJECT_KEY,
        Body=body,
        ContentType="text/markdown; charset=utf-8",
    )


def _ingest_faq(knowledge_base_id: str, data_source_id: str, region: str) -> None:
    agent = client("bedrock-agent", region)
    print(f"Starting ingestion job for knowledge base {knowledge_base_id}")
    started = agent.start_ingestion_job(
        knowledgeBaseId=knowledge_base_id,
        dataSourceId=data_source_id,
        description="Load online_shop_faq.md into the managed knowledge base",
    )
    job = started.get("ingestionJob") or started
    job_id = job["ingestionJobId"]

    def describe():
        return agent.get_ingestion_job(
            knowledgeBaseId=knowledge_base_id,
            dataSourceId=data_source_id,
            ingestionJobId=job_id,
        ).get("ingestionJob") or {}

    wait_until(
        describe,
        is_done=lambda item: item.get("status") == "COMPLETE",
        is_failed=lambda item: item.get("status") in {"FAILED", "STOPPED"},
        description="FAQ ingestion",
        timeout_seconds=360,
        interval_seconds=8,
    )
    print("FAQ ingestion complete.")


def sync_config(region: str = REGION) -> dict:
    if not stack_exists(STANDOUT_STACK_NAME, region):
        raise SystemExit(
            f"Stack {STANDOUT_STACK_NAME} was not found. "
            "Create it with: python deploy.py --stack standout"
        )
    tool = {}
    if stack_exists(TOOL_STACK_NAME, region):
        tool = tool_stack_identity(stack_outputs(TOOL_STACK_NAME, region))
    config = standout_config(stack_outputs(STANDOUT_STACK_NAME, region), tool)
    config["region"] = region
    return save_config(config)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--region", default=REGION)
    parser.add_argument(
        "--skip-ingest",
        action="store_true",
        help="Only write agentcore_config.json from stack outputs",
    )
    args = parser.parse_args()

    config = sync_config(args.region)
    bucket = config.get("faq_bucket_name")
    knowledge_base_id = config.get("knowledge_base_id")
    data_source_id = config.get("data_source_id")
    if not args.skip_ingest:
        if not bucket:
            raise SystemExit("Standout stack is missing FaqBucketName")
        if not knowledge_base_id or not data_source_id:
            raise SystemExit("Standout stack is missing KnowledgeBaseId or DataSourceId")
        _upload_faq(bucket, args.region)
        _ingest_faq(knowledge_base_id, data_source_id, args.region)

    print("Wrote agentcore_config.json from CloudFormation outputs")
    print(f"  gateway: {config.get('gateway_arn')}")
    print(f"  harness: {config.get('harness_arn')}")
    print(f"  guardrail: {config.get('guardrail_id')} v{config.get('guardrail_version')}")
    print("Next: python create_harness.py  # updates the prompt only")


if __name__ == "__main__":
    try:
        main()
    except ClientError as exc:
        raise SystemExit(f"AWS error: {exc}") from exc
