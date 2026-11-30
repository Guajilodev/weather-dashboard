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
    path("messages/stream/", views.ChatMessageStreamView.as_view(), name="chat-message-stream"),
]
