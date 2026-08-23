#!/usr/bin/env python3
"""Amazon Bedrock Mantle (OpenAI-compatible) chat path.

Used when USE_BEDROCK_MANTLE=true. Authenticates with BEDROCK_MANTLE_API_KEY
against https://bedrock-mantle.{region}.api.aws/v1 (or BEDROCK_MANTLE_BASE_URL).
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
import uuid
from typing import Any, Callable, Dict, List, Optional

from agentcore_common import (
    CLASSIFY_CATEGORIES,
    CLASSIFY_TOOL_NAME,
    MODEL_ID,
    REGION,
    TOOL_NAME,
    apply_input_guardrail,
    client,
    load_config,
    render_system_prompt,
)

_SESSIONS: Dict[str, List[Dict[str, Any]]] = {}


def mantle_api_key() -> str:
    key = (os.getenv("BEDROCK_MANTLE_API_KEY") or "").strip()
    if not key:
        raise SystemExit(
            "USE_BEDROCK_MANTLE=true requires BEDROCK_MANTLE_API_KEY in .env"
        )
    return key


def mantle_base_url() -> str:
    configured = (os.getenv("BEDROCK_MANTLE_BASE_URL") or "").strip()
    if configured:
        return configured.rstrip("/")
    return f"https://bedrock-mantle.{REGION}.api.aws/v1"


def _openai_tools() -> list:
    return [
        {
            "type": "function",
            "function": {
                "name": CLASSIFY_TOOL_NAME,
                "description": (
                    "Classify the customer's latest message into exactly one "
                    "routing category."
                ),
                "parameters": {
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
            },
        },
        {
            "type": "function",
            "function": {
                "name": f"bugreports___{TOOL_NAME}",
                "description": (
                    "File a customer bug report after description, "
                    "stepsToReproduce, and environment are collected."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "description": {"type": "string"},
                        "stepsToReproduce": {"type": "string"},
                        "environment": {"type": "string"},
                    },
                    "required": [
                        "description",
                        "stepsToReproduce",
                        "environment",
                    ],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "faqkb___Retrieve",
                "description": (
                    "Retrieve passages from the shop FAQ knowledge base."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {
                            "type": "string",
                            "description": "Customer question to search for.",
                        }
                    },
                    "required": ["query"],
                },
            },
        },
    ]


def _ssl_context():
    import ssl

    try:
        import certifi

        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


def _http_json(
    method: str,
    url: str,
    *,
    headers: Dict[str, str],
    body: Optional[dict] = None,
    timeout: int = 120,
) -> dict:
    data = None if body is None else json.dumps(body).encode("utf-8")
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(
            request, timeout=timeout, context=_ssl_context()
        ) as response:
            raw = response.read().decode("utf-8")
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        hint = ""
        if exc.code == 404 and "does not exist" in detail:
            hint = (
                f" Mantle model {MODEL_ID!r} is not on this endpoint; "
                "set BEDROCK_MODEL_ID to a Mantle-listed id "
                "(e.g. nvidia.nemotron-nano-9b-v2). Nova models are AgentCore/Bedrock Runtime only."
            )
        raise RuntimeError(f"Mantle HTTP {exc.code}: {detail[:800]}{hint}") from exc


def _chat_completion(messages: list) -> dict:
    headers = {
        "Authorization": f"Bearer {mantle_api_key()}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": MODEL_ID,
        "messages": messages,
        "tools": _openai_tools(),
        "tool_choice": "auto",
    }
    return _http_json(
        "POST",
        f"{mantle_base_url()}/chat/completions",
        headers=headers,
        body=payload,
    )


def _parse_args(raw: Any) -> dict:
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str) and raw.strip():
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return {}
    return {}


def _run_tool(name: str, arguments: dict, config: dict) -> dict:
    if name == CLASSIFY_TOOL_NAME:
        category = str(arguments.get("category") or "OTHER_REQUEST").strip().upper()
        if category not in CLASSIFY_CATEGORIES:
            category = "OTHER_REQUEST"
        return {"ok": True, "category": category}

    if name in {f"bugreports___{TOOL_NAME}", TOOL_NAME}:
        lambda_arn = config.get("lambda_function_arn")
        if not lambda_arn:
            return {"error": "missing_lambda_function_arn"}
        lam = client("lambda", config.get("region") or REGION)
        response = lam.invoke(
            FunctionName=lambda_arn,
            InvocationType="RequestResponse",
            Payload=json.dumps(arguments).encode("utf-8"),
        )
        payload = response.get("Payload")
        raw = payload.read().decode("utf-8") if payload else "{}"
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return {"error": "invalid_lambda_payload", "raw": raw[:500]}

    if name == "faqkb___Retrieve" or name.endswith("___Retrieve"):
        kb_id = config.get("knowledge_base_id")
        if not kb_id:
            return {"error": "missing_knowledge_base_id"}
        query = str(
            arguments.get("query") or arguments.get("retrievalQuery") or ""
        ).strip()
        if not query:
            return {"error": "missing_query"}
        agent = client("bedrock-agent-runtime", config.get("region") or REGION)
        try:
            response = agent.retrieve(
                knowledgeBaseId=kb_id,
                retrievalQuery={"text": query},
                retrievalConfiguration={
                    "managedSearchConfiguration": {"numberOfResults": 5}
                },
            )
        except Exception as first:
            # Older / custom KBs still use vectorSearchConfiguration.
            if "managedSearchConfiguration" not in str(first) and "vectorSearch" not in str(first):
                try:
                    response = agent.retrieve(
                        knowledgeBaseId=kb_id,
                        retrievalQuery={"text": query},
                        retrievalConfiguration={
                            "vectorSearchConfiguration": {"numberOfResults": 5}
                        },
                    )
                except Exception:
                    raise first
            else:
                raise
        passages = []
        for item in response.get("retrievalResults") or []:
            content = (item.get("content") or {}).get("text")
            if content:
                passages.append(content)
        return {"passages": passages, "count": len(passages)}

    return {"error": "unknown_tool", "name": name}


def _customer_facing_text(content: str) -> str:
    """Drop model chain-of-thought; keep text after the last </think> if present."""
    text = (content or "").strip()
    if not text:
        return ""
    marker = "</think>"
    if marker in text:
        text = text.rsplit(marker, 1)[-1].strip()
    return text


def invoke_mantle(
    prompt: str,
    *,
    runtime_session_id: str,
    config: Optional[Dict[str, Any]] = None,
    on_text: Optional[Callable[[str], None]] = None,
    on_tool: Optional[Callable[[str], None]] = None,
) -> Dict[str, Any]:
    """Guardrail + Mantle chat completions with local tool execution."""
    config = config or load_config()
    blocked = apply_input_guardrail(prompt, config)
    if blocked:
        if on_text:
            on_text(blocked)
        return {"text": blocked, "tools": [], "errors": [], "guardrail": "blocked"}

    session = _SESSIONS.setdefault(
        runtime_session_id,
        [{"role": "system", "content": render_system_prompt()}],
    )
    session.append({"role": "user", "content": prompt})

    texts: list[str] = []
    tools: list[str] = []
    errors: list[str] = []

    try:
        for _ in range(8):
            completion = _chat_completion(session)
            choices = completion.get("choices") or []
            if not choices:
                errors.append("mantle: empty choices")
                break
            message = choices[0].get("message") or {}
            session.append(message)

            tool_calls = message.get("tool_calls") or []
            content = _customer_facing_text(message.get("content") or "")
            if content:
                texts.append(content)
                if on_text:
                    on_text(content)
            # Keep full assistant message (incl. tool_calls) in session history.

            if not tool_calls:
                break

            for call in tool_calls:
                fn = call.get("function") or {}
                name = fn.get("name") or "unknown"
                args = _parse_args(fn.get("arguments"))
                if name not in tools:
                    tools.append(name)
                    if on_tool:
                        on_tool(name)
                result = _run_tool(name, args, config)
                session.append(
                    {
                        "role": "tool",
                        "tool_call_id": call.get("id") or str(uuid.uuid4()),
                        "content": json.dumps(result),
                    }
                )
    except Exception as exc:
        errors.append(str(exc))

    return {
        "text": "".join(texts),
        "tools": tools,
        "errors": errors,
        "guardrail": "allowed",
        "endpoint": "bedrock-mantle",
    }
