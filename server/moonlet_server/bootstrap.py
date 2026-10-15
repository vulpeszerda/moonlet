from sqlalchemy import select
from sqlalchemy.orm import Session

from .catalog import CAPTAIN, FEATURE_KEYS, SYSTEM_ROLES
from .models import Role, RolePermission, User, UserStatus


def seed(session: Session, owner_email: str) -> None:
    """시스템 역할과 집주인 계정을 보장한다. 여러 번 실행해도 안전하다."""
    for spec in SYSTEM_ROLES:
        role = session.get(Role, spec.key)
        if role is None:
            role = Role(key=spec.key, name=spec.name, is_system=True)
            role.permissions = [
                RolePermission(permission_key=k) for k in sorted(spec.default_permissions)
            ]
            session.add(role)

    # Captain은 카탈로그에 기능이 추가되면 자동으로 그 권한도 갖는다.
    captain = session.get(Role, CAPTAIN)
    for key in sorted(FEATURE_KEYS - captain.permission_keys):
        captain.permissions.append(RolePermission(permission_key=key))

    # 카탈로그에서 사라진 권한은 정리한다.
    for role in session.scalars(select(Role)):
        role.permissions = [p for p in role.permissions if p.permission_key in FEATURE_KEYS]

    email = owner_email.strip().lower()
    if email:
        owner = session.scalar(select(User).where(User.email == email))
        if owner is None:
            owner = User(email=email, status=UserStatus.INVITED)
            session.add(owner)
        owner.role_key = CAPTAIN
        owner.is_owner = True
        if owner.status == UserStatus.DISABLED:
            owner.status = UserStatus.INVITED

    session.commit()
