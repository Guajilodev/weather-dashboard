import json
import logging
import time
from dataclasses import dataclass, field
from typing import Any
from zoneinfo import ZoneInfo

import litellm
from django.conf import settings
from django.utils import timezone

from assistant import prompts
from assistant.models import AgentRun, Conversation, Message, ToolCall
from assistant.tools import TOOL_DEFINITIONS, ToolResult, execute_tool
from weather import queries

logger = logging.getLogger("assistant.agent")

MAX_HISTORY_MESSAGES = 20

NOT_CONFIGURED_MESSAGE = (
    "El asistente todavía no está configurado. Falta definir `LLM_MODEL` y "
    "`LLM_API_KEY` en el archivo de entorno del backend."
)

LLM_ERROR_MESSAGE = (
    "No pude consultar al modelo en este momento. Revisa la configuración de "
    "`LLM_MODEL` / `LLM_API_KEY` en el backend e intenta de nuevo."
)

PROVIDER_BUSY_MESSAGE = (
    "El proveedor del modelo está limitando el uso o tardando demasiado. La "
    "configuración es correcta: espera un minuto y vuelve a intentar."
)

_BUSY_EXCEPTIONS = (
    litellm.RateLimitError,
    litellm.ServiceUnavailableError,
    litellm.Timeout,
    litellm.APIConnectionError,
    litellm.InternalServerError,
)

EMPTY_ANSWER_MESSAGE = (
    "No pude armar una respuesta con los datos disponibles. Reformula la pregunta "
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


def _requires_api_key() -> bool:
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


def _with_instruction(
    messages: list[dict[str, Any]], instruction: str | None
) -> list[dict[str, Any]]:
    if not instruction:
        return messages
    system = {
        "role": "system",
        "content": f"{messages[0]['content']}\n\n{instruction}",
    }
    return [system, *messages[1:]]


def _completion(
    messages: list[dict[str, Any]], *, tools: list[dict[str, Any]] | None = None
) -> Any:
    kwargs: dict[str, Any] = {
        "model": settings.LLM_MODEL,
        "messages": messages,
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


def _has_tool_error(results: list[ToolResult]) -> bool:
    return any(
        not result.ok and not result.requires_clarification and result.error != "no_data"
        for result in results
    )


def run_agent(
    conversation: Conversation,
    *,
    selected_cities: list[str] | None = None,
    tz: ZoneInfo | None = None,
) -> AgentOutcome:
    started = time.monotonic()
    model = settings.LLM_MODEL
    user_tz = tz or ZoneInfo("UTC")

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

    system_prompt = prompts.build_system_prompt(
        timezone.now().astimezone(user_tz).date(),
        tz_name=user_tz.key,
        available_cities=queries.available_cities(),
        selected_cities=selected_cities,
    )
    messages: list[dict[str, Any]] = [{"role": "system", "content": system_prompt}]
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

            response = _completion(
                _with_instruction(messages, pending_instruction),
                tools=None if force_text_only else TOOL_DEFINITIONS,
            )
            pending_instruction = None

            message = response.choices[0].message
            tool_calls = list(getattr(message, "tool_calls", None) or [])

            if not tool_calls:
                content = (message.content or "").strip()
                break

            messages.append(_assistant_payload(message, tool_calls))
            round_results: list[ToolResult] = []

            for call in tool_calls:
                arguments = _parse_arguments(call)
                result = execute_tool(call.function.name, arguments, tz=user_tz)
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
            elif any(result.error == "provider_not_configured" for result in round_results):
                status = AgentRun.Status.TOOL_ERROR
                force_text_only = True
            elif _has_tool_error(round_results):
                status = AgentRun.Status.TOOL_ERROR
            elif all(result.count == 0 for result in round_results):
                status = AgentRun.Status.NO_DATA
                pending_instruction = prompts.ABSTENTION_INSTRUCTION
                force_text_only = True
            else:
                status = AgentRun.Status.OK
        else:
            response = _completion(
                _with_instruction(messages, prompts.ITERATION_LIMIT_INSTRUCTION),
                tools=None,
            )
            content = (response.choices[0].message.content or "").strip()
            if status == AgentRun.Status.OK:
                status = AgentRun.Status.ITERATION_LIMIT

    except Exception as exc:
        logger.error(
            "llm call failed model=%s error_type=%s", model, type(exc).__name__
        )
        error = type(exc).__name__
        content = (
            PROVIDER_BUSY_MESSAGE
            if isinstance(exc, _BUSY_EXCEPTIONS)
            else LLM_ERROR_MESSAGE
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


def answer(
    conversation: Conversation,
    *,
    selected_cities: list[str] | None = None,
    tz: ZoneInfo | None = None,
) -> tuple[Message, AgentRun]:
    outcome = run_agent(conversation, selected_cities=selected_cities, tz=tz)

    message = Message.objects.create(
        conversation=conversation,
        role=Message.Role.ASSISTANT,
        content=outcome.content,
    )

    run = AgentRun.objects.create(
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

    conversation.save(update_fields=["updated_at"])

    return message, run
