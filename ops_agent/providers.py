"""Product inference. Keep benchmark prompts, process environment and case text out of this path."""
import asyncio
import hashlib
import json
import re
import uuid
from dataclasses import dataclass, replace
from typing import Literal, get_args

import httpx
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StrictBool, StrictInt, ValidationError

from ops_agent.agent import TOOLS, ModelTurn, ToolCall
from ops_agent.demo import DEMO_CUSTOMER_ID, LOCAL_DEMO_WORKSPACE
from ops_agent.errors import PolicyRefusal
from ops_agent.gateway import MAX_PAYMENTS, Clarification, parse_model_json
from ops_agent.local_model import LocalChatModel
from ops_agent.models import SCRIPTED_MODEL_ID, Run, ToolEvent
from ops_agent.settings import Settings, valid_identifier

Provider = Literal["mock", "local", "openai"]
PROMPT_VERSION = "investigation-v3"
# Includes hidden reasoning tokens on models that use them.
MAX_HOSTED_TOKENS = 1500
# Each turn allows exactly one kind of answer. Offering tools beside an answer
# format let a model return a decision and a contradicting tool call together.
LIST_INSTRUCTIONS = (
    "Investigate synthetic duplicate charges. Call list_payments once with {} to read the payment evidence. "
    "Do not answer before reading it. You cannot approve or execute refunds."
)
INSTRUCTIONS = (
    "Investigate synthetic duplicate charges. Decide only from the complete payment evidence. Payments are grouped "
    "by the invoice they paid, oldest first. Invoices with the most captured payments come first. "
    "The same amount on different invoices is never a duplicate. Ignore failed payments.\n"
    "First fill checks with one entry for every invoice whose captured_count is 2 or more, wherever it appears in "
    "the list. Skip every other invoice. "
    "Compare each captured payment with its own invoice and with the other captured payments on that invoice. "
    "Set outcome to the first line that is true:\n"
    "- currency_mismatch: a captured payment has a different currency from the invoice.\n"
    "- amount_mismatch: a captured payment has a different amount_cents from the invoice.\n"
    "- multiple_captures: there are three or more captured payments.\n"
    "- capture_order_unknown: capture_times is identical. Different times always have a known order.\n"
    "- settled: any_refunded is true, or same_method_group is false. This invoice needs nothing more.\n"
    "- duplicate: none of the above. The later captured payment is the duplicate.\n"
    "Then list in duplicate_payments the later payment of every invoice whose outcome is duplicate. "
    "Leave out settled invoices.\n"
    "Finally choose the decision for the account, using the first line that is true:\n"
    "- The evidence contains no payments at all: clarify with missing_evidence.\n"
    "- A check has a mismatch, multiple_captures or capture_order_unknown outcome: clarify with that outcome as "
    "the reason.\n"
    "- duplicate_payments has two or more entries: clarify with multiple_candidates.\n"
    "- duplicate_payments has exactly one entry: propose_refund with that payment.\n"
    "- duplicate_payments is empty: no_refund.\n"
    "Set payment only for propose_refund and reason only for clarify, otherwise null. "
    "The backend owns eligibility. You cannot approve or execute refunds."
)
# A small reasoning model spent its whole budget on the checklist and on which fields to leave null.
# Give it shorter rules and one field to fill in.
LOCAL_INSTRUCTIONS = (
    "Find duplicate charges in synthetic payment data. Think briefly, decide once and stop. Payments are grouped by "
    "invoice. Ignore failed payments and every invoice with captured_count below 2.\n"
    "For each remaining invoice use the first rule that fits:\n"
    "1. A captured payment currency differs from the invoice currency: currency_mismatch.\n"
    "2. A captured payment amount_cents differs from the invoice amount_cents: amount_mismatch.\n"
    "3. captured_count is 3 or more: multiple_captures.\n"
    "4. Both captured_at values are equal: capture_order_unknown.\n"
    "5. Either payment is refunded, or method_group differs: ignore this invoice.\n"
    "6. Otherwise the later payment is a duplicate.\n"
    "Then give the first answer that fits:\n"
    "- The invoices list is []: missing_evidence.\n"
    "- Any invoice matched rule 1, 2, 3 or 4: the name in that rule.\n"
    "- Two or more duplicates: multiple_candidates.\n"
    "- One duplicate: its payment name, such as P7.\n"
    "- Every invoice was ignored: no_refund.\n"
    'Reply with JSON only, for example {"answer":"no_refund"}.'
)
_CHECK = {
    "invoice": {"type": "string"},
    "captured_payments": {"type": "array", "items": {"type": "string"}},
    "currency_matches": {"type": "boolean"},
    "amount_matches": {"type": "boolean"},
    "capture_times": {"type": "string", "enum": ["different", "identical"]},
    "same_method_group": {"type": "boolean"},
    "any_refunded": {"type": "boolean"},
    "outcome": {"type": "string", "enum": ["currency_mismatch", "amount_mismatch", "multiple_captures",
                                           "capture_order_unknown", "settled", "duplicate"]},
}
# The factual checks come first so the decision follows from them. They are discarded after decoding.
ACTION_FORMAT = {
    "type": "json_schema", "name": "investigation_action", "strict": True,
    "schema": {
        "type": "object", "additionalProperties": False,
        "required": ["checks", "duplicate_payments", "decision", "payment", "reason"],
        "properties": {
            "checks": {"type": "array", "items": {"type": "object", "additionalProperties": False,
                                                  "required": list(_CHECK), "properties": _CHECK}},
            "duplicate_payments": {"type": "array", "items": {"type": "string"}},
            "decision": {"type": "string", "enum": ["propose_refund", "no_refund", "clarify"]},
            "payment": {"type": ["string", "null"]},
            "reason": {"type": ["string", "null"], "enum": [*get_args(Clarification), None]},
        },
    },
}


class Action(BaseModel):
    """The second turn's untrusted answer. A proposal still passes through the gateway and policy."""
    model_config = ConfigDict(extra="forbid")
    checks: list[dict] = Field(default_factory=list)
    duplicate_payments: list[str] = Field(default_factory=list)
    decision: Literal["propose_refund", "no_refund", "clarify"]
    payment: str | None = None
    reason: Clarification | None = None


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
    # Group by invoice and use short references, so no database ID leaves the server
    # and a model never has to copy one. The most captured invoices come first.
    invoices: dict[str, dict] = {}
    for reference, payment in zip(references(rows), payments, strict=True):
        invoice = invoices.setdefault(payment["invoice_id"], {
            "invoice": f"I{len(invoices) + 1}", "amount_cents": payment["invoice_amount_cents"],
            "currency": payment["invoice_currency"], "captured_count": 0, "payments": []})
        invoice["captured_count"] += payment["status"] == "captured"
        invoice["payments"].append({"payment": reference, **{key: payment[key] for key in (
            "status", "captured_at", "amount_cents", "currency", "refunded", "method_group")}})
    ordered = sorted(invoices.values(), key=lambda invoice: -invoice["captured_count"])
    history.extend([
        {"type": "function_call", "call_id": previous.call_id, "name": "list_payments", "arguments": "{}"},
        {"type": "function_call_output", "call_id": previous.call_id,
         "output": json.dumps({"complete": True, "invoices": ordered}, separators=(",", ":"))},
    ])
    return history


def references(rows: list[dict]) -> dict[str, str]:
    """Map the short names a model sees to payment IDs from the saved evidence."""
    return {f"P{number}": row["id"] for number, row in enumerate(rows, 1)}


def interpret(turn: ModelTurn, known: dict[str, str]) -> ModelTurn:
    """Turn a structured answer into the gateway's existing proposal call or decision."""
    if turn.calls:
        return turn
    try:
        answer = parse_model_json(turn.text)
        if set(answer) == {"answer"}:
            # The compact local form names a payment, no_refund or a clarification reason.
            value = answer["answer"]
            if value == "no_refund":
                answer = {"decision": value}
            elif isinstance(value, str) and value in known:
                answer = {"decision": "propose_refund", "payment": value}
            else:
                answer = {"decision": "clarify", "reason": value}
        action = Action.model_validate(answer, strict=True)
    except ValueError:
        raise ProviderFailure("malformed_response") from None
    if ((action.payment is not None) != (action.decision == "propose_refund")
            or (action.reason is not None) != (action.decision == "clarify")):
        raise ProviderFailure("malformed_response")
    if action.decision == "propose_refund":
        if action.payment not in known:
            raise ProviderFailure("malformed_response")
        call = ToolCall("structured-action", "propose_refund", json.dumps({"payment_id": known[action.payment]}))
        return replace(turn, calls=[call], text="")
    return replace(turn, text=json.dumps({"decision": action.decision, "reason": action.reason}))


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


def request_body(target: Target, history: list[dict], settings: Settings) -> dict:
    """First turn: only list_payments. Second turn: only a structured answer."""
    deciding = len(history) > 1
    instructions = INSTRUCTIONS if deciding else LIST_INSTRUCTIONS
    if target.provider == "openai":
        body = dict(model=target.model, instructions=instructions, input=history, max_output_tokens=MAX_HOSTED_TOKENS,
                    store=False)
        if deciding:
            return {**body, "text": {"format": ACTION_FORMAT}}
        return {**body, "tools": TOOLS[:1], "tool_choice": "required", "parallel_tool_calls": False}
    body = LocalChatModel.request_body(target.model, history, LOCAL_INSTRUCTIONS if deciding else instructions,
                                       settings.small_model_max_tokens)
    if deciding:
        del body["tools"], body["tool_choice"]
        listed = [payment["payment"] for invoice in json.loads(history[-1]["output"])["invoices"]
                  for payment in invoice["payments"]]
        body["response_format"] = {"type": "json_schema", "json_schema": {
            "name": ACTION_FORMAT["name"], "strict": True, "schema": {
                "type": "object", "additionalProperties": False, "required": ["answer"], "properties": {
                    "answer": {"type": "string", "enum": ["no_refund", *get_args(Clarification), *listed]}}}}}
    else:
        body["tools"] = body["tools"][:1]
    return body


async def _request(target: Target, history: list[dict], settings: Settings, transport) -> ModelTurn:
    headers = {"Accept-Encoding": "identity"}
    if target.provider == "local":
        url = settings.small_model_base_url.rstrip("/") + "/chat/completions"
    elif target.provider == "openai":
        url = "https://api.openai.com/v1/responses"
        headers["Authorization"] = "Bearer " + settings.openai_api_key.reveal()
    else:
        raise ProviderFailure("provider_disabled")
    body = request_body(target, history, settings)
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


def invoke(target: Target, history: list[dict], settings: Settings, timeout: float, transport=None,
           known: dict[str, str] | None = None) -> ModelTurn:
    if target.provider != settings.model_provider or not settings.provider_status(target.provider).available:
        raise ProviderFailure("provider_disabled")
    if settings.app_env == "test" and not isinstance(transport, httpx.MockTransport):
        raise ProviderFailure("provider_disabled")
    try:
        turn = asyncio.run(asyncio.wait_for(_request(target, history, settings, transport), timeout))
        return turn if known is None else interpret(turn, known)
    except (asyncio.TimeoutError, httpx.TimeoutException):
        raise ProviderFailure("provider_timeout") from None
    except httpx.HTTPError:
        raise ProviderFailure("provider_failure") from None
    except (KeyError, IndexError, ValueError, TypeError, AttributeError, RecursionError):
        raise ProviderFailure("malformed_response") from None
