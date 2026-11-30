import logging
import re

from django.db.models import Count, QuerySet
from rest_framework.exceptions import NotFound
from rest_framework.request import Request
from rest_framework.response import Response

from assistant.agent import answer
from assistant.models import Conversation, Message
from assistant.serializers import (
    ChatMessageInputSerializer,
    ConversationSerializer,
    MessageSerializer,
)
from config.api import CsrfProtectedAPIView

logger = logging.getLogger("assistant.api")

TITLE_MAX_CHARS = 60
_WHITESPACE = re.compile(r"\s+")


def _derive_title(content: str) -> str:
    return _WHITESPACE.sub(" ", content).strip()[:TITLE_MAX_CHARS].strip()


def _with_message_count() -> QuerySet[Conversation]:
    return Conversation.objects.annotate(message_count=Count("messages"))


def _get_conversation(pk: int, *, with_message_count: bool = True) -> Conversation:
    queryset = _with_message_count() if with_message_count else Conversation.objects.all()
    conversation = queryset.filter(pk=pk).first()
    if conversation is None:
        raise NotFound(f"No existe la conversación {pk}.")
    return conversation


class ConversationListView(CsrfProtectedAPIView):
    def get(self, request: Request) -> Response:
        return Response(
            {"results": ConversationSerializer(_with_message_count(), many=True).data}
        )

    def post(self, request: Request) -> Response:
        conversation = Conversation.objects.create()
        conversation.message_count = 0
        logger.info("conversation created id=%s", conversation.pk)
        return Response(ConversationSerializer(conversation).data, status=201)


class ConversationDetailView(CsrfProtectedAPIView):
    def get(self, request: Request, pk: int) -> Response:
        conversation = _get_conversation(pk)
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
        conversation = _get_conversation(pk, with_message_count=False)
        conversation.delete()
        logger.info("conversation deleted id=%s", pk)
        return Response(status=204)


class ChatMessageView(CsrfProtectedAPIView):
    def post(self, request: Request) -> Response:
        serializer = ChatMessageInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        content: str = serializer.validated_data["content"]
        conversation_id: int | None = serializer.validated_data["conversation_id"]
        selected_cities: list[str] = serializer.validated_data["selected_cities"]
        tz = serializer.validated_data["timezone"]

        if conversation_id is None:
            conversation = Conversation.objects.create()
        else:
            conversation = _get_conversation(conversation_id, with_message_count=False)

        needs_title = not conversation.title and not conversation.messages.exists()

        user_message = Message.objects.create(
            conversation=conversation,
            role=Message.Role.USER,
            content=content,
        )
        if needs_title:
            conversation.title = _derive_title(content)
            conversation.save(update_fields=["title", "updated_at"])

        assistant_message, run = answer(
            conversation, selected_cities=selected_cities, tz=tz
        )

        turn_messages = list(
            conversation.messages.filter(pk__in=(user_message.pk, assistant_message.pk))
            .select_related("run")
            .prefetch_related("run__tool_calls")
            .order_by("id")
        )
        messages_data = MessageSerializer(turn_messages, many=True).data
        conversation = _get_conversation(conversation.pk)

        logger.info(
            "chat turn conversation=%s run=%s status=%s iters=%s tools=%s ms=%s",
            conversation.pk,
            run.pk,
            run.status,
            run.iterations,
            len(messages_data[1]["run"]["tool_calls"]),
            run.latency_ms,
        )

        return Response(
            {
                "conversation": ConversationSerializer(conversation).data,
                "messages": messages_data,
                "run": messages_data[1]["run"],
            },
            status=201,
        )
