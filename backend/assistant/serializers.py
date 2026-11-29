from __future__ import annotations

from rest_framework import serializers

from assistant.models import AgentRun, Conversation, Message, ToolCall
from weather.serializers import IsoZDateTimeField


class ToolCallSerializer(serializers.ModelSerializer):
    class Meta:
        model = ToolCall
        fields = [
            "name",
            "arguments",
            "result_summary",
            "result_count",
            "error",
            "latency_ms",
        ]
        read_only_fields = [
            "name",
            "arguments",
            "result_summary",
            "result_count",
            "error",
            "latency_ms",
        ]


class AgentRunSerializer(serializers.ModelSerializer):
    tool_calls = ToolCallSerializer(many=True, read_only=True)

    class Meta:
        model = AgentRun
        fields = [
            "id",
            "status",
            "model",
            "iterations",
            "latency_ms",
            "error",
            "tool_calls",
        ]
        read_only_fields = [
            "id",
            "status",
            "model",
            "iterations",
            "latency_ms",
            "error",
        ]


class MessageSerializer(serializers.ModelSerializer):
    created_at = IsoZDateTimeField(read_only=True)
    run = AgentRunSerializer(read_only=True, allow_null=True)

    class Meta:
        model = Message
        fields = ["id", "role", "content", "created_at", "run"]
        read_only_fields = ["id", "role", "content"]


class ConversationSerializer(serializers.ModelSerializer):
    updated_at = IsoZDateTimeField(read_only=True)
    message_count = serializers.SerializerMethodField()

    class Meta:
        model = Conversation
        fields = ["id", "title", "updated_at", "message_count"]
        read_only_fields = ["id", "title", "updated_at"]

    def get_message_count(self, obj: Conversation) -> int:
        annotated = getattr(obj, "message_count", None)
        if annotated is not None:
            return int(annotated)
        # Reached only for an object this request just wrote, so the count is
        # either 0 or 2 and the query is not worth pre-empting.
        return obj.messages.count()
