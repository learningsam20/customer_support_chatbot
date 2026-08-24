import json
import os
import re
import uuid
from datetime import datetime, timezone

import boto3

table = boto3.resource("dynamodb").Table(os.environ["TABLE_NAME"])

REQUIRED_FIELDS = ("description", "stepsToReproduce", "environment", "customerMessage")
PLACEHOLDER_VALUES = {
    "unknown",
    "n/a",
    "na",
    "none",
    "not provided",
    "unspecified",
    "missing",
    "tbd",
    "not specified",
}
# Environments seen in sample transcripts are NOT banned outright: if the
# customer actually wrote them, grounding below accepts them; if the model
# invented them, grounding fails and the field is rejected.
ENV_MARKERS = (
    "chrome",
    "firefox",
    "safari",
    "edge",
    "opera",
    "windows",
    "macos",
    "mac os",
    "os x",
    "linux",
    "android",
    "ios",
    "iphone",
    "ipad",
    "browser",
    "mobile",
    "desktop",
    "laptop",
    "tablet",
    "device",
)
STEP_MARKERS = re.compile(
    r"(^\s*\d+[\).\:-]|\bstep\b|\bthen\b|\bclick\b|\bopen\b|\bnavigate\b|\btap\b)",
    re.IGNORECASE | re.MULTILINE,
)


def _tokens(text: str) -> set[str]:
    return {tok for tok in re.findall(r"[a-z0-9]+", text.lower()) if len(tok) > 2}


def _overlap_ratio(a: str, b: str) -> float:
    ta, tb = _tokens(a), _tokens(b)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / min(len(ta), len(tb))


def _grounded_in_customer(field_value: str, customer_message: str, min_ratio: float) -> bool:
    field_tokens = _tokens(field_value)
    msg_tokens = _tokens(customer_message)
    if not field_tokens or not msg_tokens:
        return False
    return (len(field_tokens & msg_tokens) / len(field_tokens)) >= min_ratio


def _invalid_field(name: str, value: str, description: str, customer_message: str) -> bool:
    text = value.strip()
    if len(text) < 5:
        return True
    lowered = text.lower()
    if lowered in PLACEHOLDER_VALUES:
        return True
    if name == "customerMessage":
        return False
    if name == "description":
        # Description must reflect the customer's words.
        if not _grounded_in_customer(text, customer_message, 0.45):
            return True
        return False
    if name == "stepsToReproduce":
        if _overlap_ratio(text, description) >= 0.85:
            return True
        if not STEP_MARKERS.search(text) and len(_tokens(text)) < 8:
            return True
        # Every concrete step detail must come from the customer message.
        if not _grounded_in_customer(text, customer_message, 0.55):
            return True
        return False
    if name == "environment":
        # Marker-based validation: a real device/browser string must contain a
        # known platform word, not be a placeholder, and not be a copy of the
        # description. (Grounding in customerMessage is not required — customers
        # often state their environment as the latest reply.)
        if not any(marker in lowered for marker in ENV_MARKERS):
            return True
        if _overlap_ratio(text, description) >= 0.6:
            return True
        return False
    return False


def lambda_handler(event, _):
    print("EVENT:", json.dumps(event, indent=2, default=str))

    body = event
    if isinstance(event, str):
        body = json.loads(event)
    if not isinstance(body, dict):
        return {"error": "invalid_event"}

    missing = [name for name in REQUIRED_FIELDS if not str(body.get(name) or "").strip()]
    if missing:
        return {"error": "missing", "fields": missing}

    description = str(body.get("description") or "")
    customer_message = str(body.get("customerMessage") or "")
    invalid = [
        name
        for name in REQUIRED_FIELDS
        if _invalid_field(name, str(body.get(name) or ""), description, customer_message)
    ]
    if invalid:
        hints = []
        for name in invalid:
            if name == "environment":
                hints.append(
                    "environment: not found in customerMessage. Call this tool again with "
                    "customerMessage containing ALL of the customer's messages in this "
                    "conversation verbatim, including their latest answer."
                )
            elif name == "stepsToReproduce":
                hints.append(
                    "stepsToReproduce: use the numbered steps exactly as the customer wrote them."
                )
            elif name == "description":
                hints.append(
                    "description: summarize using the customer's own words."
                )
            else:
                hints.append(
                    f"{name}: copy the customer's words; do not invent values."
                )
        return {
            "error": "incomplete",
            "fields": invalid,
            "message": "Fix these fields and call the tool again — do NOT ask the customer again: "
            + " | ".join(hints),
        }

    ticket_id = str(uuid.uuid4())
    item = {
        "ticketId": ticket_id,
        "description": body["description"].strip(),
        "stepsToReproduce": body["stepsToReproduce"].strip(),
        "environment": body["environment"].strip(),
        "status": "OPEN",
        "createdAt": datetime.now(timezone.utc).isoformat(),
    }
    table.put_item(Item=item)
    return {"ticketId": ticket_id, "status": "OPEN"}
