"""Output shapes for the chat API.

Serialisation only, same rule as weather/serializers.py: no queries are decided
here and no business rule lives here. Three details that do matter:

* **Timestamps** reuse the weather app's `IsoZDateTimeField`, which is built on
  `weather.validation.iso_z`, so every endpoint in the product hands the browser
  the same UTC string with a `Z` suffix and `new Date(value)` never has to guess
  an offset.
* **Numbers stay numbers.** None of these columns is a Decimal, and the two JSON
  columns (tool arguments, sanitised result summary) are emitted as native JSON
  values, so no client ever receives `"12"` where it expects `12`.
* **Nothing sensitive is here.** The only error text a run carries is the
  exception *class name* chosen by assistant/agent.py, never the provider
  message: provider errors can echo request headers, and those contain the API
  key. Tool arguments are what the model asked the database for, not what the
  model was fed.
"""

from __future__ import annotations

from rest_framework import serializers

from assistant.models import AgentRun, Conversation, Message, ToolCall
from weather.serializers import IsoZDateTimeField


class ToolCallSerializer(serializers.ModelSerializer):
    """One tool invocation inside a run: name, arguments, sanitised output.

    No `id` and no `created_at`: the tool panel renders calls in the order they
    happened, which `ToolCall.Meta.ordering` (`id`) already guarantees, and the
    per-call duration is in `latency_ms`. `result_summary` is the compact record
    built by `assistant.tools.ToolResult.to_summary()` -- filters, row count and
    at most three sample rows -- so the API adds no further trimming.
    """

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
    """The run record: which model answered, how hard it worked, what it called.

    This is what the chat UI turns into a status badge, and what makes an answer
    auditable after the fact (S10: return evidence, S12: keep a short run log).
    `tool_calls` is nested because a run is never interesting on its own.
    """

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
    """One turn of the conversation, with the run that produced it when there is one.

    `allow_null` is explicit on the nested run: a user message has no run, and
    the client should read `run: null` rather than infer absence from a key that
    silently disappeared.
    """

    created_at = IsoZDateTimeField(read_only=True)
    run = AgentRunSerializer(read_only=True, allow_null=True)

    class Meta:
        model = Message
        fields = ["id", "role", "content", "created_at", "run"]
        read_only_fields = ["id", "role", "content"]


class ConversationSerializer(serializers.ModelSerializer):
    """Conversation summary used by the sidebar, the detail header and the
    response to a new conversation.

    `message_count` is not a column: list and detail queries annotate it, and a
    conversation created by `POST /conversations/` has no annotation yet, which
    is what the fallback below covers.
    """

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
