"""세션 토큰을 서버에서 끊기(issue #822).

- 로그아웃(`DELETE /api/devices/{id}`)은 그 요청을 보낸 토큰만 끊는다 — 같은 사람의 다른 기기는 그대로.
- 구성원 '모든 기기 로그아웃'(`POST /api/admin/members/{id}/logout-all`)은 그때까지 나온 토큰을 모두 끊고 열린 웹소켓도 끊는다.
- 끊긴 토큰은 `/api/me` 401, `/ws` 4401. 아무것도 끊지 않은 사람의 토큰(배포 직후 모든 기존 로그인)은 그대로 통한다.
"""

from datetime import UTC, datetime, timedelta

import jwt
import pytest

from moonlet_server.models import RevokedSession, SessionCut, User
from moonlet_server.security import JWT_ALGORITHM

from test_messaging import DEVICE, auth, client, open_ws, push, register  # noqa: F401
from test_ws_lifetime import close_code, connect_rejected, kid, login  # noqa: F401

SECRET = "test-secret-0123456789abcdef0123456789"


def token(user_id, seconds_ago):
    """지금 서버가 내는 것과 같은 꼴(sub·iat·exp만)의 토큰. iat를 달리해 기기 둘을 흉내 낸다."""
    now = datetime.now(UTC)
    return jwt.encode({"sub": str(user_id), "iat": now - timedelta(seconds=seconds_ago), "exp": now + timedelta(days=30)},
                      SECRET, algorithm=JWT_ALGORITHM)


def who(tok):
    return {"headers": {"Authorization": f"Bearer {tok}"}, "token": tok}


def backdate(client, user_id, seconds=3600):
    """계정 행을 한 시간 전에 만든 것으로 — 그보다 뒤에 나온 옛 토큰을 만들 수 있게(issue #817 검사)."""
    with client.app.state.db.open() as s:
        s.get(User, user_id).created_at = datetime.now(UTC).replace(tzinfo=None) - timedelta(seconds=seconds)
        s.commit()


def me(client, tok):
    return client.get("/api/me", headers={"Authorization": f"Bearer {tok}"}).status_code


def logout_all(client, actor, user_id):
    return client.post(f"/api/admin/members/{user_id}/logout-all", headers=actor["headers"]).status_code


def test_existing_tokens_keep_working(client, auth):
    """배포 직후: 끊은 기록이 없으니 지금 꼴의 옛 토큰은 HTTP·웹소켓 모두 통한다."""
    backdate(client, auth["user_id"])
    old = who(token(auth["user_id"], 600))
    assert me(client, old["token"]) == 200
    ws, _ = open_ws(client, old)
    ws.__exit__(None, None, None)


def test_logout_ends_only_that_device_token(client, auth):
    backdate(client, auth["user_id"])
    phone, desktop = who(token(auth["user_id"], 20)), who(token(auth["user_id"], 10))
    register(client, phone)
    assert client.delete(f"/api/devices/{DEVICE}", headers=phone["headers"]).status_code == 204
    assert me(client, phone["token"]) == 401
    assert connect_rejected(client, phone) == 4401
    assert me(client, desktop["token"]) == 200  # 다른 기기는 그대로
    assert me(client, auth["token"]) == 200


def test_logout_without_registered_device_still_ends_token(client, auth):
    """기기 등록 전에 로그아웃해도(등록 실패 등) 그 토큰은 끊긴다."""
    backdate(client, auth["user_id"])
    t = who(token(auth["user_id"], 20))
    assert client.delete("/api/devices/never-registered", headers=t["headers"]).status_code == 204
    assert me(client, t["token"]) == 401


def test_expired_revocations_are_pruned(client, auth):
    with client.app.state.db.open() as s:
        s.add(RevokedSession(user_id=auth["user_id"], issued_at=1, expires_at=2))
        s.commit()
    backdate(client, auth["user_id"])
    t = who(token(auth["user_id"], 20))
    assert client.delete(f"/api/devices/{DEVICE}", headers=t["headers"]).status_code == 204
    with client.app.state.db.open() as s:
        assert s.get(RevokedSession, (auth["user_id"], 1)) is None


def test_logout_all_cuts_every_token_and_live_socket(client, auth, kid):
    # 토큰 iat는 초 단위라, 끊은 그 초에 나온 토큰(방금 로그인한 기기)은 통한다 — 그래서 앞서 나온 토큰 둘로 본다
    backdate(client, kid["user_id"])
    phone, other = who(token(kid["user_id"], 20)), who(token(kid["user_id"], 30))
    register(client, phone)
    ws, conn = open_ws(client, phone)
    try:
        assert logout_all(client, auth, kid["user_id"]) == 204
        assert close_code(conn) == 4401  # 열린 웹소켓도 바로 끊긴다
    finally:
        ws.__exit__(None, None, None)
    for t in (phone, other):
        assert me(client, t["token"]) == 401
        assert connect_rejected(client, t) == 4401
    again = login(client, "kid@example.com")  # 다시 로그인하면 그대로 쓴다(계정 상태는 그대로)
    assert me(client, again["token"]) == 200
    assert me(client, auth["token"]) == 200  # 집주인 세션은 영향 없음


def test_ping_catches_cut_made_outside_admin_screen(client, auth):
    """관리 화면을 거치지 않은 끊기(DB 직접)도 다음 ping에서 끊는다."""
    register(client, auth)
    ws, conn = open_ws(client, auth)
    try:
        with client.app.state.db.open() as s:
            s.add(SessionCut(user_id=auth["user_id"], not_before=int(datetime.now(UTC).timestamp()) + 60))
            s.commit()
        conn.send_json({"type": "ping"})
        assert close_code(conn) == 4401
    finally:
        ws.__exit__(None, None, None)


def test_owner_can_log_out_own_devices(client, auth):
    """잃어버린 휴대폰처럼 집주인 자기 토큰이 샐 때를 위해 자기 자신에게도 쓸 수 있다."""
    backdate(client, auth["user_id"])
    lost = who(token(auth["user_id"], 30))
    assert logout_all(client, auth, auth["user_id"]) == 204
    assert me(client, lost["token"]) == 401


def test_member_without_admin_permission_is_forbidden(client, auth, kid):
    assert logout_all(client, kid, auth["user_id"]) == 403
    assert me(client, auth["token"]) == 200


@pytest.fixture
def manager(client, auth):
    """집주인이 아닌 구성원 관리자."""
    r = client.post("/api/admin/roles", json={"key": "manager", "name": "관리", "permissions": ["admin.members"]},
                    headers=auth["headers"])
    assert r.status_code == 201, r.text
    r = client.post("/api/admin/members", json={"email": "m@example.com", "role_key": "manager"}, headers=auth["headers"])
    assert r.status_code == 201, r.text
    return login(client, "m@example.com")


def test_non_owner_admin_cannot_log_out_owner(client, auth, manager, kid):
    assert logout_all(client, manager, auth["user_id"]) == 403
    assert me(client, auth["token"]) == 200
    assert logout_all(client, manager, kid["user_id"]) == 204


def test_unknown_member_is_404(client, auth):
    assert logout_all(client, auth, 9999) == 404
