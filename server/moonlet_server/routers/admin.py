from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import func, select

from ..catalog import CAPTAIN, FEATURE_KEYS, FEATURES
from ..deps import SessionDep, require_permission
from ..models import Role, RolePermission, User, UserStatus
from ..realtime import REVOKED, revoke_ws
from ..sessions import end_all_sessions
from ..schemas import (
    InviteRequest,
    MemberUpdateRequest,
    PermissionOut,
    RoleCreateRequest,
    RoleOut,
    RoleUpdateRequest,
    UserOut,
)
from ..stock import StockError
from ..stock.approvers import forget_user
from ..tf import drop_access
from ..views import user_out

router = APIRouter(prefix="/api/admin", tags=["admin"])

MembersAdmin = Annotated[User, Depends(require_permission("admin.members"))]
RolesAdmin = Annotated[User, Depends(require_permission("admin.roles"))]
# 구성원 관리자도 초대·역할 변경 화면에서 역할 목록은 봐야 한다.
RolesReader = Annotated[User, Depends(require_permission("admin.roles", "admin.members"))]


def _forbid(detail: str) -> HTTPException:
    return HTTPException(status.HTTP_403_FORBIDDEN, detail)


def _get_role(session, key: str) -> Role:
    role = session.get(Role, key)
    if role is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"없는 역할입니다: {key}")
    return role


def _validate_permissions(keys: list[str]) -> list[str]:
    unknown = set(keys) - FEATURE_KEYS
    if unknown:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"없는 권한입니다: {sorted(unknown)}")
    return sorted(set(keys))


# ---- 구성원 ----


@router.get("/members")
def list_members(_: MembersAdmin, session: SessionDep) -> list[UserOut]:
    users = session.scalars(select(User).order_by(User.is_owner.desc(), User.created_at))
    return [user_out(u) for u in users]


@router.post("/members", status_code=status.HTTP_201_CREATED)
def invite_member(body: InviteRequest, actor: MembersAdmin, session: SessionDep) -> UserOut:
    email = body.email.lower()
    if session.scalar(select(User).where(User.email == email)):
        raise HTTPException(status.HTTP_409_CONFLICT, "이미 초대된 이메일입니다")
    _get_role(session, body.role_key)
    if body.role_key == CAPTAIN and actor.role_key != CAPTAIN:
        raise _forbid("Captain 역할은 Captain만 부여할 수 있습니다")
    user = User(email=email, role_key=body.role_key, status=UserStatus.INVITED, invited_by_id=actor.id)
    session.add(user)
    session.commit()
    session.refresh(user)
    return user_out(user)


def _guard_target(actor: User, target: User) -> None:
    if target.is_owner:
        raise _forbid("집주인 계정은 변경할 수 없습니다")
    if target.id == actor.id:
        raise _forbid("자기 자신은 변경할 수 없습니다")
    if target.role_key == CAPTAIN and actor.role_key != CAPTAIN:
        raise _forbid("Captain 계정은 Captain만 변경할 수 있습니다")


def _get_member(session, user_id: int) -> User:
    user = session.get(User, user_id)
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    return user


@router.patch("/members/{user_id}")
def update_member(
    user_id: int, body: MemberUpdateRequest, actor: MembersAdmin, session: SessionDep, request: Request
) -> UserOut:
    target = _get_member(session, user_id)
    _guard_target(actor, target)
    if body.role_key is not None:
        _get_role(session, body.role_key)
        if body.role_key == CAPTAIN and actor.role_key != CAPTAIN:
            raise _forbid("Captain 역할은 Captain만 부여할 수 있습니다")
        target.role_key = body.role_key
    if body.status is not None:
        if body.status == UserStatus.ACTIVE and target.last_login_at is None:
            target.status = UserStatus.INVITED  # 다시 활성화해도 로그인 전이면 초대 상태
        else:
            target.status = body.status
    session.commit()
    session.refresh(target)
    if target.status == UserStatus.DISABLED:
        revoke_ws(request, REVOKED, user_id=target.id)  # 붙어 있던 기기로 더 보내지 않는다(issue #588)
        request.app.state.stock.forget(target.id)  # 증권 토큰은 메모리에서 지운다. 암호문은 다시 켤 때 이어 쓰게 둔다(AR-56)
    return user_out(target)


@router.delete("/members/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_member(user_id: int, actor: MembersAdmin, session: SessionDep, request: Request) -> Response:
    target = _get_member(session, user_id)
    _guard_target(actor, target)
    # 기기·VPN peer·미전달 메시지·증권 키는 외래 키 CASCADE로 함께 지워진다. id는 retired_user_ids에 남아 다시 쓰이지 않는다(issue #817).
    try:  # 주식 주문을 보내는 중이면 잠깐 막는다 — 결과를 적을 곳이 사라진다(AR-56 4절)
        request.app.state.stock.orders_desk.hold(session, target.id, accept_unknown=True)
    except StockError as e:
        session.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, e.message) from None
    drop_access(session, target.id)
    session.delete(target)
    session.commit()
    revoke_ws(request, REVOKED, user_id=user_id)
    request.app.state.stock.forget(user_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/members/{user_id}/logout-all", status_code=status.HTTP_204_NO_CONTENT)
def logout_member_everywhere(user_id: int, actor: MembersAdmin, session: SessionDep, request: Request) -> Response:
    """이 사람의 모든 기기를 로그아웃한다(issue #822). 지금까지 나온 토큰이 모두 끊기고 열린 웹소켓도 끊긴다.

    계정 상태·역할·기기 기록은 바꾸지 않는다 — 그 사람은 다시 로그인하면 그대로 쓴다.
    잃어버린 기기에 대비해 자기 자신에게도 쓸 수 있다. 집주인 계정은 집주인만, Captain 계정은 Captain만.
    """
    target = _get_member(session, user_id)
    if target.id != actor.id:
        if target.is_owner and not actor.is_owner:
            raise _forbid("집주인 계정은 집주인만 로그아웃시킬 수 있습니다")
        if target.role_key == CAPTAIN and actor.role_key != CAPTAIN:
            raise _forbid("Captain 계정은 Captain만 변경할 수 있습니다")
    end_all_sessions(session, target.id)
    forget_user(session, target.id)  # 주문용 휴대폰 등록도 모두 푼다(AR-57 11절)
    request.app.state.stock.phones.forget_once(target.id)
    session.commit()
    revoke_ws(request, REVOKED, user_id=target.id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---- 역할 · 권한 ----


@router.get("/permissions")
def list_permissions(_: RolesAdmin) -> list[PermissionOut]:
    return [PermissionOut(key=f.key, title=f.title, group=f.group) for f in FEATURES]


def _role_out(session, role: Role) -> RoleOut:
    count = session.scalar(select(func.count()).select_from(User).where(User.role_key == role.key))
    return RoleOut(
        key=role.key,
        name=role.name,
        is_system=role.is_system,
        editable=role.key != CAPTAIN,
        permissions=sorted(role.permission_keys),
        member_count=count,
    )


@router.get("/roles")
def list_roles(_: RolesReader, session: SessionDep) -> list[RoleOut]:
    roles = session.scalars(select(Role).order_by(Role.is_system.desc(), Role.key))
    return [_role_out(session, r) for r in roles]


@router.post("/roles", status_code=status.HTTP_201_CREATED)
def create_role(body: RoleCreateRequest, _: RolesAdmin, session: SessionDep) -> RoleOut:
    if session.get(Role, body.key):
        raise HTTPException(status.HTTP_409_CONFLICT, "이미 있는 역할 키입니다")
    role = Role(key=body.key, name=body.name, is_system=False)
    role.permissions = [RolePermission(permission_key=k) for k in _validate_permissions(body.permissions)]
    session.add(role)
    session.commit()
    return _role_out(session, role)


@router.patch("/roles/{key}")
def update_role(key: str, body: RoleUpdateRequest, _: RolesAdmin, session: SessionDep) -> RoleOut:
    role = session.get(Role, key)
    if role is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    if role.key == CAPTAIN:
        raise _forbid("Captain 역할은 항상 전체 권한을 가지며 수정할 수 없습니다")
    if body.name is not None:
        role.name = body.name
    if body.permissions is not None:
        role.permissions = [
            RolePermission(permission_key=k) for k in _validate_permissions(body.permissions)
        ]
    session.commit()
    session.refresh(role)
    return _role_out(session, role)


@router.delete("/roles/{key}", status_code=status.HTTP_204_NO_CONTENT)
def delete_role(key: str, _: RolesAdmin, session: SessionDep) -> Response:
    role = session.get(Role, key)
    if role is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    if role.is_system:
        raise _forbid("기본 역할은 삭제할 수 없습니다")
    if _role_out(session, role).member_count:
        raise HTTPException(status.HTTP_409_CONFLICT, "이 역할을 쓰는 구성원이 있습니다")
    session.delete(role)
    session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
