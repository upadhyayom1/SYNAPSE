"""Generate checked-in API, SSE and example contracts without running application lifespan."""

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.agents.factory import build_default_agent_configs  # noqa: E402
from app.api.routes.navigation import SCENARIOS  # noqa: E402
from app.main import create_app  # noqa: E402
from app.schemas.events import PLATFORM_EVENT_TYPES, DebateEvent, DebateEventType  # noqa: E402
from app.schemas.judge import JudgeVerdict  # noqa: E402
from app.schemas.trace import ToolCallRecord  # noqa: E402
from app.services.runs import CommandInput, DebateInput, RunCreation  # noqa: E402


def event_schema():
    envelope = DebateEvent.model_json_schema(by_alias=True)
    required = [
        "v",
        "eventId",
        "sessionId",
        "attempt",
        "environmentRevision",
        "type",
        "timestamp",
        "round",
        "agentId",
        "payload",
    ]
    definitions = {"DebateEvent": envelope}
    payloads = {}
    for name, model in (("judge.verdict", JudgeVerdict), ("tool.completed", ToolCallRecord)):
        schema = model.model_json_schema(by_alias=True)
        definitions.update(schema.pop("$defs", {}))
        definitions[model.__name__] = schema
        payloads[name] = {"$ref": f"#/$defs/{model.__name__}"}
    for name, fields in {
        "tool.called": {"toolName": "string", "toolCallId": "string", "phase": "string"},
        "path.generated": {"candidateId": "string", "revision": "integer", "status": "string"},
        "path.verified": {"candidateId": "string", "evidenceId": "string", "valid": "boolean"},
        "proposal.received": {
            "proposalId": "string",
            "candidateId": "string",
            "objective": "string",
            "strategySummary": "string",
        },
    }.items():
        payloads[name] = {
            "type": "object",
            "required": sorted(fields),
            "properties": {key: {"type": kind} for key, kind in fields.items()},
        }
    branches = []
    for name in sorted(PLATFORM_EVENT_TYPES | {item.value for item in DebateEventType}):
        properties = {"type": {"const": name}}
        if name in PLATFORM_EVENT_TYPES:
            properties["payload"] = {
                "type": "object",
                "required": ["status", "stateVersion"],
                "properties": {"status": {"type": "string"}, "stateVersion": {"type": "integer"}},
            }
        if name in payloads:
            properties["payload"] = payloads[name]
        branches.append(
            {
                "title": name,
                "allOf": [{"$ref": "#/$defs/DebateEvent"}],
                "properties": properties,
            }
        )
    envelope["required"] = required
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": "RoboDebate SSE event v1",
        "$defs": definitions,
        "oneOf": branches,
    }


def examples():
    created_at = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)
    sid = "sample-debate"
    template = SCENARIOS["warehouse"]
    payload = DebateInput(
        title="Warehouse aisle",
        environment=template.environment,
        agents=build_default_agent_configs(2),
    )
    receipt = RunCreation(session_id=sid, created_at=created_at)
    event = DebateEvent(
        event_id="sample-created",
        session_id=sid,
        attempt=1,
        environment_revision=1,
        timestamp=created_at,
        type="session.created",
        payload={"status": "CREATED", "stateVersion": 1},
    )
    return {
        "createDebate": payload.model_dump(mode="json", by_alias=True, exclude_none=True),
        "createdDebate": receipt.model_dump(mode="json", by_alias=True),
        "startDebate": CommandInput(expected_version=1).model_dump(mode="json", by_alias=True),
        "event": event.model_dump(mode="json", by_alias=True),
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    directory = Path(__file__).resolve().parents[2] / "contracts"
    files = {
        "openapi.json": create_app().openapi(),
        "events.schema.json": event_schema(),
        "examples.json": examples(),
    }
    for name, data in files.items():
        file = directory / name
        content = json.dumps(data, indent=2, ensure_ascii=False, sort_keys=True) + "\n"
        if args.check:
            if not file.is_file() or file.read_text() != content:
                raise SystemExit(f"Out-of-date contract: {file.name}")
        else:
            directory.mkdir(exist_ok=True)
            file.write_text(content)


if __name__ == "__main__":
    main()
