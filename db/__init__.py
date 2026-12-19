"""Модуль интеграции с базой данных (PostgreSQL + SQLAlchemy 2.x)."""

from db.database import Database, DatabaseConnectionError
from db.dto import (
    AdminInteractionRecord,
    AttachmentData,
    AttachmentRecord,
    ChatData,
    ChatSummary,
    DownloadStatus,
    ExportedMessage,
    ExportedReaction,
    MessageData,
    ReactionCountData,
    ReactionItem,
    ReactionUpdateData,
    UserData,
    ensure_utc,
)
from db.repository import Repository

__all__ = [
    "AdminInteractionRecord",
    "AttachmentData",
    "AttachmentRecord",
    "ChatData",
    "ChatSummary",
    "Database",
    "DatabaseConnectionError",
    "DownloadStatus",
    "ExportedMessage",
    "ExportedReaction",
    "MessageData",
    "ReactionCountData",
    "ReactionItem",
    "ReactionUpdateData",
    "Repository",
    "UserData",
    "ensure_utc",
]
