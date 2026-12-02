from app.core.permissions import (
    DEFAULT_ROLE_PERMISSIONS,
    Permission,
    RoleName,
    has_permission,
)


def test_every_role_has_permissions() -> None:
    assert set(DEFAULT_ROLE_PERMISSIONS) == set(RoleName)
    assert all(DEFAULT_ROLE_PERMISSIONS.values())


def test_platform_admin_cannot_read_organization_documents() -> None:
    granted = DEFAULT_ROLE_PERMISSIONS[RoleName.PLATFORM_ADMIN]
    assert not has_permission(granted, Permission.DOCUMENTS_READ)
    assert not has_permission(granted, Permission.CHAT_USE)


def test_employee_is_limited_to_search() -> None:
    assert DEFAULT_ROLE_PERMISSIONS[RoleName.EMPLOYEE] == {
        Permission.DOCUMENTS_READ,
        Permission.CHAT_USE,
    }


def test_only_executive_has_cross_department_analytics() -> None:
    holders = {
        role
        for role, perms in DEFAULT_ROLE_PERMISSIONS.items()
        if Permission.ANALYTICS_ORGANIZATION in perms
    }
    assert holders == {RoleName.EXECUTIVE}


def test_has_permission_denies_by_default() -> None:
    assert not has_permission([], Permission.DOCUMENTS_READ)
    assert has_permission(["documents:read"], Permission.DOCUMENTS_READ)


def test_actor_require_raises_without_permission() -> None:
    import uuid

    import pytest

    from app.core.permissions import Actor, PermissionDenied

    actor = Actor(
        user_id=uuid.uuid4(),
        organization_id=uuid.uuid4(),
        permissions=DEFAULT_ROLE_PERMISSIONS[RoleName.EMPLOYEE],
    )
    actor.require(Permission.DOCUMENTS_READ)
    with pytest.raises(PermissionDenied, match="documents:upload"):
        actor.require(Permission.DOCUMENTS_UPLOAD)
