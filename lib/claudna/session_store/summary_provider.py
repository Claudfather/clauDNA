"""One-shot Codex summary protocol. There is deliberately no live transport."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Callable, Mapping

from . import schema
from .project import CODEX_UNSENT


class RequestNotSent(Exception):
    """The responder failed before dispatch. Never use for an uncertain send."""


class SummarizerError(RuntimeError):
    """The model call failed or returned something that isn't a valid summary."""

    def __init__(self, message: str, *, retryable: bool):
        super().__init__(message)
        self.retryable = retryable


def _strict_schema(node: dict) -> dict:
    """Make optional fields required but nullable for strict Structured Outputs."""
    if node.get("type") == "array":
        return {**node, "items": _strict_schema(node["items"])}
    if node.get("type") != "object":
        return dict(node)
    properties = {}
    for key, child in node["properties"].items():
        field = _strict_schema(child)
        if key not in node["required"]:
            field["type"] = [field["type"], "null"]
        properties[key] = field
    return {**node, "properties": properties, "required": list(properties)}


def _omit_nulls(value):
    """Wire validation already rejected nulls outside optional fields."""
    if isinstance(value, dict):
        return {k: _omit_nulls(v) for k, v in value.items() if v is not None}
    if isinstance(value, list):
        return [_omit_nulls(v) for v in value]
    return value


@dataclass(frozen=True)
class CodexRunner:
    """Offline protocol for a scripted responder, independent of the source host.

    No credentials, client, settings, endpoint or tool dispatcher. A live transport
    would need to enforce deadline, single request and approved spend *before*
    sending. Token counts alone do not establish price or account entitlement.
    """

    model: str
    respond: Callable[[dict], dict]
    max_output_tokens: int = 4096

    def __post_init__(self):
        if not self.model.strip() or type(self.max_output_tokens) is not int or not 1 <= self.max_output_tokens <= 4096:
            raise ValueError("explicit model and bounded output required")

    def __call__(self, system_prompt: str, dialogue: str, output_schema: dict, model: str,
                 env: Mapping[str, str]) -> tuple[dict, None]:
        wire_schema = _strict_schema(output_schema)
        request = {
            "model": self.model, "instructions": system_prompt, "input": dialogue,
            "tools": [], "tool_choice": "none", "parallel_tool_calls": False,
            "store": False, "stream": False, "max_output_tokens": self.max_output_tokens,
            "text": {"format": {"type": "json_schema", "name": "segment_summary",
                                "strict": True, "schema": wire_schema}},
        }
        try:
            reply = self.respond(request)
        except RequestNotSent:
            raise SummarizerError(CODEX_UNSENT, retryable=True) from None
        except TimeoutError:
            raise SummarizerError("summary timeout", retryable=False) from None
        except Exception:
            # Responder errors may contain transcript or account data.
            raise SummarizerError("summary transport failure", retryable=False) from None
        try:
            if (reply["status"] != "completed" or reply.get("error") is not None
                    or reply["model"] != self.model or not isinstance(reply["output"], list)):
                raise ValueError
            # No continuation on a refusal, tool call or mixed message/tool reply.
            message, = reply["output"]
            if (message["type"] != "message" or message["role"] != "assistant"
                    or message["status"] != "completed"):
                raise ValueError
            part, = message["content"]
            if part["type"] != "output_text" or not isinstance(part["text"], str):
                raise ValueError
            usage = reply["usage"]
            counts = [usage[k] for k in ("input_tokens", "output_tokens", "total_tokens")]
            if (any(type(n) is not int or n <= 0 for n in counts)
                    or counts[0] + counts[1] != counts[2] or counts[1] > self.max_output_tokens):
                raise ValueError
            output = json.loads(part["text"])
            if schema.validate(output, wire_schema):
                raise ValueError
            return _omit_nulls(output), None
        except (AttributeError, KeyError, TypeError, ValueError, RecursionError):
            raise SummarizerError("invalid or incomplete summary response", retryable=False) from None
