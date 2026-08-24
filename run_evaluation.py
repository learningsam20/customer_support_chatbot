#!/usr/bin/env python3
"""Upload the eval JSONL and create a Bedrock Evaluations LLM-as-a-judge job.

Reads EvalDatasetBucketName and BedrockEvalRoleArn from the testing stack.
Uses the default AWS CLI credential chain — no keys are passed in.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
from pathlib import Path

from botocore.exceptions import ClientError

from agentcore_common import (
    EVALUATOR_MODEL_ID,
    REGION,
    TESTING_STACK_NAME,
    client,
    stack_outputs,
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--region", default=REGION)
    parser.add_argument("--dataset", default="submission/output_eval_dataset.jsonl")
    parser.add_argument("--job-name", default=None)
    parser.add_argument("--model-identifier", default="my-support-chatbot")
    args = parser.parse_args()

    from agentcore_common import use_bedrock_mantle

    if use_bedrock_mantle():
        raise SystemExit(
            "USE_BEDROCK_MANTLE=true: Bedrock Evaluations expects Bedrock model ids "
            "(Nova), not Mantle catalog ids. Run:\n"
            "  python run_mantle_evaluation.py --dataset submission/output_eval_dataset.jsonl\n"
            f"Mantle judge model: {EVALUATOR_MODEL_ID}"
        )

    dataset = Path(args.dataset)
    if not dataset.exists():
        raise SystemExit(f"{dataset} not found. Run generate-eval-dataset.py first.")

    outputs = stack_outputs(TESTING_STACK_NAME, args.region)
    bucket = outputs.get("EvalDatasetBucketName")
    role_arn = outputs.get("BedrockEvalRoleArn")
    if not bucket or not role_arn:
        raise SystemExit(
            f"Stack {TESTING_STACK_NAME} is missing EvalDatasetBucketName or BedrockEvalRoleArn"
        )

    s3_key = dataset.name
    s3_uri = f"s3://{bucket}/{s3_key}"
    results_uri = f"s3://{bucket}/results/"

    print(f"Uploading {dataset} to {s3_uri}")
    client("s3", args.region).upload_file(str(dataset), bucket, s3_key)

    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    job_name = args.job_name or f"support-chatbot-eval-{stamp}"

    print(f"Creating evaluation job {job_name}")
    bedrock = client("bedrock", args.region)
    response = bedrock.create_evaluation_job(
        jobName=job_name,
        roleArn=role_arn,
        evaluationConfig={
            "automated": {
                "datasetMetricConfigs": [
                    {
                        "taskType": "General",
                        "dataset": {
                            "name": "support-chatbot-eval-dataset",
                            "datasetLocation": {"s3Uri": s3_uri},
                        },
                        "metricNames": ["Builtin.Correctness"],
                    }
                ],
                "evaluatorModelConfig": {
                    "bedrockEvaluatorModels": [{"modelIdentifier": EVALUATOR_MODEL_ID}]
                },
            }
        },
        inferenceConfig={
            "models": [
                {
                    "precomputedInferenceSource": {
                        "inferenceSourceIdentifier": args.model_identifier
                    }
                }
            ]
        },
        outputDataConfig={"s3Uri": results_uri},
    )
    print(f"Job ARN: {response.get('jobArn')}")
    print("Open Amazon Bedrock → Evaluations in us-east-1 when the job shows Completed.")


if __name__ == "__main__":
    try:
        main()
    except ClientError as exc:
        raise SystemExit(f"AWS error: {exc}") from exc
