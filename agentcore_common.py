#!/usr/bin/env python3
"""Shared constants and AWS helpers for the support-chatbot scripts.

All scripts use the default boto3 / AWS CLI credential chain
(environment variables, shared config, SSO, instance role). None of
them accept access keys as arguments.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, Optional

import boto3
from botocore.exceptions import ClientError

HERE = Path(__file__).resolve().parent


def _load_dotenv(path: Path) -> None:
    """Load KEY=VALUE pairs from .env into os.environ (does not override)."""
    if not path.is_file():
        return
    try:
        from dotenv import load_dotenv

        load_dotenv(path)
        return
    except ImportError:
        pass
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip("'").strip('"')
        if key and key not in os.environ:
            os.environ[key] = value


_load_dotenv(HERE / ".env")

REGION = os.getenv("AWS_REGION") or os.getenv("BEDROCK_REGION") or "us-east-1"
DEFAULT_MODEL_ID = "us.amazon.nova-pro-v1:0"
DEFAULT_EVALUATOR_MODEL_ID = "amazon.nova-pro-v1:0"

# Chat and judge models always come from these two vars.
# Put Mantle catalog ids here when USE_BEDROCK_MANTLE=true; Nova/Bedrock ids when false.
MODEL_ID = (os.getenv("BEDROCK_MODEL_ID") or DEFAULT_MODEL_ID).strip()
EVALUATOR_MODEL_ID = (
    os.getenv("BEDROCK_EVALUATOR_MODEL_ID") or DEFAULT_EVALUATOR_MODEL_ID
).strip()


def use_bedrock_mantle() -> bool:
    """Select Mantle API vs AgentCore/Bedrock; does not change MODEL_ID / EVALUATOR_MODEL_ID."""
    return (os.getenv("USE_BEDROCK_MANTLE") or "").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }

TOOL_STACK_NAME = "bug-report-tool-stack"
TESTING_STACK_NAME = "bug-report-testing-stack"
STANDOUT_STACK_NAME = "bug-report-standout-stack"
BOOTSTRAP_STACK_NAME = "bug-report-bootstrap-stack"

GATEWAY_NAME = "support-chatbot-gateway"
GATEWAY_TARGET_NAME = "bugreports"
FAQ_KB_TARGET_NAME = "faqkb"
HARNESS_NAME = "support_chatbot"
TOOL_NAME = "create_bug_report"
CLASSIFY_TOOL_NAME = "classify_message"
FAQ_OBJECT_KEY = "online_shop_faq.md"

SUPPORT_PHONE = "1-800-555-0147"
GUARDRAIL_BLOCKED_MESSAGE = (
    f"I cannot help with that request. Please call human support at "
    f"{SUPPORT_PHONE} (Monday–Friday)."
)
CLASSIFY_CATEGORIES = ("BUG_REPORT", "PLATFORM_QUESTION", "OTHER_REQUEST")

CONFIG_PATH = HERE / "agentcore_config.json"
SYSTEM_PROMPT_PATH = HERE / "system_prompt.txt"
FAQ_PATH = HERE / "online_shop_faq.md"

RETRYABLE_IAM_CODES = {
    "AccessDeniedException",
    "AccessDenied",
    "ValidationException",
    "InvalidParameterException",
}


def aws_session(region: str = REGION) -> boto3.Session:
    """Default-credential session — the same chain the AWS CLI uses.

    Scripts do not hard-code iam_customer_chat. They use whatever identity
    `aws sts get-caller-identity` returns (env vars, shared credentials, SSO).
    """
    return boto3.Session(region_name=region)


def caller_identity() -> Dict[str, str]:
    sts = client("sts")
    response = sts.get_caller_identity()
    return {
        "account": response.get("Account", ""),
        "arn": response.get("Arn", ""),
        "user_id": response.get("UserId", ""),
    }


def print_caller_identity() -> Dict[str, str]:
    identity = caller_identity()
    print(f"AWS identity: {identity['arn']}")
    return identity


def cfn_execution_role_arn(region: str = REGION) -> Optional[str]:
    if not stack_exists(BOOTSTRAP_STACK_NAME, region):
        return None
    return stack_outputs(BOOTSTRAP_STACK_NAME, region).get("CloudFormationExecutionRoleArn")


def client(service: str, region: str = REGION):
    # Harness streams can run for several minutes (model + tools + memory).
    if service in {"bedrock-agentcore", "bedrock-agentcore-control", "bedrock"}:
        from botocore.config import Config

        return aws_session(region).client(
            service,
            config=Config(
                read_timeout=300,
                connect_timeout=30,
                retries={"max_attempts": 3, "mode": "standard"},
            ),
        )
    return aws_session(region).client(service)


def load_config() -> Dict[str, Any]:
    if not CONFIG_PATH.exists():
        return {"region": REGION}
    data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    data.setdefault("region", REGION)
    return data


def save_config(updates: Dict[str, Any]) -> Dict[str, Any]:
    data = load_config()
    data.update(updates)
    data["region"] = data.get("region") or REGION
    CONFIG_PATH.write_text(json.dumps(data, indent=2, default=str) + "\n", encoding="utf-8")
    return data


def stack_exists(stack_name: str, region: str = REGION) -> bool:
    cfn = client("cloudformation", region)
    try:
        cfn.describe_stacks(StackName=stack_name)
        return True
    except ClientError as exc:
        code = exc.response.get("Error", {}).get("Code", "")
        message = str(exc)
        if code in {"ValidationError", "ResourceNotFoundException"} or "does not exist" in message:
            return False
        raise


def stack_outputs(stack_name: str, region: str = REGION) -> Dict[str, str]:
    cfn = client("cloudformation", region)
    try:
        response = cfn.describe_stacks(StackName=stack_name)
    except ClientError as exc:
        raise SystemExit(f"CloudFormation stack {stack_name!r} was not found in {region}: {exc}") from exc
    stacks = response.get("Stacks") or []
    if not stacks:
        raise SystemExit(f"CloudFormation stack {stack_name!r} was not found in {region}")
    return {
        item["OutputKey"]: item["OutputValue"]
        for item in stacks[0].get("Outputs") or []
        if "OutputKey" in item and "OutputValue" in item
    }


def arn_name(arn: str) -> str:
    return arn.rsplit("/", 1)[-1].rsplit(":", 1)[-1]


def tool_stack_identity(outputs: Dict[str, str]) -> Dict[str, str]:
    """Map stack outputs onto the Lambda, table, and shared execution role."""
    lambda_role = outputs.get("LambdaExecutionRoleArn") or ""
    lambda_arn = outputs.get("LambdaFunctionArn") or ""
    table_arn = outputs.get("BugReportsTableArn") or ""
    return {
        "lambda_function_arn": lambda_arn,
        "lambda_function_name": outputs.get("LambdaFunctionName") or arn_name(lambda_arn),
        "table_arn": table_arn,
        "table_name": outputs.get("BugReportsTableName") or arn_name(table_arn),
        "lambda_role_arn": lambda_role,
        "gateway_role_arn": outputs.get("GatewayRoleArn") or lambda_role,
        "harness_role_arn": outputs.get("HarnessRoleArn") or lambda_role,
    }


def standout_config(outputs: Dict[str, str], tool: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    """Map standout-stack outputs onto agentcore_config.json keys."""
    data: Dict[str, Any] = {
        "standout_stack_name": STANDOUT_STACK_NAME,
        "faq_bucket_name": outputs.get("FaqBucketName"),
        "knowledge_base_id": outputs.get("KnowledgeBaseId"),
        "knowledge_base_arn": outputs.get("KnowledgeBaseArn"),
        "data_source_id": outputs.get("DataSourceId"),
        "guardrail_id": outputs.get("GuardrailId"),
        "guardrail_arn": outputs.get("GuardrailArn"),
        "guardrail_version": outputs.get("GuardrailVersion"),
        "gateway_id": outputs.get("GatewayId"),
        "gateway_arn": outputs.get("GatewayArn"),
        "gateway_url": outputs.get("GatewayUrl"),
        "gateway_target_id": outputs.get("GatewayTargetId"),
        "gateway_target_name": GATEWAY_TARGET_NAME,
        "faq_kb_target_id": outputs.get("FaqKbTargetId"),
        "faq_kb_target_name": FAQ_KB_TARGET_NAME,
        "harness_id": outputs.get("HarnessId"),
        "harness_arn": outputs.get("HarnessArn"),
        "harness_name": HARNESS_NAME,
        "gateway_role_arn": outputs.get("AgentCoreExecutionRoleArn"),
        "harness_role_arn": outputs.get("AgentCoreExecutionRoleArn"),
    }
    if tool:
        data.update(
            {
                "tool_stack_name": TOOL_STACK_NAME,
                "lambda_function_arn": tool.get("lambda_function_arn"),
                "lambda_function_name": tool.get("lambda_function_name"),
                "table_name": tool.get("table_name"),
            }
        )
    return {key: value for key, value in data.items() if value}


def wait_until(
    describe: Callable[[], Any],
    *,
    is_done: Callable[[Any], bool],
    is_failed: Optional[Callable[[Any], bool]] = None,
    timeout_seconds: int = 300,
    interval_seconds: float = 5,
    description: str = "resource",
) -> Any:
    deadline = time.time() + timeout_seconds
    last = None
    while time.time() < deadline:
        last = describe()
        if is_failed and is_failed(last):
            raise RuntimeError(f"{description} failed: {last}")
        if is_done(last):
            return last
        status = last if isinstance(last, str) else (last or {}).get("status", last)
        print(f"  waiting for {description} (status={status})")
        time.sleep(interval_seconds)
    raise TimeoutError(f"Timed out waiting for {description}; last value: {last}")


def wait_until_gone(
    describe: Callable[[], Any],
    *,
    timeout_seconds: int = 300,
    interval_seconds: float = 5,
    description: str = "resource",
) -> None:
    deadline = time.time() + timeout_seconds
    while time.time() < deadline:
        try:
            last = describe()
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") in {
                "ResourceNotFoundException",
                "ResourceNotFound",
            }:
                return
            raise
        status = last if isinstance(last, str) else (last or {}).get("status", last)
        print(f"  waiting for {description} to disappear (status={status})")
        time.sleep(interval_seconds)
    raise TimeoutError(f"Timed out waiting for {description} to be deleted")


def retry_on_iam_delay(
    operation: Callable[[], Any],
    *,
    attempts: int = 8,
    delay_seconds: float = 15,
    description: str = "API call",
) -> Any:
    last_error = None
    for attempt in range(1, attempts + 1):
        try:
            return operation()
        except ClientError as exc:
            last_error = exc
            code = exc.response.get("Error", {}).get("Code", "")
            message = str(exc)
            mentions_role = "role" in message.lower()
            if code not in RETRYABLE_IAM_CODES and not mentions_role:
                raise
            print(
                f"  {description} hit {code} (attempt {attempt}/{attempts}); "
                "IAM changes can take a minute to propagate. Retrying..."
            )
            time.sleep(delay_seconds)
    raise RuntimeError(f"{description} still failing after IAM retries") from last_error


def paginate_items(api_call: Callable[..., Dict[str, Any]], key: str, **kwargs) -> Iterable[Dict[str, Any]]:
    token = None
    while True:
        params = dict(kwargs)
        if token:
            params["nextToken"] = token
        response = api_call(**params)
        for item in (
            response.get(key)
            or response.get("items")
            or response.get("gateways")
            or response.get("harnesses")
            or []
        ):
            yield item
        token = response.get("nextToken") or response.get("NextToken")
        if not token:
            return


def unwrap_resource(response: Any, *keys: str) -> Any:
    """Flatten GetX wrappers such as {'harness': {...}}."""
    if not isinstance(response, dict):
        return response
    for key in keys:
        inner = response.get(key)
        if isinstance(inner, dict) and any(
            inner.get(field)
            for field in ("status", "harnessId", "gatewayId", "targetId", "arn", "gatewayArn")
        ):
            return inner
    return response


def find_gateway(control, name: str = GATEWAY_NAME) -> Optional[Dict[str, Any]]:
    for item in paginate_items(control.list_gateways, "items"):
        if item.get("name") == name:
            return unwrap_resource(
                control.get_gateway(gatewayIdentifier=item["gatewayId"]),
                "gateway",
            )
    return None


def find_gateway_target(control, gateway_id: str, name: str = GATEWAY_TARGET_NAME) -> Optional[Dict[str, Any]]:
    for item in paginate_items(
        control.list_gateway_targets,
        "items",
        gatewayIdentifier=gateway_id,
    ):
        if item.get("name") == name:
            return unwrap_resource(
                control.get_gateway_target(
                    gatewayIdentifier=gateway_id,
                    targetId=item["targetId"],
                ),
                "target",
                "gatewayTarget",
            )
    return None


def find_harness(control, name: str = HARNESS_NAME) -> Optional[Dict[str, Any]]:
    for item in paginate_items(control.list_harnesses, "harnesses"):
        if item.get("harnessName") == name:
            return unwrap_resource(
                control.get_harness(harnessId=item["harnessId"]),
                "harness",
            )
    return None


def classify_tool() -> dict:
    return {
        "type": "inline_function",
        "name": CLASSIFY_TOOL_NAME,
        "config": {
            "inlineFunction": {
                "description": (
                    "Classify the customer's latest message into exactly one "
                    "routing category. Only call this when the WHOLE message "
                    "clearly fits one category. If one part reports something "
                    "broken/frozen/erroring/'acting weird' while another part is "
                    "about an order, payment, refund, delivery, subscription or "
                    "account change, do not call this tool - ask one short "
                    "clarifying question first."
                ),
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "category": {
                            "type": "string",
                            "enum": list(CLASSIFY_CATEGORIES),
                            "description": "Exactly one routing category.",
                        }
                    },
                    "required": ["category"],
                },
            }
        },
    }


def gateway_tools(gateway_arn: str) -> list:
    return [
        {
            "type": "agentcore_gateway",
            "name": GATEWAY_TARGET_NAME,
            "config": {
                "agentCoreGateway": {
                    "gatewayArn": gateway_arn,
                    "outboundAuth": {"awsIam": {}},
                }
            },
        },
        classify_tool(),
    ]


def harness_tools(gateway_arn: str) -> list:
    return gateway_tools(gateway_arn)


def harness_model(model_id: Optional[str] = None) -> dict:
    """Harness model config: Bedrock Runtime or Mantle via apiFormat.

    USE_BEDROCK_MANTLE=false → converse_stream (bedrock-runtime), Nova/etc.
    USE_BEDROCK_MANTLE=true  → chat_completions (bedrock-mantle), Mantle catalog ids.
    Override format with BEDROCK_MANTLE_API_FORMAT=responses|chat_completions.
    Low default temperature keeps routing/classification deterministic
    (override with HARNESS_TEMPERATURE).
    """
    mid = (model_id or MODEL_ID).strip()
    try:
        temperature = float(os.getenv("HARNESS_TEMPERATURE", "0.0"))
    except ValueError:
        temperature = 0.0
    if use_bedrock_mantle():
        api_format = (
            os.getenv("BEDROCK_MANTLE_API_FORMAT") or "chat_completions"
        ).strip()
        if api_format not in {"chat_completions", "responses"}:
            api_format = "chat_completions"
        return {
            "bedrockModelConfig": {
                "modelId": mid,
                "apiFormat": api_format,
                "temperature": temperature,
            }
        }
    return {
        "bedrockModelConfig": {
            "modelId": mid,
            "apiFormat": "converse_stream",
            "temperature": temperature,
        }
    }


def bedrock_model(model_id: Optional[str] = None) -> dict:
    """Alias for harness_model() (historically Nova-only)."""
    return harness_model(model_id)


def nova_pro_model() -> dict:
    """Backward-compatible alias for harness_model()."""
    return harness_model()


def require_config(*keys: str) -> Dict[str, Any]:
    data = load_config()
    missing = [key for key in keys if not data.get(key)]
    if missing:
        raise SystemExit(
            f"Missing {', '.join(missing)} in {CONFIG_PATH.name}. "
            "Deploy the standout CloudFormation stack, then run setup_standout.py "
            "and create_harness.py."
        )
    return data


def render_system_prompt() -> str:
    prompt = SYSTEM_PROMPT_PATH.read_text(encoding="utf-8")
    if "{{FAQ}}" in prompt:
        raise SystemExit(
            "system_prompt.txt still contains {{FAQ}}. The FAQ is retrieved from "
            "the managed Knowledge Base — remove the placeholder."
        )
    return prompt


def apply_input_guardrail(text: str, config: Dict[str, Any]) -> Optional[str]:
    """Return the blocked-input message, or None if the prompt may proceed."""
    guardrail_id = config.get("guardrail_id")
    if not guardrail_id:
        return None
    runtime = client("bedrock-runtime", config.get("region") or REGION)
    response = runtime.apply_guardrail(
        guardrailIdentifier=guardrail_id,
        guardrailVersion=str(config.get("guardrail_version") or "DRAFT"),
        source="INPUT",
        content=[{"text": {"text": text}}],
    )
    if response.get("action") != "GUARDRAIL_INTERVENED":
        return None
    for output in response.get("outputs") or []:
        blocked = output.get("text") if isinstance(output, dict) else None
        if blocked:
            return blocked
    return GUARDRAIL_BLOCKED_MESSAGE


def invoke_harness(
    prompt: str,
    *,
    runtime_session_id: str,
    config: Optional[Dict[str, Any]] = None,
    attach_gateway: bool = True,
    on_text: Optional[Callable[[str], None]] = None,
    on_tool: Optional[Callable[[str], None]] = None,
) -> Dict[str, Any]:
    """Apply the guardrail, then always InvokeHarness.

    Model provider is selected by harness_model() from .env:
    Bedrock Runtime (converse_stream) or Bedrock Mantle (chat_completions/responses).
    """
    config = config or require_config("harness_arn")
    blocked = apply_input_guardrail(prompt, config)
    if blocked:
        if on_text:
            on_text(blocked)
        return {"text": blocked, "tools": [], "errors": [], "guardrail": "blocked"}

    data = client("bedrock-agentcore", config.get("region") or REGION)
    model = harness_model()
    kwargs: Dict[str, Any] = {
        "harnessArn": config["harness_arn"],
        "runtimeSessionId": runtime_session_id,
        # Scope managed-memory recall to this session so one customer's
        # conversation never leaks into another's.
        "actorId": runtime_session_id,
        "model": model,
    }
    if attach_gateway:
        gateway_arn = config.get("gateway_arn")
        if not gateway_arn:
            raise SystemExit(
                "Missing gateway_arn in agentcore_config.json. "
                "Deploy cloudformation-standout.yaml and run setup_standout.py."
            )
        kwargs["tools"] = harness_tools(gateway_arn)

    texts: list[str] = []
    tools: list[str] = []
    errors: list[str] = []
    pending_inline: list[Dict[str, Any]] = []
    messages: list[Dict[str, Any]] = [{"role": "user", "content": [{"text": prompt}]}]

    provider = "bedrock-mantle" if use_bedrock_mantle() else "bedrock-runtime"
    failed_classify_calls = 0
    for _ in range(4):
        pending_inline.clear()
        response = data.invoke_harness(**kwargs, messages=messages)
        stream = response.get("stream") or response.get("responseStream") or []
        for event in stream:
            _consume_event(event, texts, tools, errors, pending_inline, on_text, on_tool)
        classify_calls = [
            item for item in pending_inline if item.get("name") == CLASSIFY_TOOL_NAME
        ]
        if not classify_calls:
            break
        # Drop any premature customer text from the classify-only turn.
        texts.clear()
        if _classify_category(classify_calls[-1]) is None:
            # The model called classify_message without a valid category.
            failed_classify_calls += 1
            if failed_classify_calls >= 2:
                # Second failure: stop retrying the tool and let the model route
                # from its own instructions instead of silently defaulting.
                messages = [
                    {"role": "user", "content": [{"text": prompt}]},
                    {
                        "role": "user",
                        "content": [
                            {
                                "text": (
                                    "classify_message did not return a category. "
                                    "Do not call it again. Decide the correct route "
                                    "yourself from your instructions and reply to the "
                                    "customer now. Never ask the customer which "
                                    "category or route applies."
                                )
                            }
                        ],
                    },
                ]
                continue
        messages = _messages_after_classify(prompt, classify_calls)

    return {
        "text": _customer_facing_text("".join(texts)),
        "tools": tools,
        "errors": errors,
        "guardrail": "allowed",
        "endpoint": "bedrock-agentcore",
        "modelProvider": provider,
        "modelId": MODEL_ID,
    }


def _customer_facing_text(content: str) -> str:
    """Drop model chain-of-thought; keep text after the last </think> if present."""
    text = (content or "").strip()
    if not text:
        return ""
    marker = "</think>"
    if marker in text:
        text = text.rsplit(marker, 1)[-1].strip()
    return text


def _classify_category(tool_use: Dict[str, Any]) -> Optional[str]:
    """Return the classified category, or None when the tool call omitted it."""
    raw_input = tool_use.get("input") or {}
    if isinstance(raw_input, str):
        try:
            raw_input = json.loads(raw_input)
        except json.JSONDecodeError:
            raw_input = {}
    category = str((raw_input or {}).get("category") or "").strip().upper()
    if category not in CLASSIFY_CATEGORIES:
        return None
    return category


def _classify_tool_result_message(
    tool_use: Dict[str, Any], category: str
) -> Dict[str, Any]:
    body = {"ok": True, "category": category}
    result: Dict[str, Any] = {
        "content": [{"json": body}, {"text": json.dumps(body)}]
    }
    tool_use_id = tool_use.get("toolUseId")
    if tool_use_id:
        result["toolUseId"] = tool_use_id
    return {"role": "user", "content": [{"toolResult": result}]}


def _messages_after_classify(
    user_prompt: str, classify_calls: list[Dict[str, Any]]
) -> list[Dict[str, Any]]:
    """Keep the customer question in context after classify_message.

    Replacing `messages` with only the tool result drops the question, so the
    model often skips faqkb___Retrieve and hands off to the phone line.
    A classify call without a valid category is rejected with a tool error so
    the model retries with an explicit category instead of being silently
    defaulted to OTHER_REQUEST.
    """
    tool_use = classify_calls[-1]
    category = _classify_category(tool_use)
    if category is None:
        body = {
            "ok": False,
            "error": (
                "missing required parameter 'category'. "
                f"Call classify_message again now and set 'category' to exactly one of "
                f"{', '.join(CLASSIFY_CATEGORIES)} based on the customer's message. "
                "Never ask the customer which category applies."
            ),
        }
        result: Dict[str, Any] = {"content": [{"json": body}, {"text": json.dumps(body)}]}
        tool_use_id = tool_use.get("toolUseId")
        if tool_use_id:
            result["toolUseId"] = tool_use_id
        return [
            {"role": "user", "content": [{"text": user_prompt}]},
            {"role": "user", "content": [{"toolResult": result}]},
        ]
    messages: list[Dict[str, Any]] = [
        {"role": "user", "content": [{"text": user_prompt}]},
        _classify_tool_result_message(tool_use, category),
    ]
    if category == "PLATFORM_QUESTION":
        messages.append(
            {
                "role": "user",
                "content": [
                    {
                        "text": (
                            "classify_message returned PLATFORM_QUESTION. "
                            "Call faqkb___Retrieve with the customer's question now. "
                            "If a retrieved passage explicitly answers it, paraphrase "
                            f"only that passage and do not mention {SUPPORT_PHONE}. "
                            "If nothing retrieved answers it, then use the other-request phone hand-off."
                        )
                    }
                ],
            }
        )
    return messages


def _consume_event(
    event: Dict[str, Any],
    texts: list,
    tools: list,
    errors: list,
    pending_inline: list,
    on_text: Optional[Callable[[str], None]],
    on_tool: Optional[Callable[[str], None]],
) -> None:
    if "contentBlockStart" in event:
        start = event["contentBlockStart"].get("start") or event["contentBlockStart"]
        _maybe_tool(
            start.get("toolUse") if isinstance(start, dict) else None,
            tools,
            pending_inline,
            on_tool,
        )
    if "contentBlockDelta" in event:
        delta = event["contentBlockDelta"].get("delta") or {}
        text = delta.get("text")
        if text:
            texts.append(text)
            if on_text:
                on_text(text)
        _maybe_tool(delta.get("toolUse"), tools, pending_inline, on_tool)
    if "contentBlockStop" in event:
        stop = event["contentBlockStop"]
        _maybe_tool(
            stop.get("toolUse") if isinstance(stop, dict) else None,
            tools,
            pending_inline,
            on_tool,
        )
    for key in ("runtimeClientError", "validationException", "internalServerException"):
        if key in event:
            payload = event[key]
            message = payload.get("message") if isinstance(payload, dict) else str(payload)
            errors.append(f"{key}: {message}")
    if "messageStop" in event:
        reason = (event["messageStop"] or {}).get("stopReason")
        if reason and reason not in {"end_turn", "tool_use", "tool_result", "max_tokens", "stop_sequence"}:
            errors.append(f"messageStop: {reason}")


def _maybe_tool(
    tool_use: Any,
    tools: list,
    pending_inline: list,
    on_tool: Optional[Callable[[str], None]],
) -> None:
    if not isinstance(tool_use, dict):
        return
    name = tool_use.get("name")
    if name and name not in tools:
        tools.append(name)
        if on_tool:
            on_tool(name)
    if name == CLASSIFY_TOOL_NAME:
        _merge_pending_tool(pending_inline, tool_use)


def _merge_pending_tool(pending_inline: list, tool_use: Dict[str, Any]) -> None:
    tool_use_id = tool_use.get("toolUseId")
    current = None
    if tool_use_id:
        for item in pending_inline:
            if item.get("toolUseId") == tool_use_id:
                current = item
                break
    if current is None and pending_inline and not tool_use_id:
        current = pending_inline[-1]
    if current is None:
        current = {"name": CLASSIFY_TOOL_NAME, "input": {}}
        pending_inline.append(current)
    if tool_use_id:
        current["toolUseId"] = tool_use_id
    if tool_use.get("name"):
        current["name"] = tool_use["name"]
    incoming = tool_use.get("input")
    if incoming is None:
        return
    if isinstance(incoming, dict):
        merged = current.get("input") if isinstance(current.get("input"), dict) else {}
        merged.update(incoming)
        current["input"] = merged
        return
    if isinstance(incoming, str):
        existing = current.get("input")
        if isinstance(existing, str):
            current["input"] = existing + incoming
        elif not existing:
            current["input"] = incoming
