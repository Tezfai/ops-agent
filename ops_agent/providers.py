"""Product inference. Keep benchmark prompts, process environment and case text out of this path."""
import asyncio
import hashlib
import json
import re
import uuid
from dataclasses import dataclass
from typing import Literal, get_args

import httpx
from pydantic import AwareDatetime, BaseModel, Field, StrictBool, StrictInt, ValidationError

from ops_agent.agent import ModelTurn, OpenAIModel, ToolCall
from ops_agent.demo import DEMO_CUSTOMER_ID, LOCAL_DEMO_WORKSPACE
from ops_agent.errors import PolicyRefusal
from ops_agent.gateway import MAX_PAYMENTS, Clarification, parse_model_json
from ops_agent.local_model import LocalChatModel
from ops_agent.models import SCRIPTED_MODEL_ID, Run, ToolEvent
from ops_agent.settings import Settings, valid_identifier

Provider = Literal["mock", "local", "openai"]
PROMPT_VERSION = "investigation-v2"
INSTRUCTIONS = (
    "Investigate synthetic duplicate charges. Call list_payments once with {} before deciding. "
    "Use only the complete returned evidence. A candidate must be the later of exactly two captured "
    "payments on the same invoice with matching amount, currency, invoice total and method_group. "
    "Never propose for an already refunded payment. For one clear candidate call propose_refund "
    "once with its payment_id. The backend owns eligibility. You cannot approve or execute refunds. "
    "Otherwise return just JSON with decision and reason. For no_refund use null reason. "
    "For clarify choose one reason from: " + ", ".join(get_args(Clarification)) + ". "
    "Never mix text with tools or supply private reasoning."
)
DECISION_FORMAT = {
    "type": "json_schema", "name": "investigation_decision", "strict": True,
    "schema": {
        "type": "object", "additionalProperties": False, "required": ["decision", "reason"],
        "properties": {
            "decision": {"type": "string", "enum": ["no_refund", "clarify"]},
            "reason": {"type": ["string", "null"], "enum": [*get_args(Clarification), None]},
        },
    },
}


@dataclass(frozen=True)
class Target:
    provider: str
    model: str
    revision: str | None
    prompt: str
    seconds: int


def matches(run: Run, target: Target) -> bool:
    return (run.provider, run.requested_model, run.requested_revision, run.prompt_version) == (
        target.provider, target.model, target.revision, target.prompt)


def resolve(settings: Settings, provider: str, workspace: str, customer_id: uuid.UUID) -> Target:
    """Only the server's selected external provider and the built-in mock are eligible."""
    if provider == "mock":
        return Target(provider, SCRIPTED_MODEL_ID, None, "investigation-v1", 180)
    if provider not in ("local", "openai") or settings.model_provider != provider:
        raise PolicyRefusal(422, "provider_disabled", "This provider is disabled. Check MODEL_PROVIDER.")
    status = settings.provider_status(provider)
    if not status.available:
        raise PolicyRefusal(503, "provider_unavailable", status.reason)
    if provider == "local":
        return Target(provider, settings.small_model, settings.small_model_revision,
                      PROMPT_VERSION, settings.local_run_seconds)
    if workspace != LOCAL_DEMO_WORKSPACE or customer_id != DEMO_CUSTOMER_ID:
        raise PolicyRefusal(403, "synthetic_only", "Hosted investigations require the seeded synthetic account.")
    return Target(provider, settings.openai_model, None, PROMPT_VERSION, settings.hosted_run_seconds)


class ProviderFailure(Exception):
    """Only application-defined reason codes may cross the inference boundary."""


class PaymentFact(BaseModel):
    # Explicit outbound projection. Never serialize the whole snapshot, case or user.
    id: uuid.UUID
    invoice_id: uuid.UUID
    status: Literal["captured", "failed"]
    captured_at: AwareDatetime
    amount_cents: StrictInt
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    refunded: StrictBool
    method_group: StrictInt
    invoice_amount_cents: StrictInt
    invoice_currency: str = Field(pattern=r"^[A-Z]{3}$")


def conversation(previous: ToolEvent | None) -> list[dict]:
    history = [{"role": "user", "content": "Check the synthetic account for duplicate charges."}]
    if previous is None:
        return history
    rows = previous.evidence
    if (previous.tool != "list_payments" or previous.outcome != "ok"
            or not isinstance(rows, list) or len(rows) > MAX_PAYMENTS):
        raise ProviderFailure("incomplete_evidence")
    try:
        payments = [PaymentFact.model_validate(row).model_dump(mode="json") for row in rows]
    except ValidationError:
        raise ProviderFailure("incomplete_evidence") from None
    history.extend([
        {"type": "function_call", "call_id": previous.call_id, "name": "list_payments", "arguments": "{}"},
        {"type": "function_call_output", "call_id": previous.call_id,
         "output": json.dumps({"complete": True, "payments": payments}, separators=(",", ":"))},
    ])
    return history


def _tool(identifier, name, arguments) -> ToolCall:
    if (not isinstance(identifier, str) or not re.fullmatch(r"[\w.-]{1,80}", identifier, re.ASCII)
            or not isinstance(name, str) or not isinstance(arguments, str)):
        raise ProviderFailure("malformed_response")
    # Preserve repeated-call detection without storing or forwarding arbitrary IDs.
    safe_id = "call_" + hashlib.sha256(identifier.encode()).hexdigest()[:32]
    return ToolCall(safe_id, name, arguments)


def _usage(usage: dict, key: str) -> int | None:
    count = usage.get(key)
    return count if type(count) is int and 0 <= count < 2**31 else None


def decode(provider: str, data: dict) -> ModelTurn:
    """Normalize one completed envelope. No provider text is a trusted outcome."""
    if not isinstance(data, dict) or data.get("error"):
        raise ProviderFailure("provider_failure")
    usage = data.get("usage")
    if not isinstance(usage, dict):
        usage = {}
    reported = data.get("model")
    calls, content = [], ""
    if provider == "local":
        choices = data["choices"]
        if not isinstance(choices, list) or len(choices) != 1:
            raise ProviderFailure("malformed_response")
        choice = choices[0]
        finish = choice["finish_reason"]
        if finish not in ("stop", "tool_calls"):
            raise ProviderFailure("provider_truncated" if finish == "length" else "provider_incomplete")
        message = choice["message"]
        if message.get("refusal") or message.get("role") != "assistant":
            raise ProviderFailure("provider_refused")
        content = message.get("content")
        content = "" if content is None else content
        tools = message.get("tool_calls")
        if tools is not None:
            if not isinstance(tools, list):
                raise ProviderFailure("malformed_response")
            for call in tools:
                if call["type"] != "function":
                    raise ProviderFailure("malformed_response")
                fn = call["function"]
                calls.append(_tool(call["id"], fn["name"], fn["arguments"]))
        if finish == "tool_calls" and not calls:
            raise ProviderFailure("malformed_response")
        inputs, outputs = "prompt_tokens", "completion_tokens"
    else:
        finish = data["status"]
        if finish != "completed":
            truncated = (data.get("incomplete_details") or {}).get("reason") == "max_output_tokens"
            raise ProviderFailure("provider_truncated" if truncated else "provider_incomplete")
        items = [item for item in data["output"] if item["type"] != "reasoning"]
        if len(items) != 1 or items[0].get("status", "completed") != "completed":
            raise ProviderFailure("malformed_response")
        item = items[0]
        if item["type"] == "function_call":
            calls.append(_tool(item["call_id"], item["name"], item["arguments"]))
        elif item["type"] == "message" and item.get("role") == "assistant" and len(item["content"]) == 1:
            part = item["content"][0]
            if part["type"] != "output_text":
                raise ProviderFailure("provider_refused")
            content = part["text"]
        else:
            raise ProviderFailure("malformed_response")
        inputs, outputs = "input_tokens", "output_tokens"
    if not isinstance(content, str) or len(calls) > 1 or bool(calls) == bool(content):
        raise ProviderFailure("malformed_response")
    return ModelTurn(calls, content, _usage(usage, inputs), _usage(usage, outputs),
                     reported if valid_identifier(reported) else None, finish)


async def _request(target: Target, history: list[dict], settings: Settings, transport) -> ModelTurn:
    headers = {"Accept-Encoding": "identity"}
    if target.provider == "local":
        url = settings.small_model_base_url.rstrip("/") + "/chat/completions"
        body = LocalChatModel.request_body(target.model, history, INSTRUCTIONS, settings.small_model_max_tokens)
    elif target.provider == "openai":
        url = "https://api.openai.com/v1/responses"
        headers["Authorization"] = "Bearer " + settings.openai_api_key.reveal()
        body = OpenAIModel.request_body(target.model, history, INSTRUCTIONS, DECISION_FORMAT)
    else:
        raise ProviderFailure("provider_disabled")
    # Use a single HTTP request with no SDK environment overrides, retries or redirects.
    async with httpx.AsyncClient(trust_env=False, follow_redirects=False, timeout=None, transport=transport) as client:
        async with client.stream("POST", url, headers=headers, json=body) as response:
            if not response.is_success:
                raise ProviderFailure("provider_failure")
            if response.headers.get("content-encoding", "identity").lower() != "identity":
                raise ProviderFailure("malformed_response")
            raw = bytearray()
            async for chunk in response.aiter_bytes():
                if len(raw) + len(chunk) > 131072:
                    raise ProviderFailure("provider_response_too_large")
                raw.extend(chunk)
    return decode(target.provider, parse_model_json(raw))


def invoke(target: Target, history: list[dict], settings: Settings, timeout: float, transport=None) -> ModelTurn:
    if target.provider != settings.model_provider or not settings.provider_status(target.provider).available:
        raise ProviderFailure("provider_disabled")
    if settings.app_env == "test" and not isinstance(transport, httpx.MockTransport):
        raise ProviderFailure("provider_disabled")
    try:
        return asyncio.run(asyncio.wait_for(_request(target, history, settings, transport), timeout))
    except (asyncio.TimeoutError, httpx.TimeoutException):
        raise ProviderFailure("provider_timeout") from None
    except httpx.HTTPError:
        raise ProviderFailure("provider_failure") from None
    except (KeyError, IndexError, ValueError, TypeError, AttributeError, RecursionError):
        raise ProviderFailure("malformed_response") from None
