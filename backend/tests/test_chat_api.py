import pytest
from django.test import Client

from assistant import views as assistant_views
from assistant.models import AgentRun, Conversation, Message, ToolCall

LIST_URL = "/api/chat/conversations/"
MESSAGES_URL = "/api/chat/messages/"


@pytest.fixture
def fake_answer(monkeypatch):
    calls: list[dict] = []

    def _answer(
        conversation: Conversation,
        *,
        selected_cities: list[str] | None = None,
        tz=None,
    ) -> tuple[Message, AgentRun]:
        calls.append({"selected_cities": list(selected_cities or []), "tz": tz})
        message = Message.objects.create(
            conversation=conversation,
            role=Message.Role.ASSISTANT,
            content="En Madrid el promedio fue 20.0 °C sobre 3 observaciones.",
        )
        run = AgentRun.objects.create(
            message=message,
            model="groq/openai/gpt-oss-120b",
            status=AgentRun.Status.OK,
            iterations=1,
            latency_ms=42,
        )
        ToolCall.objects.create(
            run=run,
            name="calcular_estadistica",
            arguments={"city": "Madrid", "metric": "temperature", "aggregation": "avg"},
            result_summary={"filters": {"city": "Madrid"}, "row_count": 3, "value": 20.0},
            result_count=3,
            latency_ms=7,
        )
        return message, run

    monkeypatch.setattr(assistant_views, "answer", _answer)
    return calls


def test_post_without_csrf_token_is_rejected(db):
    client = Client(enforce_csrf_checks=True)

    response = client.post(
        MESSAGES_URL, {"content": "hola"}, content_type="application/json"
    )

    assert response.status_code == 403
    assert response.json()["error"]["status"] == 403


def test_post_with_csrf_token_is_accepted(db, fake_answer):
    client = Client(enforce_csrf_checks=True)
    list_client = Client()
    list_client.get("/api/csrf/")
    token = list_client.cookies["wd_csrf"].value

    client.cookies["wd_csrf"] = token
    response = client.post(
        MESSAGES_URL,
        {"content": "¿Cuál fue el promedio en Madrid?"},
        content_type="application/json",
        HTTP_X_CSRFTOKEN=token,
    )

    assert response.status_code == 201


def test_safe_methods_are_not_csrf_protected(db):
    client = Client(enforce_csrf_checks=True)

    assert client.get(LIST_URL).status_code == 200


def test_message_creates_conversation_and_returns_evidence(db, fake_answer):
    response = Client().post(
        MESSAGES_URL,
        {"content": "  ¿Cuál fue el promedio en Madrid?  "},
        content_type="application/json",
    )

    assert response.status_code == 201
    payload = response.json()

    assert payload["conversation"]["id"] == Conversation.objects.get().id
    assert payload["conversation"]["title"] == "¿Cuál fue el promedio en Madrid?"

    user_message, assistant_message = payload["messages"]
    assert user_message["role"] == "user"
    assert user_message["content"] == "¿Cuál fue el promedio en Madrid?"
    assert user_message["run"] is None

    assert assistant_message["role"] == "assistant"
    tool_calls = assistant_message["run"]["tool_calls"]
    assert tool_calls[0]["name"] == "calcular_estadistica"
    assert tool_calls[0]["result_count"] == 3
    assert tool_calls[0]["arguments"]["city"] == "Madrid"


def test_message_appends_to_existing_conversation(db, fake_answer):
    client = Client()
    client.get(LIST_URL)
    conversation = Conversation.objects.create(
        title="Título existente", session_key=client.session.session_key
    )

    response = client.post(
        MESSAGES_URL,
        {"conversation_id": conversation.id, "content": "otra pregunta"},
        content_type="application/json",
    )

    assert response.status_code == 201
    assert response.json()["conversation"]["title"] == "Título existente"
    assert Message.objects.filter(conversation=conversation).count() == 2


def test_empty_and_oversized_content_are_rejected(db, fake_answer):
    client = Client()

    empty = client.post(MESSAGES_URL, {"content": "   "}, content_type="application/json")
    too_long = client.post(
        MESSAGES_URL, {"content": "x" * 2001}, content_type="application/json"
    )

    assert empty.status_code == 400
    assert too_long.status_code == 400
    assert Message.objects.count() == 0


def test_non_text_content_is_rejected(db, fake_answer):
    response = Client().post(
        MESSAGES_URL, {"content": 5}, content_type="application/json"
    )

    assert response.status_code == 400


def test_stale_conversation_id_is_404(db, fake_answer):
    response = Client().post(
        MESSAGES_URL,
        {"conversation_id": 99999, "content": "hola"},
        content_type="application/json",
    )

    assert response.status_code == 404
    assert Message.objects.count() == 0


def test_list_returns_newest_first_with_message_count(db):
    client = Client()
    client.get(LIST_URL)
    session_key = client.session.session_key
    old = Conversation.objects.create(title="vieja", session_key=session_key)
    new = Conversation.objects.create(title="nueva", session_key=session_key)
    Message.objects.create(conversation=new, role=Message.Role.USER, content="a")
    Message.objects.create(conversation=new, role=Message.Role.ASSISTANT, content="b")

    payload = client.get(LIST_URL).json()

    assert [item["title"] for item in payload["results"]] == ["nueva", "vieja"]
    assert payload["results"][0]["message_count"] == 2
    assert payload["results"][1]["message_count"] == 0
    assert new.id and old.id


def test_detail_returns_history_with_runs(db, fake_answer):
    client = Client()
    client.post(
        MESSAGES_URL, {"content": "promedio"}, content_type="application/json"
    )
    conversation = Conversation.objects.get()

    payload = client.get(f"{LIST_URL}{conversation.id}/").json()

    assert len(payload["messages"]) == 2
    assistant_message = payload["messages"][1]
    assert assistant_message["run"]["status"] == "ok"
    assert assistant_message["run"]["tool_calls"][0]["name"] == "calcular_estadistica"


def test_detail_of_missing_conversation_is_404(db):
    assert Client().get(f"{LIST_URL}99999/").status_code == 404


def test_delete_removes_the_conversation_and_its_messages(db, fake_answer):
    client = Client()
    client.post(MESSAGES_URL, {"content": "hola"}, content_type="application/json")
    conversation = Conversation.objects.get()

    response = client.delete(f"{LIST_URL}{conversation.id}/")

    assert response.status_code == 204
    assert Conversation.objects.count() == 0
    assert Message.objects.count() == 0


def test_create_empty_conversation(db):
    response = Client().post(LIST_URL, {}, content_type="application/json")

    assert response.status_code == 201
    assert response.json()["message_count"] == 0


def test_selected_cities_are_normalized_and_forwarded(db, fake_answer):
    response = Client().post(
        MESSAGES_URL,
        {
            "content": "¿Es buen día para correr?",
            "selected_cities": ["Madrid", "madrid", "Lima"],
            "timezone": "America/Bogota",
        },
        content_type="application/json",
    )

    assert response.status_code == 201
    assert fake_answer[0]["selected_cities"] == ["Madrid", "Lima"]
    assert fake_answer[0]["tz"].key == "America/Bogota"


def test_invalid_timezone_is_rejected(db, fake_answer):
    response = Client().post(
        MESSAGES_URL,
        {"content": "hola", "timezone": "Mars/Olympus"},
        content_type="application/json",
    )

    assert response.status_code == 400


def test_conversations_are_isolated_by_session(db, fake_answer):
    owner = Client()
    other = Client()

    created = owner.post(
        MESSAGES_URL, {"content": "hola"}, content_type="application/json"
    ).json()
    conv_id = created["conversation"]["id"]

    assert other.get(LIST_URL).json()["results"] == []
    assert other.get(f"{LIST_URL}{conv_id}/").status_code == 404
    assert other.delete(f"{LIST_URL}{conv_id}/").status_code == 404
    assert (
        other.post(
            MESSAGES_URL,
            {"content": "otro", "conversation_id": conv_id},
            content_type="application/json",
        ).status_code
        == 404
    )
    assert Conversation.objects.count() == 1


def test_chat_endpoint_is_rate_limited(db, fake_answer, monkeypatch):
    from django.core.cache import cache
    from rest_framework.throttling import ScopedRateThrottle

    cache.clear()
    monkeypatch.setattr(ScopedRateThrottle, "get_rate", lambda self: "2/min")

    client = Client()
    assert (
        client.post(MESSAGES_URL, {"content": "uno"}, content_type="application/json").status_code
        == 201
    )
    assert (
        client.post(MESSAGES_URL, {"content": "dos"}, content_type="application/json").status_code
        == 201
    )
    limited = client.post(
        MESSAGES_URL, {"content": "tres"}, content_type="application/json"
    )
    assert limited.status_code == 429


def test_chat_stream_emits_status_delta_and_done(db, monkeypatch):
    from assistant import views as chat_views
    from assistant.models import AgentRun
    from assistant.agent import AgentOutcome, ToolCallRecord
    from assistant.tools import ToolResult

    def fake_steps(conversation, *, selected_cities=None, tz=None):
        yield ("status", {"phase": "tool", "tool": "consultar_clima"})
        yield (
            "outcome",
            AgentOutcome(
                content="Madrid: 20°C.",
                status=AgentRun.Status.OK,
                iterations=2,
                latency_ms=15,
                model="test-model",
                tool_calls=[
                    ToolCallRecord(
                        name="consultar_clima",
                        arguments={"city": "Madrid"},
                        result=ToolResult(
                            name="consultar_clima",
                            ok=True,
                            count=1,
                            data={"rows": []},
                            latency_ms=5,
                        ),
                    )
                ],
            ),
        )

    monkeypatch.setattr(chat_views, "iter_agent_steps", fake_steps)

    client = Client()
    response = client.post(
        "/api/chat/messages/stream/",
        {"content": "¿Clima en Madrid?"},
        content_type="application/json",
    )

    assert response.status_code == 200
    assert response["Content-Type"].startswith("text/event-stream")

    from asgiref.sync import async_to_sync

    async def _read_stream() -> bytes:
        chunks: list[bytes] = []
        async for chunk in response.streaming_content:
            chunks.append(chunk if isinstance(chunk, bytes) else chunk.encode("utf-8"))
        return b"".join(chunks)

    body = async_to_sync(_read_stream)().decode("utf-8")
    assert "event: status" in body
    assert '"tool": "consultar_clima"' in body
    assert "event: delta" in body
    assert "event: done" in body
    assert Message.objects.filter(role=Message.Role.ASSISTANT).count() == 1
