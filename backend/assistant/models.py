from __future__ import annotations

from django.db import models


class Conversation(models.Model):
    title = models.CharField(max_length=160, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True, db_index=True)

    class Meta:
        ordering = ["-updated_at"]
        verbose_name = "conversation"
        verbose_name_plural = "conversations"

    def __str__(self) -> str:
        return self.title or f"Conversation #{self.pk}"


class Message(models.Model):
    class Role(models.TextChoices):
        USER = "user", "user"
        ASSISTANT = "assistant", "assistant"

    conversation = models.ForeignKey(
        Conversation, related_name="messages", on_delete=models.CASCADE
    )
    role = models.CharField(max_length=16, choices=Role.choices)
    content = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]
        indexes = [models.Index(fields=["conversation", "id"], name="message_conv_id")]
        verbose_name = "message"
        verbose_name_plural = "messages"

    def __str__(self) -> str:
        return f"{self.role}: {self.content[:40]}"


class AgentRun(models.Model):
    class Status(models.TextChoices):
        OK = "ok", "ok"
        NO_DATA = "no_data", "no_data"
        CLARIFICATION = "clarification", "clarification"
        LLM_ERROR = "llm_error", "llm_error"
        TOOL_ERROR = "tool_error", "tool_error"
        ITERATION_LIMIT = "iteration_limit", "iteration_limit"
        NOT_CONFIGURED = "not_configured", "not_configured"

    conversation = models.ForeignKey(
        Conversation, related_name="runs", on_delete=models.CASCADE
    )
    message = models.OneToOneField(
        Message, related_name="run", on_delete=models.CASCADE
    )
    model = models.CharField(max_length=120)
    status = models.CharField(max_length=24, choices=Status.choices)
    iterations = models.PositiveSmallIntegerField(default=0)
    latency_ms = models.PositiveIntegerField(default=0)
    # Exception class name only. Never the message: provider errors can echo
    # request headers, and those contain the API key.
    error = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-id"]
        verbose_name = "agent run"
        verbose_name_plural = "agent runs"

    def __str__(self) -> str:
        return f"run #{self.pk} {self.status} ({self.iterations} iters)"


class ToolCall(models.Model):
    run = models.ForeignKey(AgentRun, related_name="tool_calls", on_delete=models.CASCADE)
    name = models.CharField(max_length=64)
    arguments = models.JSONField(default=dict)
    result_summary = models.JSONField(default=dict)
    result_count = models.IntegerField(default=0)
    error = models.CharField(max_length=300, blank=True)
    latency_ms = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]
        verbose_name = "tool call"
        verbose_name_plural = "tool calls"

    def __str__(self) -> str:
        return f"{self.name} -> {self.result_count} rows"
