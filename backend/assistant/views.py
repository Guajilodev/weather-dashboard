import json
import logging
import re
from typing import Any

from asgiref.sync import sync_to_async
from django.db.models import Count, QuerySet
from django.http import StreamingHttpResponse
from rest_framework.exceptions import NotFound
from rest_framework.request import Request
from rest_framework.response import Response

from assistant.agent import _persist_outcome, answer, iter_agent_steps, iter_answer_chunks
from assistant.models import Conversation, Message
from assistant.serializers import (
    ChatMessageInputSerializer,
    ConversationSerializer,
    MessageSerializer,
)
from config.api import CsrfProtectedAPIView

logger = logging.getLogger("assistant.api")

TITLE_MAX_CHARS = 60
MAX_CONVERSATIONS_LIST = 50
_WHITESPACE = re.compile(r"\s+")


def _derive_title(content: str) -> str:
    return _WHITESPACE.sub(" ", content).strip()[:TITLE_MAX_CHARS].strip()


def _session_key(request: Request) -> str:
    if not request.session.session_key:
        request.session.create()
    return request.session.session_key or ""


def _with_message_count() -> QuerySet[Conversation]:
    return Conversation.objects.annotate(message_count=Count("messages"))


def _get_conversation(
    pk: int, *, session_key: str, with_message_count: bool = True
) -> Conversation:
    queryset = _with_message_count() if with_message_count else Conversation.objects.all()
    conversation = queryset.filter(pk=pk, session_key=session_key).first()
    if conversation is None:
        raise NotFound(f"No existe la conversación {pk}.")
    return conversation


class ConversationListView(CsrfProtectedAPIView):
    def get(self, request: Request) -> Response:
        key = _session_key(request)
        conversations = (
            _with_message_count()
            .filter(session_key=key)
            .order_by("-updated_at", "-id")[:MAX_CONVERSATIONS_LIST]
        )
        return Response({"results": ConversationSerializer(conversations, many=True).data})

    def post(self, request: Request) -> Response:
        conversation = Conversation.objects.create(session_key=_session_key(request))
        conversation.message_count = 0
        logger.info("conversation created id=%s", conversation.pk)
        return Response(ConversationSerializer(conversation).data, status=201)


class ConversationDetailView(CsrfProtectedAPIView):
    def get(self, request: Request, pk: int) -> Response:
        conversation = _get_conversation(pk, session_key=_session_key(request))
        messages = (
            conversation.messages.select_related("run")
            .prefetch_related("run__tool_calls")
            .order_by("id")
        )
        return Response(
            {
                "conversation": ConversationSerializer(conversation).data,
                "messages": MessageSerializer(messages, many=True).data,
            }
        )

    def delete(self, request: Request, pk: int) -> Response:
        conversation = _get_conversation(
            pk, session_key=_session_key(request), with_message_count=False
        )
        conversation.delete()
        logger.info("conversation deleted id=%s", pk)
        return Response(status=204)


def _prepare_chat_turn(request: Request) -> tuple[Conversation, Message, list[str], Any, str]:
    serializer = ChatMessageInputSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)

    content: str = serializer.validated_data["content"]
    conversation_id: int | None = serializer.validated_data["conversation_id"]
    selected_cities: list[str] = serializer.validated_data["selected_cities"]
    tz = serializer.validated_data["timezone"]
    key = _session_key(request)

    if conversation_id is None:
        conversation = Conversation.objects.create(session_key=key)
    else:
        conversation = _get_conversation(
            conversation_id, session_key=key, with_message_count=False
        )

    needs_title = not conversation.title and not conversation.messages.exists()
    user_message = Message.objects.create(
        conversation=conversation,
        role=Message.Role.USER,
        content=content,
    )
    if needs_title:
        conversation.title = _derive_title(content)
        conversation.save(update_fields=["title", "updated_at"])

    return conversation, user_message, selected_cities, tz, key


def _serialize_turn_payload(
    conversation: Conversation,
    user_message: Message,
    assistant_message: Message,
    session_key: str,
) -> dict[str, Any]:
    turn_messages = list(
        conversation.messages.filter(pk__in=(user_message.pk, assistant_message.pk))
        .select_related("run")
        .prefetch_related("run__tool_calls")
        .order_by("id")
    )
    messages_data = MessageSerializer(turn_messages, many=True).data
    hydrated = _get_conversation(conversation.pk, session_key=session_key)
    return {
        "conversation": ConversationSerializer(hydrated).data,
        "messages": messages_data,
        "run": messages_data[1]["run"],
    }


class ChatMessageView(CsrfProtectedAPIView):
    throttle_scope = "chat"

    def post(self, request: Request) -> Response:
        conversation, user_message, selected_cities, tz, key = _prepare_chat_turn(request)
        assistant_message, run = answer(
            conversation, selected_cities=selected_cities, tz=tz
        )
        payload = _serialize_turn_payload(conversation, user_message, assistant_message, key)

        logger.info(
            "chat turn conversation=%s run=%s status=%s iters=%s tools=%s ms=%s",
            conversation.pk,
            run.pk,
            run.status,
            run.iterations,
            len(payload["messages"][1]["run"]["tool_calls"]),
            run.latency_ms,
        )
        return Response(payload, status=201)


def _sse_frame(event: str, payload: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


class ChatMessageStreamView(CsrfProtectedAPIView):
    throttle_scope = "chat"

    def post(self, request: Request) -> StreamingHttpResponse:
        conversation, user_message, selected_cities, tz, key = _prepare_chat_turn(request)

        async def events():
            iterator = iter_agent_steps(
                conversation, selected_cities=selected_cities, tz=tz
            )
            sentinel = object()
            next_step = sync_to_async(next, thread_sensitive=True)
            outcome = None

            try:
                while True:
                    step = await next_step(iterator, sentinel)
                    if step is sentinel:
                        break
                    kind, data = step
                    if kind == "status":
                        yield _sse_frame("status", data)
                    elif kind == "outcome":
                        outcome = data
            except Exception:
                logger.exception("chat stream failed conversation=%s", conversation.pk)
                yield _sse_frame(
                    "error", {"detail": "No se pudo procesar la consulta en este momento."}
                )
                return

            if outcome is None:
                yield _sse_frame(
                    "error", {"detail": "No se pudo procesar la consulta en este momento."}
                )
                return

            assistant_message, run = await sync_to_async(
                _persist_outcome, thread_sensitive=True
            )(conversation, outcome)

            for chunk in iter_answer_chunks(outcome.content):
                yield _sse_frame("delta", {"delta": chunk})

            payload = await sync_to_async(_serialize_turn_payload, thread_sensitive=True)(
                conversation, user_message, assistant_message, key
            )
            logger.info(
                "chat stream conversation=%s run=%s status=%s iters=%s tools=%s ms=%s",
                conversation.pk,
                run.pk,
                run.status,
                run.iterations,
                len(payload["messages"][1]["run"]["tool_calls"]),
                run.latency_ms,
            )
            yield _sse_frame("done", payload)

        response = StreamingHttpResponse(
            events(), content_type="text/event-stream; charset=utf-8"
        )
        response["Cache-Control"] = "no-store"
        response["X-Accel-Buffering"] = "no"
        return response
