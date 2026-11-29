from __future__ import annotations

import logging
import re
from typing import Any

from django.db.models import Count, QuerySet
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.request import Request
from rest_framework.response import Response
from config.api import CsrfProtectedAPIView

from assistant.agent import answer
from assistant.models import Conversation, Message
from assistant.serializers import (
    AgentRunSerializer,
    ConversationSerializer,
    MessageSerializer,
)

logger = logging.getLogger("assistant.api")

# The brief's cap for one chat message, enforced on the stripped text so padding
# cannot smuggle a longer message through.
MAX_MESSAGE_CHARS = 2000
# A title is the truncated opening line, not a summarised one: an extra LLM call
# per message to name a conversation is not worth it.
TITLE_MAX_CHARS = 60

_WHITESPACE = re.compile(r"\s+")


# ---------------------------------------------------------------------------
# Input rules
# ---------------------------------------------------------------------------
def _clean_content(raw: Any) -> str:
    if not isinstance(raw, str):
        raise ValidationError({"content": ["El mensaje debe ser texto."]})

    content = raw.strip()
    if not content:
        raise ValidationError({"content": ["El mensaje no puede estar vacío."]})
    if len(content) > MAX_MESSAGE_CHARS:
        raise ValidationError(
            {
                "content": [
                    f"El mensaje no puede superar {MAX_MESSAGE_CHARS} caracteres."
                ]
            }
        )
    return content


def _clean_conversation_id(body: dict[str, Any]) -> int | None:
    if "conversation_id" not in body or body["conversation_id"] is None:
        return None

    raw = body["conversation_id"]
    # bool is an int subclass: True must not silently become conversation #1.
    if isinstance(raw, bool) or not isinstance(raw, int) or raw <= 0:
        raise ValidationError(
            {"conversation_id": ["Debe ser un entero positivo o null."]}
        )
    return raw


def _derive_title(content: str) -> str:
    return _WHITESPACE.sub(" ", content).strip()[:TITLE_MAX_CHARS].strip()


def _with_message_count() -> QuerySet[Conversation]:
    return Conversation.objects.annotate(message_count=Count("messages"))


def _get_conversation(pk: int, *, with_message_count: bool = True) -> Conversation:
    queryset: QuerySet[Conversation] = (
        _with_message_count() if with_message_count else Conversation.objects.all()
    )
    conversation = queryset.filter(pk=pk).first()
    if conversation is None:
        raise NotFound(f"No existe la conversación {pk}.")
    return conversation


# ---------------------------------------------------------------------------
# GET / POST /api/chat/conversations/
# ---------------------------------------------------------------------------
class ConversationListView(CsrfProtectedAPIView):
    def get(self, request: Request) -> Response:
        return Response(
            {"results": ConversationSerializer(_with_message_count(), many=True).data}
        )

    def post(self, request: Request) -> Response:
        # The body is ignored on purpose. A conversation's title comes from its
        # first user message, so accepting a client-supplied title here would
        # fork that rule into two sources of truth.
        conversation = Conversation.objects.create()
        logger.info("conversation created id=%s", conversation.pk)
        return Response(ConversationSerializer(conversation).data, status=201)


# ---------------------------------------------------------------------------
# GET / DELETE /api/chat/conversations/<id>/
# ---------------------------------------------------------------------------
class ConversationDetailView(CsrfProtectedAPIView):
    def get(self, request: Request, pk: int) -> Response:
        conversation = _get_conversation(pk)
        messages = (
            conversation.messages
            # The run is the reverse side of a one-to-one, so a join covers it;
            # tool calls are to-many and stay out of the join to avoid multiplying
            # rows.
            .select_related("run")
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
        _get_conversation(pk, with_message_count=False)
        # CASCADE on every child: messages, their runs and the tool calls under
        # those runs go with the conversation.
        Conversation.objects.filter(pk=pk).delete()
        logger.info("conversation deleted id=%s", pk)
        return Response(status=204)


# ---------------------------------------------------------------------------
# POST /api/chat/messages/
# ---------------------------------------------------------------------------
class ChatMessageView(CsrfProtectedAPIView):
    def post(self, request: Request) -> Response:
        body = request.data
        if not isinstance(body, dict):
            raise ValidationError(
                "Se espera un objeto JSON con 'content' y, opcionalmente, "
                "'conversation_id'."
            )
        if "content" not in body:
            raise ValidationError({"content": ["Falta el mensaje."]})

        content = _clean_content(body["content"])
        conversation_id = _clean_conversation_id(body)

        if conversation_id is None:
            conversation = Conversation.objects.create()
        else:
            conversation = _get_conversation(conversation_id, with_message_count=False)

        # Untitled and empty covers both entry points: a conversation created by
        # this request, and an empty one made by POST /conversations/ earlier. An
        # existing title is never rewritten, so renames stay possible.
        needs_title = not conversation.title and not conversation.messages.exists()

        user_message = Message.objects.create(
            conversation=conversation,
            role=Message.Role.USER,
            content=content,
        )
        if needs_title:
            conversation.title = _derive_title(content)
            conversation.save(update_fields=["title", "updated_at"])

        # Outside any transaction, and the only place the provider is called.
        assistant_message, run = answer(conversation)

        logger.info(
            "chat turn conversation=%s run=%s status=%s iters=%s tools=%s ms=%s",
            conversation.pk,
            run.pk,
            run.status,
            run.iterations,
            run.tool_calls.count(),
            run.latency_ms,
        )

        return Response(
            {
                # The same conversation shape the list returns, so the client can
                # move the conversation to the top of its sidebar in place.
                "conversation": ConversationSerializer(conversation).data,
                # This turn's two messages, refetched so the payload is
                # byte-identical to what GET /conversations/<id>/ will return.
                "messages": MessageSerializer(
                    conversation.messages.filter(
                        pk__in=(user_message.pk, assistant_message.pk)
                    )
                    .select_related("run")
                    .prefetch_related("run__tool_calls")
                    .order_by("id"),
                    many=True,
                ).data,
                "run": AgentRunSerializer(run).data,
            },
            status=201,
        )
