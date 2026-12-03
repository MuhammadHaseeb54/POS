"""Append-only audit logging service for sensitive POS and admin actions."""

from __future__ import annotations

from datetime import date, datetime, time
from typing import Optional

from sqlalchemy import desc, or_, select

from database.connection import DatabaseManager
from database.models import AuditLog, User

SENSITIVE_MARKERS = ("password", "secret", "token", "api_key", "credential")


def _sanitize_description(text: str) -> str:
    """Redact potential sensitive credential fragments before persisting logs."""
    cleaned = (text or "").strip()
    lower = cleaned.lower()
    for marker in SENSITIVE_MARKERS:
        if f"{marker}=" in lower or f"{marker}:" in lower:
            return "[REDACTED SENSITIVE DETAIL]"
    return cleaned


class AuditService:
    """Append-only service for recording and querying system audit trails."""

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    def log_action(
        self,
        *,
        action: str,
        module: str,
        description: str,
        user: Optional[User] = None,
        username: str | None = None,
        user_role: str | None = None,
    ) -> AuditLog:
        """Persist an immutable audit log entry."""
        resolved_user_id = user.id if user is not None else None
        resolved_username = (
            user.username if user is not None else (username or "system")
        )
        resolved_role = user.role if user is not None else (user_role or "System")

        entry = AuditLog(
            user_id=resolved_user_id,
            username=resolved_username,
            user_role=resolved_role,
            action=action.strip(),
            module=module.strip(),
            description=_sanitize_description(description),
            created_at=datetime.now(),
        )
        with self.db.session_scope() as session:
            session.add(entry)
            session.flush()
            session.refresh(entry)
            return entry

    def list_logs(
        self,
        *,
        search_query: str = "",
        module: Optional[str] = None,
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
        limit: int = 500,
    ) -> list[AuditLog]:
        """Return newest-first audit log entries."""
        query_text = (search_query or "").strip()
        with self.db.session_scope() as session:
            stmt = (
                select(AuditLog)
                .order_by(desc(AuditLog.created_at), desc(AuditLog.id))
                .limit(limit)
            )
            if module and module != "All Modules":
                stmt = stmt.where(AuditLog.module == module)
            if start_date is not None:
                stmt = stmt.where(
                    AuditLog.created_at >= datetime.combine(start_date, time.min)
                )
            if end_date is not None:
                stmt = stmt.where(
                    AuditLog.created_at <= datetime.combine(end_date, time.max)
                )
            if query_text:
                pattern = f"%{query_text}%"
                stmt = stmt.where(
                    or_(
                        AuditLog.username.ilike(pattern),
                        AuditLog.action.ilike(pattern),
                        AuditLog.module.ilike(pattern),
                        AuditLog.description.ilike(pattern),
                    )
                )
            return list(session.scalars(stmt).all())
