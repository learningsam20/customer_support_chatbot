#!/usr/bin/env python3
"""Amazon Bedrock Mantle HTTP helpers for LLM-as-judge scoring.

Chat always goes through AgentCore InvokeHarness (see agentcore_common).
This module is used by run_mantle_evaluation.py when the judge model is a
Mantle catalog id (BEDROCK_EVALUATOR_MODEL_ID) that Bedrock Evaluations
cannot host.
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import Any, Optional

from agentcore_common import REGION


def mantle_api_key() -> str:
    key = (os.getenv("BEDROCK_MANTLE_API_KEY") or "").strip()
    if not key:
        raise SystemExit(
            "Mantle LLM-as-judge requires BEDROCK_MANTLE_API_KEY in .env "
            "(chat itself uses the harness execution role, not this key)."
        )
    return key


def mantle_base_url() -> str:
    configured = (os.getenv("BEDROCK_MANTLE_BASE_URL") or "").strip()
    if configured:
        return configured.rstrip("/")
    return f"https://bedrock-mantle.{REGION}.api.aws/v1"


def _http_json(
    method: str,
    url: str,
    *,
    headers: Optional[dict] = None,
    body: Optional[dict] = None,
    timeout: int = 120,
) -> dict:
    import ssl

    import certifi

    data = None if body is None else json.dumps(body).encode("utf-8")
    req = urllib.request.Request(url, data=data, method=method, headers=headers or {})
    ctx = ssl.create_default_context(cafile=certifi.where())
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as response:
            raw = response.read().decode("utf-8")
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Mantle HTTP {exc.code}: {detail[:800]}") from exc
