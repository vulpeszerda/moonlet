"""지운 구성원의 user id가 새 구성원에게 넘어가지 않는다(issue #817).

users 표는 AUTOINCREMENT 없이 만들어져, SQLite가 가장 큰 지운 id를 다음 사람에게 다시 줬다.
그러면 지운 사람의 30일짜리 토큰이 새 사람 계정으로 통하고, tf 권한 Record의 user_id도 새 사람 것이 됐다.
"""

from datetime import UTC, datetime, timedelta

import jwt
import pytest
from sqlalchemy import delete, select

from moonlet_server import tf
from moonlet_server.models import Device, Record, RetiredUserId, User
from moonlet_server.security import JWT_ALGORITHM

from test_messaging import auth, client, push, register  # noqa: F401
from test_ws_lifetime import connect_rejected, login

SECRET = "test-secret-0123456789abcdef0123456789"
B = "b@example.com"
C = "c@example.com"


def invite(client, auth, email):
    r = client.post("/api/admin/members", json={"email": email, "role_key": "crew"}, headers=auth["headers"])
    assert r.status_code == 201, r.text
    return r.json()["id"]


def remove(client, auth, user_id):
    assert client.delete(f"/api/admin/members/{user_id}", headers=auth["headers"]).status_code == 204


def me_status(client, token):
    return client.get("/api/me", headers={"Authorization": f"Bearer {token}"}).status_code


def old_token(user_id, seconds_ago=60):
    now = datetime.now(UTC)
    return jwt.encode({"sub": str(user_id), "iat": now - timedelta(seconds=seconds_ago), "exp": now + timedelta(days=30)},
                      SECRET, algorithm=JWT_ALGORITHM)


def test_removed_id_is_not_given_to_next_member(client, auth):
    b_id = invite(client, auth, B)  # 가장 최근에 초대한 사람 = 가장 큰 id
    remove(client, auth, b_id)
    c_id = invite(client, auth, C)
    assert c_id != b_id and c_id > b_id
    with client.app.state.db.open() as s:
        assert s.get(RetiredUserId, b_id) is not None


def test_removed_member_token_fails_for_api_and_ws(client, auth):
    invite(client, auth, B)
    b = login(client, B)
    register(client, b)
    remove(client, auth, b["user_id"])
    invite(client, auth, C)
    assert me_status(client, b["token"]) == 401
    assert connect_rejected(client, b) == 4401
    c = login(client, C)
    assert me_status(client, c["token"]) == 200
    with client.app.state.db.open() as s:  # 지운 사람의 기기는 CASCADE로 함께 지워졌다
        assert s.scalar(select(Device).where(Device.user_id == b["user_id"])) is None


def test_id_reused_before_this_fix_still_rejects_old_token(client, auth):
    """이 고침 전에 지워져 retired 표에 없는 id가 다시 쓰여도, 옛 토큰은 새 계정 행보다 먼저 나왔으니 막힌다."""
    b_id = invite(client, auth, B)
    b_token = old_token(b_id)  # B가 전에 받아 둔 토큰
    with client.app.state.db.open() as s:  # 고침 전처럼 retired 표를 거치지 않고 지운다(대량 delete는 mapper 이벤트가 안 돈다)
        s.execute(delete(User).where(User.id == b_id))
        s.commit()
    c_id = invite(client, auth, C)
    assert c_id == b_id  # SQLite가 같은 id를 다시 줬다
    assert me_status(client, b_token) == 401
    assert connect_rejected(client, {"token": b_token}) == 4401
    assert me_status(client, login(client, C)["token"]) == 200


def test_signed_in_family_keeps_session(client, auth):
    """지금 로그인한 가족의 토큰(계정 행보다 뒤에 나옴)은 그대로 통한다 — 다시 로그인하지 않는다."""
    invite(client, auth, B)
    b = login(client, B)
    assert me_status(client, auth["token"]) == 200
    assert me_status(client, b["token"]) == 200


def test_tf_access_of_removed_member_is_dropped(client, auth):
    b_id = invite(client, auth, B)
    with client.app.state.db.open() as s:
        tf.set_instances(s, b_id, {"moonlet"})
    remove(client, auth, b_id)
    c_id = invite(client, auth, C)
    with client.app.state.db.open() as s:
        assert [r for r in s.scalars(select(Record).where(Record.collection == tf.ACCESS_COLLECTION))] == []
        assert tf.users_for_instance(s, "moonlet") == {auth["user_id"]}
        assert tf.access_record(s, c_id) is None


@pytest.mark.parametrize("seconds_ago", [60, 3600])
def test_token_older_than_account_is_rejected(client, auth, seconds_ago):
    invite(client, auth, B)
    b = login(client, B)
    assert me_status(client, old_token(b["user_id"], seconds_ago)) == 401
