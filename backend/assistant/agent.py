"""The agent loop: LiteLLM + typed tools + structural abstention.

Why LiteLLM and not a provider SDK: `LLM_MODEL` in the environment is the only
thing that selects a provider. `groq/openai/gpt-oss-120b`, `groq/llama-3.3-70b`,
`openai/gpt-4o-mini`, `ollama/llama3.1` are all the same code path. There is no
import to change and no vendor lock-in, which is exactly what the brief asks for.

Two rules are enforced by the loop, not by the prompt:

1. **Bounded tool use.** At most `LLM_MAX_TOOL_ITERATIONS` rounds. On exhaustion the
   model gets one final text-only turn instead of looping until it burns the budget.
2. **Abstention when the data is empty.** If every tool in a round returned zero
   rows, the model is forced into a text-only turn with an explicit instruction not
   to invent numbers. A prompt can be ignored; a turn with `tools=None` cannot call
   a tool that does not exist and cannot fabricate a result it never received.

Secrets never reach the log: on a provider error only the exception *class name* is
recorded. Provider errors can echo request headers, and those carry the API key.
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from typing import Any

import litellm
from django.conf import settings

from assistant import prompts
from assistant.models import AgentRun, Conversation, Message, ToolCall
from assistant.tools import TOOL_DEFINITIONS, ToolResult, execute_tool

logger = logging.getLogger("assistant.agent")

# How much conversation the model sees. Enough for pronoun resolution, small
# enough that a long session does not silently inflate every request.
MAX_HISTORY_MESSAGES = 20

NOT_CONFIGURED_MESSAGE = (
    "El asistente todavía no está configurado. Falta definir `LLM_MODEL` y "
    "`LLM_API_KEY` en el archivo de entorno del backend."
)

LLM_ERROR_MESSAGE = (
    "No pude consultar al modelo en este momento. Revisá la configuración de "
    "`LLM_MODEL` / `LLM_API_KEY` en el backend e intentá de nuevo."
)

# A rate limit or an overloaded provider is not a misconfiguration, and telling
# someone to "check your API key" when the provider is simply throttling sends
# them to debug the one thing that is correct. The persisted `error` is only ever
# the exception class name, so that is what the message selection uses.
PROVIDER_BUSY_MESSAGE = (
    "El proveedor del modelo está limitando el uso o tardando demasiado. La "
    "configuración es correcta: esperá un minuto y volvé a intentar."
)

_BUSY_EXCEPTIONS = {
    "RateLimitError",
    "ServiceUnavailableError",
    "Timeout",
    "APIConnectionError",
    "InternalServerError",
}

EMPTY_ANSWER_MESSAGE = (
    "No pude armar una respuesta con los datos disponibles. Reformulá la pregunta "
    "indicando la ciudad y el rango de fechas."
)


@dataclass
class ToolCallRecord:
    name: str
    arguments: dict[str, Any]
    result: ToolResult


@dataclass
class AgentOutcome:
    content: str
    status: str
    iterations: int
    latency_ms: int
    model: str
    error: str = ""
    tool_calls: list[ToolCallRecord] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _requires_api_key() -> bool:
    """Ollama runs locally and needs no key; every hosted provider does."""
    return not settings.LLM_MODEL.strip().lower().startswith("ollama/")


def _history(conversation: Conversation) -> list[dict[str, str]]:
    rows = list(
        conversation.messages.order_by("-id").values("role", "content")[
            :MAX_HISTORY_MESSAGES
        ]
    )
    rows.reverse()
    return [{"role": row["role"], "content": row["content"]} for row in rows]


def _parse_arguments(call: Any) -> dict[str, Any]:
    raw = getattr(call.function, "arguments", None)
    if isinstance(raw, dict):
        return raw
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {}
    except (json.JSONDecodeError, TypeError):
        # Malformed arguments are not a crash: the tool reports invalid_arguments
        # and the model gets a chance to correct itself on the next round.
        return {}


def _assistant_payload(message: Any, tool_calls: list[Any]) -> dict[str, Any]:
    return {
        "role": "assistant",
        "content": message.content or "",
        "tool_calls": [
            {
                "id": call.id,
                "type": "function",
                "function": {
                    "name": call.function.name,
                    "arguments": call.function.arguments
                    if isinstance(call.function.arguments, str)
                    else json.dumps(call.function.arguments or {}),
                },
            }
            for call in tool_calls
        ],
    }


def _completion(messages: list[dict[str, Any]], *, tools: list[dict] | None = None) -> Any:
    kwargs: dict[str, Any] = {
        "model": settings.LLM_MODEL,
        "messages": messages,
        # The code states intent; LiteLLM drops what the chosen provider cannot
        # take. Without this, Gemini 3.x rejects the whole call with
        # UnsupportedParamsError because it does not accept `temperature` --
        # and the failure is a 400-shaped exception, not a degraded answer, so
        # the agent would report llm_error for every single question.
        #
        # Deleting `temperature` here would "fix" Gemini and silently lose the
        # setting for OpenAI, Groq, Anthropic and Ollama, which do accept it.
        "drop_params": True,
        "temperature": settings.LLM_TEMPERATURE,
        "max_tokens": settings.LLM_MAX_OUTPUT_TOKENS,
        "timeout": settings.LLM_TIMEOUT_SECONDS,
    }
    if settings.LLM_API_KEY:
        kwargs["api_key"] = settings.LLM_API_KEY
    if tools:
        kwargs["tools"] = tools
        kwargs["tool_choice"] = "auto"
    return litellm.completion(**kwargs)


# ---------------------------------------------------------------------------
# The loop
# ---------------------------------------------------------------------------
def run_agent(conversation: Conversation) -> AgentOutcome:
    """Run the agent for the conversation's latest user message."""
    started = time.monotonic()
    model = settings.LLM_MODEL

    def elapsed() -> int:
        return int((time.monotonic() - started) * 1000)

    if _requires_api_key() and not settings.LLM_API_KEY:
        logger.warning("agent invoked without LLM_API_KEY model=%s", model)
        return AgentOutcome(
            content=NOT_CONFIGURED_MESSAGE,
            status=AgentRun.Status.NOT_CONFIGURED,
            iterations=0,
            latency_ms=elapsed(),
            model=model,
            error="missing_api_key",
        )

    messages: list[dict[str, Any]] = [{"role": "system", "content": prompts.SYSTEM_PROMPT}]
    messages.extend(_history(conversation))

    records: list[ToolCallRecord] = []
    status: str = AgentRun.Status.OK
    error = ""
    content = ""
    iterations = 0
    force_text_only = False
    pending_instruction: str | None = None

    try:
        while iterations < settings.LLM_MAX_TOOL_ITERATIONS:
            iterations += 1

            if pending_instruction:
                messages.append({"role": "system", "content": pending_instruction})
                pending_instruction = None

            response = _completion(
                messages, tools=None if force_text_only else TOOL_DEFINITIONS
            )
            message = response.choices[0].message
            tool_calls = list(getattr(message, "tool_calls", None) or [])

            if not tool_calls:
                content = (message.content or "").strip()
                break

            messages.append(_assistant_payload(message, tool_calls))
            round_results: list[ToolResult] = []

            for call in tool_calls:
                arguments = _parse_arguments(call)
                result = execute_tool(call.function.name, arguments)
                round_results.append(result)
                records.append(
                    ToolCallRecord(
                        name=call.function.name, arguments=arguments, result=result
                    )
                )
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call.id,
                        "name": call.function.name,
                        "content": result.to_model_payload(),
                    }
                )

            if any(result.requires_clarification for result in round_results):
                status = AgentRun.Status.CLARIFICATION
                pending_instruction = prompts.CLARIFICATION_INSTRUCTION
                force_text_only = True
            elif all(result.count == 0 for result in round_results):
                status = AgentRun.Status.NO_DATA
                pending_instruction = prompts.ABSTENTION_INSTRUCTION
                force_text_only = True
            else:
                pending_instruction = None
        else:
            # Loop exhausted: one last text-only turn with whatever was confirmed.
            messages.append(
                {"role": "system", "content": prompts.ITERATION_LIMIT_INSTRUCTION}
            )
            response = _completion(messages, tools=None)
            content = (response.choices[0].message.content or "").strip()
            if status == AgentRun.Status.OK:
                status = AgentRun.Status.ITERATION_LIMIT

    except Exception as exc:
        # Class name only. Provider exceptions can embed request headers, and the
        # request headers contain the API key.
        logger.error(
            "llm call failed model=%s error_type=%s", model, type(exc).__name__
        )
        error = type(exc).__name__
        content = (
            PROVIDER_BUSY_MESSAGE if error in _BUSY_EXCEPTIONS else LLM_ERROR_MESSAGE
        )
        status = AgentRun.Status.LLM_ERROR

    if not content and status not in {AgentRun.Status.LLM_ERROR, AgentRun.Status.NOT_CONFIGURED}:
        content = EMPTY_ANSWER_MESSAGE
        status = AgentRun.Status.LLM_ERROR
        error = error or "empty_completion"

    logger.info(
        "agent run done model=%s status=%s iterations=%s tool_calls=%s latency_ms=%s",
        model,
        status,
        iterations,
        len(records),
        elapsed(),
    )

    return AgentOutcome(
        content=content,
        status=status,
        iterations=iterations,
        latency_ms=elapsed(),
        model=model,
        error=error,
        tool_calls=records,
    )


# ---------------------------------------------------------------------------
# Persistence
# ---------------------------------------------------------------------------
def answer(conversation: Conversation) -> tuple[Message, AgentRun]:
    """Run the agent for the conversation and persist message, run and tool calls."""
    outcome = run_agent(conversation)

    message = Message.objects.create(
        conversation=conversation,
        role=Message.Role.ASSISTANT,
        content=outcome.content,
    )

    run = AgentRun.objects.create(
        conversation=conversation,
        message=message,
        model=outcome.model,
        status=outcome.status,
        iterations=outcome.iterations,
        latency_ms=outcome.latency_ms,
        error=outcome.error[:300],
    )

    if outcome.tool_calls:
        ToolCall.objects.bulk_create(
            [
                ToolCall(
                    run=run,
                    name=record.name[:64],
                    arguments=record.arguments,
                    result_summary=record.result.to_summary(),
                    result_count=record.result.count,
                    error=(record.result.error or "")[:300],
                    latency_ms=record.result.latency_ms,
                )
                for record in outcome.tool_calls
            ]
        )

    # Touch the conversation so the sidebar orders by activity.
    conversation.save(update_fields=["updated_at"])

    return message, run
