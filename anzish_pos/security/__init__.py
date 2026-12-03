"""Security, authentication, user management, and RBAC module."""

from security.password import hash_password, verify_password
from security.service import (
    ROLE_PERMISSIONS,
    AuthError,
    AuthService,
    has_permission,
    normalize_role,
    require_permission,
)

__all__ = [
    "ROLE_PERMISSIONS",
    "AuthError",
    "AuthService",
    "hash_password",
    "has_permission",
    "normalize_role",
    "require_permission",
    "verify_password",
]
