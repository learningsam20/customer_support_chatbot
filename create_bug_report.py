import json
import os
import uuid
from datetime import datetime, timezone

import boto3

table = boto3.resource("dynamodb").Table(os.environ["TABLE_NAME"])

REQUIRED_FIELDS = ("description", "stepsToReproduce", "environment")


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
