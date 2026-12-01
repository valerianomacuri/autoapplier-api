from autoapplier.domain.value_objects.role import ROLE_PERMISSIONS, Permission, Role, has_permission


def test_user_has_no_admin_permissions():
    assert not has_permission(Role.USER, Permission.ADMIN_USERS_READ)
    assert not has_permission(Role.USER, Permission.ADMIN_USERS_WRITE)


def test_admin_has_user_admin_permissions():
    assert has_permission(Role.ADMIN, Permission.ADMIN_USERS_READ)
    assert has_permission(Role.ADMIN, Permission.ADMIN_USERS_WRITE)


def test_every_role_is_mapped():
    assert set(ROLE_PERMISSIONS) == set(Role)
