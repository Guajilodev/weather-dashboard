"""Assistant HTTP routes, mounted at /api/chat/ by config/urls.py.

Three routes, one per thing the chat screen does: list or start conversations,
open one (which is also what a page reload hits), and send a message.
"""

from __future__ import annotations

from django.urls import path

from assistant import views

urlpatterns = [
    path(
        "conversations/",
        views.ConversationListView.as_view(),
        name="conversation-list",
    ),
    path(
        "conversations/<int:pk>/",
        views.ConversationDetailView.as_view(),
        name="conversation-detail",
    ),
    path("messages/", views.ChatMessageView.as_view(), name="chat-message"),
]
