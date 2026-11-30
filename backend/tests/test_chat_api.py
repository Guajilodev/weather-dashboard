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
    # The envelope must match every other error, or the client needs a second
    # error path just for this one case.
    assert response.json()["error"]["status"] == 403


def test_post_with_csrf_token_is_accepted(db, fake_answer):
    client = Client(enforce_csrf_checks=True)
    list_client = Client()
    list_client.get("/api/csrf/")
    token = list_client.cookies["csrftoken"].value

    client.cookies["csrftoken"] = token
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
    # Arguments and summary are exposed; nothing secret can reach them by design,
    # because agent.py persists only the exception class name on failure.
    assert tool_calls[0]["arguments"]["city"] == "Madrid"


def test_message_appends_to_existing_conversation(db, fake_answer):
    conversation = Conversation.objects.create(title="Título existente")

    response = Client().post(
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
    old = Conversation.objects.create(title="vieja")
    new = Conversation.objects.create(title="nueva")
    Message.objects.create(conversation=new, role=Message.Role.USER, content="a")
    Message.objects.create(conversation=new, role=Message.Role.ASSISTANT, content="b")

    payload = Client().get(LIST_URL).json()

    assert [item["title"] for item in payload["results"]] == ["nueva", "vieja"]
    assert payload["results"][0]["message_count"] == 2
    assert payload["results"][1]["message_count"] == 0
    assert new.id and old.id


def test_detail_returns_history_with_runs(db, fake_answer):
    Client().post(
        MESSAGES_URL, {"content": "promedio"}, content_type="application/json"
    )
    conversation = Conversation.objects.get()

    payload = Client().get(f"{LIST_URL}{conversation.id}/").json()

    assert len(payload["messages"]) == 2
    assistant_message = payload["messages"][1]
    assert assistant_message["run"]["status"] == "ok"
    assert assistant_message["run"]["tool_calls"][0]["name"] == "calcular_estadistica"


def test_detail_of_missing_conversation_is_404(db):
    assert Client().get(f"{LIST_URL}99999/").status_code == 404


def test_delete_removes_the_conversation_and_its_messages(db, fake_answer):
    Client().post(MESSAGES_URL, {"content": "hola"}, content_type="application/json")
    conversation = Conversation.objects.get()

    response = Client().delete(f"{LIST_URL}{conversation.id}/")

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
