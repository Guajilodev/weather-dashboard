from typing import Any
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers

from assistant.models import AgentRun, Conversation, Message, ToolCall
from weather.serializers import IsoZDateTimeField
from weather.validation import normalize_city, parse_timezone

MAX_MESSAGE_CHARS = 2000


class ChatMessageInputSerializer(serializers.Serializer):
    content = serializers.CharField(
        trim_whitespace=True,
        max_length=MAX_MESSAGE_CHARS,
        error_messages={
            "required": "Falta el mensaje.",
            "blank": "El mensaje no puede estar vacío.",
            "max_length": f"El mensaje no puede superar {MAX_MESSAGE_CHARS} caracteres.",
        },
    )
    conversation_id = serializers.IntegerField(
        required=False,
        allow_null=True,
        min_value=1,
        default=None,
        error_messages={
            "invalid": "Debe ser un entero positivo o null.",
            "min_value": "Debe ser un entero positivo o null.",
        },
    )
    selected_cities = serializers.ListField(
        child=serializers.CharField(),
        required=False,
        default=list,
    )
    timezone = serializers.CharField(required=False, allow_blank=True, default="UTC")

    def to_internal_value(self, data: Any) -> dict[str, Any]:
        if not isinstance(data, dict):
            raise serializers.ValidationError(
                "Se espera un objeto JSON con 'content' y, opcionalmente, 'conversation_id'."
            )
        if "content" in data and not isinstance(data["content"], str):
            raise serializers.ValidationError({"content": ["El mensaje debe ser texto."]})
        raw_conv = data.get("conversation_id")
        if isinstance(raw_conv, bool) or (raw_conv is not None and not isinstance(raw_conv, int)):
            raise serializers.ValidationError(
                {"conversation_id": ["Debe ser un entero positivo o null."]}
            )
        return super().to_internal_value(data)

    def validate_timezone(self, value: str) -> ZoneInfo:
        try:
            return parse_timezone(value)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.messages) from exc

    def validate_selected_cities(self, value: list[str]) -> list[str]:
        cities: list[str] = []
        seen: set[str] = set()
        for raw in value:
            try:
                city = normalize_city(raw)
            except DjangoValidationError as exc:
                raise serializers.ValidationError(exc.messages) from exc
            key = city.casefold()
            if key not in seen:
                seen.add(key)
                cities.append(city)
        max_cities = settings.WEATHER_MAX_CITIES_PER_REQUEST
        if len(cities) > max_cities:
            raise serializers.ValidationError(
                f"Se permiten como máximo {max_cities} ciudades seleccionadas."
            )
        return cities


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
        read_only_fields = fields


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
        read_only_fields = ["id", "status", "model", "iterations", "latency_ms", "error"]


class MessageSerializer(serializers.ModelSerializer):
    created_at = IsoZDateTimeField()
    run = AgentRunSerializer(read_only=True, allow_null=True)

    class Meta:
        model = Message
        fields = ["id", "role", "content", "created_at", "run"]
        read_only_fields = ["id", "role", "content"]


class ConversationSerializer(serializers.ModelSerializer):
    updated_at = IsoZDateTimeField()
    message_count = serializers.SerializerMethodField()

    class Meta:
        model = Conversation
        fields = ["id", "title", "updated_at", "message_count"]
        read_only_fields = ["id", "title"]

    def get_message_count(self, obj: Conversation) -> int:
        annotated = getattr(obj, "message_count", None)
        if annotated is not None:
            return int(annotated)
        return obj.messages.count()
