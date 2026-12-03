"""Authentication, role-based access control (RBAC), and user management service."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Optional

from sqlalchemy import func, select

from config.settings import USER_ROLES
from database.connection import DatabaseManager
from database.models import User
from security.password import hash_password, verify_password
from utils.validators import ValidationError, require_non_empty

if TYPE_CHECKING:
    from audit.service import AuditService


class AuthError(ValidationError):
    """Raised when login, user management, or permission checks fail."""


ROLE_PERMISSIONS: dict[str, frozenset[str]] = {
    "Admin": frozenset(
        {
            "dashboard",
            "view_profits",
            "billing",
            "products",
            "manage_products",
            "inventory",
            "categories",
            "customers",
            "suppliers",
            "purchases",
            "sales_history",
            "sales_returns",
            "stock_adjustments",
            "expenses",
            "reports",
            "backup",
            "restore",
            "settings",
            "users",
            "audit",
        }
    ),
    "Cashier": frozenset(
        {
            "dashboard",
            "billing",
            "products",  # read-only search & label view; manage_products is Admin-only
            "sales_history",
        }
    ),
}


def normalize_role(role: str | None) -> str:
    clean = (role or "").strip()
    if clean in ("Admin", "Administrator"):
        return "Admin"
    if clean == "Cashier":
        return "Cashier"
    return clean


def has_permission(user: Optional[User], permission: str) -> bool:
    if user is None or not user.is_active:
        return False
    role = normalize_role(user.role)
    return permission in ROLE_PERMISSIONS.get(role, frozenset())


def require_permission(user: Optional[User], permission: str) -> None:
    if not has_permission(user, permission):
        raise AuthError(
            f"Access denied: '{permission}' requires Admin privileges."
        )


class AuthService:
    """Service layer for authentication, passwords, and user management."""

    def __init__(
        self, db: DatabaseManager, audit_service: AuditService | None = None
    ) -> None:
        self.db = db
        self.audit_service = audit_service

    def authenticate(self, username: str, password: str) -> User:
        """Verify username and password, returning the active User."""
        clean_user = (username or "").strip()
        if not clean_user or not password:
            raise AuthError("Username and password are required.")

        with self.db.session_scope() as session:
            user = session.scalar(
                select(User).where(func.lower(User.username) == clean_user.lower())
            )
            if user is None or not verify_password(password, user.password_hash):
                if self.audit_service:
                    self.audit_service.log_action(
                        action="LOGIN_FAILED",
                        module="Security",
                        description=f"Failed login attempt for username '{clean_user}'.",
                        username=clean_user,
                        user_role="Unknown",
                    )
                raise AuthError("Invalid username or password.")

            if not user.is_active:
                raise AuthError("This user account is deactivated. Contact Admin.")

            user.last_login_at = datetime.now()
            session.flush()
            session.refresh(user)

        if self.audit_service:
            self.audit_service.log_action(
                user=user,
                action="LOGIN_SUCCESS",
                module="Security",
                description=f"User '{user.username}' signed in.",
            )
        return user

    def log_logout(self, user: Optional[User]) -> None:
        if user is not None and self.audit_service:
            self.audit_service.log_action(
                user=user,
                action="LOGOUT",
                module="Security",
                description=f"User '{user.username}' signed out.",
            )

    def list_users(self) -> list[User]:
        with self.db.session_scope() as session:
            return list(
                session.scalars(
                    select(User).order_by(User.role.asc(), func.lower(User.username))
                ).all()
            )

    def create_user(
        self,
        *,
        username: str,
        full_name: str,
        role: str,
        password: str,
        actor: Optional[User] = None,
    ) -> User:
        if actor is not None:
            require_permission(actor, "users")

        clean_username = require_non_empty(username, "Username").lower()
        clean_full = require_non_empty(full_name, "Full Name")
        clean_role = normalize_role(role)
        if clean_role not in USER_ROLES:
            raise AuthError(f"Role must be one of {', '.join(USER_ROLES)}.")
        if len(password or "") < 4:
            raise AuthError("Password must be at least 4 characters long.")

        with self.db.session_scope() as session:
            existing = session.scalar(
                select(User).where(func.lower(User.username) == clean_username)
            )
            if existing is not None:
                raise AuthError(f"Username '{clean_username}' already exists.")

            user = User(
                username=clean_username,
                full_name=clean_full,
                role=clean_role,
                password_hash=hash_password(password),
                is_active=True,
                must_change_password=False,
            )
            session.add(user)
            session.flush()
            session.refresh(user)

        if self.audit_service:
            self.audit_service.log_action(
                user=actor,
                action="USER_CREATED",
                module="Users",
                description=f"Created user '{user.username}' with role '{user.role}'.",
            )
        return user

    def update_user(
        self,
        user_id: int,
        *,
        full_name: str,
        role: str,
        is_active: bool,
        actor: Optional[User] = None,
    ) -> User:
        if actor is not None:
            require_permission(actor, "users")

        clean_full = require_non_empty(full_name, "Full Name")
        clean_role = normalize_role(role)
        if clean_role not in USER_ROLES:
            raise AuthError(f"Role must be one of {', '.join(USER_ROLES)}.")

        with self.db.session_scope() as session:
            target = session.get(User, user_id)
            if target is None:
                raise AuthError(f"User ID {user_id} not found.")

            # Guard: never deactivate or demote the last active Admin
            was_active_admin = (
                normalize_role(target.role) == "Admin" and target.is_active
            )
            will_be_active_admin = clean_role == "Admin" and is_active
            if was_active_admin and not will_be_active_admin:
                other_admins = (
                    session.scalar(
                        select(func.count(User.id)).where(
                            User.id != user_id,
                            User.is_active.is_(True),
                            User.role.in_(("Admin", "Administrator")),
                        )
                    )
                    or 0
                )
                if other_admins == 0:
                    raise AuthError(
                        "Cannot deactivate or demote the last active Admin account."
                    )

            target.full_name = clean_full
            target.role = clean_role
            target.is_active = bool(is_active)
            session.flush()
            session.refresh(target)

        if self.audit_service:
            self.audit_service.log_action(
                user=actor,
                action="USER_UPDATED",
                module="Users",
                description=(
                    f"Updated user '{target.username}' (role={target.role}, active={target.is_active})."
                ),
            )
        return target

    def change_password(
        self,
        user_id: int,
        *,
        current_password: str,
        new_password: str,
    ) -> None:
        if len(new_password or "") < 4:
            raise AuthError("New password must be at least 4 characters long.")

        with self.db.session_scope() as session:
            user = session.get(User, user_id)
            if user is None:
                raise AuthError("User account not found.")
            if not verify_password(current_password, user.password_hash):
                raise AuthError("Current password is incorrect.")

            user.password_hash = hash_password(new_password)
            user.must_change_password = False
            session.flush()

        if self.audit_service:
            self.audit_service.log_action(
                user=user,
                action="PASSWORD_CHANGED",
                module="Security",
                description=f"User '{user.username}' changed their password.",
            )

    def admin_reset_password(
        self,
        *,
        actor: User,
        target_user_id: int,
        new_password: str,
    ) -> None:
        require_permission(actor, "users")
        if len(new_password or "") < 4:
            raise AuthError("New password must be at least 4 characters long.")

        with self.db.session_scope() as session:
            target = session.get(User, target_user_id)
            if target is None:
                raise AuthError("Target user not found.")
            target.password_hash = hash_password(new_password)
            session.flush()

        if self.audit_service:
            self.audit_service.log_action(
                user=actor,
                action="PASSWORD_RESET",
                module="Users",
                description=f"Admin reset password for user '{target.username}'.",
            )
