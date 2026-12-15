"""주식 PR-1(LEADER-1081, AR-56 13절 중 키·격리·토큰·삭제). 가짜 토스 서버로만 돈다 — 진짜 토스·키 파일에 닿지 않는다."""

import base64
import json
import logging
import sqlite3
import threading
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from urllib.parse import parse_qs

import httpx
import pytest
import sentry_sdk
from sqlalchemy import func, select, update
from test_crash_report import sent  # noqa: F401
from test_messaging import auth, client, push  # noqa: F401
from test_user_id_reuse import invite, remove
from test_ws_lifetime import login

import moonlet_server.stock as stock_pkg
from moonlet_server import crash_report
from moonlet_server.catalog import FEATURE_KEYS
from moonlet_server.config import Settings
from moonlet_server.nova_packs import PACKS
from moonlet_server.stock import StockError, StockService, calc, errors, import_owner
from moonlet_server.stock.crypto import load_kek, seal, unseal
from moonlet_server.stock.models import StockCredential, StockListing
from moonlet_server.stock.tokens import MAX_ISSUES, Tokens
from moonlet_server.ui.chat_ui import CHAT_UI_ACTIONS, NAVIGATE_ROUTES

KEK = base64.urlsafe_b64encode(bytes(range(32))).decode()
OTHER_KEK = base64.urlsafe_b64encode(bytes(range(1, 33))).decode()
ID = "tsck_live_FAKE-client-id-7Q"
SECRET = "s_FAKE-secret-do-not-leak-9z8y"
ID2 = "tsck_live_FAKE-client-two-3X"
SECRET2 = "s_FAKE-secret-two-5k4j"
ACCOUNT_NO = "98765432109"
B = "b@example.com"
PKG = Path(stock_pkg.__file__).parent


class FakeToss:
    """client 하나에 유효한 토큰 하나 — 새로 받으면 앞 토큰이 끊긴다(문서·DV-1787 실측과 같음)."""

    def __init__(self):
        self.keys = {ID: SECRET, ID2: SECRET2}
        self.accounts = {ID: [{"accountNo": ACCOUNT_NO, "accountSeq": 7, "accountType": "BROKERAGE"}],
                         ID2: [{"accountNo": "11112222333", "accountSeq": 9, "accountType": "BROKERAGE"}]}
        self.valid: dict[str, str] = {}  # 토큰 → client_id
        self.issued: list[str] = []
        self.seen: list[httpx.Request] = []
        self.override: dict[str, object] = {}  # 경로 → Response 또는 함수
        self.lock = threading.Lock()
        self.n = 0

    @property
    def transport(self):
        return httpx.MockTransport(self.handle)

    def gets(self, path="/api/"):
        return [r for r in self.seen if r.url.path.startswith(path)]

    def revoke(self):
        self.valid.clear()

    def handle(self, request: httpx.Request) -> httpx.Response:
        with self.lock:
            self.seen.append(request)
            path = request.url.path
            if path in self.override:
                o = self.override[path]
                return o(request) if callable(o) else o
            if path == "/oauth2/token":
                form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
                cid = form.get("client_id")
                if self.keys.get(cid) != form.get("client_secret"):
                    return httpx.Response(401, json={"error": "invalid_client", "error_description": f"bad {cid}"})
                self.n += 1
                token = f"FAKE-token-{self.n}-{cid[-2:]}"
                self.valid = {t: c for t, c in self.valid.items() if c != cid} | {token: cid}
                self.issued.append(token)
                return httpx.Response(200, json={"access_token": token, "token_type": "Bearer", "expires_in": 86399})
            cid = self.valid.get(request.headers.get("authorization", "").removeprefix("Bearer "))
            if cid is None:
                return httpx.Response(401, json={"error": {"code": "token-revoked", "message": "x"}})
            if path == "/api/v1/accounts":
                return httpx.Response(200, json={"result": self.accounts[cid]})
            seq = request.headers.get("x-tossinvest-account")
            return httpx.Response(200, json={"result": {"client": cid, "account": seq, "items": None}})


@pytest.fixture
def toss():
    return FakeToss()


@pytest.fixture
def make(client, toss):  # noqa: F811
    """도는 앱의 DB에 가짜 토스를 끼운 StockService(앱의 것도 바꾼다)."""
    made = []

    def build(kek=KEK, **kw):
        settings = client.app.state.settings.model_copy(update={"stock_key": kek})
        service = StockService(settings, client.app.state.db, toss.transport, **kw)
        client.app.state.stock = service
        made.append(service)
        return service

    yield build
    for s in made:
        s.close()


@pytest.fixture
def svc(make):
    return make()


@pytest.fixture
def me(auth):  # noqa: F811
    return auth["user_id"]


def code(fn, *a, **kw) -> str:
    with pytest.raises(StockError) as e:
        fn(*a, **kw)
    return e.value.code


def rows(client, model=StockCredential):  # noqa: F811
    with client.app.state.db.open() as s:
        return s.scalars(select(model)).all()


# ---- 키 ----


def test_register_stores_only_ciphertext(client, svc, toss, me, tmp_path):  # noqa: F811
    r = svc.register(me, f" {ID} ", f"{SECRET}\n")
    assert r.saved and [a.seq for a in r.accounts] == [7]
    [row] = rows(client)
    assert (row.user_id, row.account_seq) == (me, 7)
    assert svc.registered_at(me) is not None
    raw = b"".join(p.read_bytes() for p in tmp_path.glob("test.db*"))
    for secret in (ID, SECRET, ACCOUNT_NO, toss.issued[0]):
        assert secret.encode() not in raw
    # 계좌번호·키는 repr에도 없다
    shown = repr(r) + repr(svc._credential(me)) + repr(svc.__dict__) + repr(client.app.state.settings)
    for secret in (ID, SECRET, ACCOUNT_NO, ACCOUNT_NO[-4:], KEK):
        assert secret not in shown


def test_ciphertext_does_not_open_elsewhere(client, svc, me, auth):  # noqa: F811
    b = invite(client, auth, B)
    svc.register(me, ID, SECRET)
    svc.register(b, ID2, SECRET2)
    [mine] = [r for r in rows(client) if r.user_id == me]
    with client.app.state.db.open() as s:  # 내 암호문을 B의 행으로 통째로 옮긴다
        s.execute(update(StockCredential).where(StockCredential.user_id == b)
                  .values(nonce=mine.nonce, ct=mine.ct, kek_id=mine.kek_id, ver=mine.ver))
        s.commit()
    assert code(svc.holdings, b) == "unseal"
    with client.app.state.db.open() as s:  # ver만 바꿔도 안 풀린다
        s.execute(update(StockCredential).where(StockCredential.user_id == me).values(ver=mine.ver + 1))
        s.commit()
    assert code(svc.holdings, me) == "unseal"


def test_tampered_ciphertext_and_other_key():
    kek = load_kek(KEK)
    nonce, ct = seal(kek, 1, 5, ID, SECRET)
    assert unseal(kek, 1, 5, kek.id, nonce, ct) == (ID, SECRET)
    assert code(unseal, kek, 1, 5, kek.id, nonce, ct[:-1] + bytes([ct[-1] ^ 1])) == "unseal"
    assert code(unseal, load_kek(OTHER_KEK), 1, 5, kek.id, nonce, ct) == "kek_changed"
    assert seal(kek, 1, 5, ID, SECRET)[0] != nonce


@pytest.mark.parametrize("bad", ["", "short", KEK[:-4], KEK + "AAAA", "한글" * 20, "!" * 44])
def test_without_key_everything_is_refused(make, toss, me, bad):
    make().register(me, ID, SECRET)
    toss.seen.clear()
    svc = make(kek=bad)
    for fn, a in ((svc.register, (me, ID, SECRET)), (svc.holdings, (me,)), (svc.accounts, (me,)), (svc.search, (me, "삼성"))):
        assert code(fn, *a) == "no_kek"
    assert toss.seen == []


def test_changed_kek_asks_to_register_again(make, toss, me):
    make().register(me, ID, SECRET)
    toss.seen.clear()
    svc = make(kek=OTHER_KEK)
    assert code(svc.holdings, me) == "kek_changed" and toss.seen == []
    assert svc.register(me, ID, SECRET).saved
    assert svc.holdings(me)["account"] == "7"


def test_failed_check_keeps_old_key(client, svc, toss, me):  # noqa: F811
    assert code(svc.register, me, ID, "s_wrong") == "invalid_client"
    assert rows(client) == []
    svc.register(me, ID, SECRET)
    [before] = rows(client)
    toss.accounts[ID2] = []
    assert code(svc.register, me, ID2, SECRET2) == "no_account"
    [after] = rows(client)
    assert (after.ver, after.ct) == (before.ver, before.ct)
    assert svc.holdings(me)["client"] == ID


def test_accounts_call_failure_is_not_saved(client, svc, toss, me):  # noqa: F811
    toss.override["/api/v1/accounts"] = httpx.Response(500, text="oops")
    assert code(svc.register, me, ID, SECRET) == "unknown"
    assert rows(client) == []


@pytest.mark.parametrize("pair", [("", SECRET), (ID, "  "), ("a b", SECRET), (ID, "x\ny"), (ID, "한글"), ("x" * 513, SECRET)])
def test_bad_input_never_leaves(svc, toss, me, pair):
    assert code(svc.register, me, *pair) == "bad_key" and toss.seen == []


def test_several_accounts_must_be_chosen(client, svc, toss, me):  # noqa: F811
    toss.accounts[ID].append({"accountNo": "55556666777", "accountSeq": 8, "accountType": "BROKERAGE"})
    r = svc.register(me, ID, SECRET)
    assert not r.saved and [(a.seq, a.tail) for a in r.accounts] == [(7, "2109"), (8, "6777")] and rows(client) == []
    assert code(svc.register, me, ID, SECRET, 999) == "account_gone" and rows(client) == []
    assert svc.register(me, ID, SECRET, 8).saved
    assert svc.holdings(me)["account"] == "8"


def test_replace_raises_ver_and_uses_new_key(client, svc, me):  # noqa: F811
    svc.register(me, ID, SECRET)
    v1 = rows(client)[0].ver
    svc.register(me, ID2, SECRET2)
    [row] = rows(client)
    assert row.ver > v1
    out = svc.holdings(me)
    assert (out["client"], out["account"], out["items"]) == (ID2, "9", [])


def test_remove(client, svc, toss, me):  # noqa: F811
    svc.register(me, ID, SECRET)
    ver = rows(client)[0].ver
    assert svc.remove(me) is True and svc.remove(me) is False
    assert rows(client) == [] and me not in svc._tokens._entries
    toss.seen.clear()
    assert code(svc.holdings, me) == "not_registered" and toss.seen == []
    svc.register(me, ID, SECRET)  # 지우고 다시 등록해도 ver가 뒤로 가지 않는다
    assert rows(client)[0].ver >= ver


SYMBOL = "LEAKME"
SECRETS = (ID, SECRET, ACCOUNT_NO, "FAKE-token-", SYMBOL, KEK)


def _echo(request):  # 나쁜 서버: 받은 것을 오류 글·코드에 되돌려 준다
    return httpx.Response(400, json={"error": {"code": SECRET, "message": f"{request.headers} {request.url} {request.content!r}"}})


def _timeout(request):
    raise httpx.ReadTimeout(f"timeout {request.url} {request.headers} {request.content!r}", request=request)


@pytest.mark.parametrize("answer", [_echo, _timeout, httpx.Response(200, text=f"<html>{SECRET}"), httpx.Response(302, headers={"location": "https://evil.example/"}),
                                    httpx.Response(403, json={"error": "access_denied", "error_description": ID})])
def test_errors_logs_and_sentry_hold_no_secret(svc, toss, me, caplog, sent, answer):  # noqa: F811
    crash_report.init_sentry(Settings(_env_file=None, sentry_dsn="https://public@o0.ingest.us.sentry.io/0", sentry_environment="dev"))
    caplog.set_level(logging.DEBUG, logger="moonlet_server")
    svc.register(me, ID, SECRET)
    toss.revoke()
    texts = []
    for path in ("/oauth2/token", "/api/v1/prices"):
        toss.override = {path: answer}
        svc._tokens.forget(me)
        try:
            svc.prices(me, [SYMBOL])
        except StockError as e:
            sentry_sdk.capture_exception()
            logging.getLogger("moonlet_server.test").error("주식 오류", exc_info=True)
            texts.append(f"{e} {e!r} {e.args} {e.code} {e.message}")
    assert len(texts) == 2 and len(sent) >= 2
    everything = "\n".join(texts) + caplog.text + json.dumps(sent, ensure_ascii=False, default=str)
    for secret in SECRETS:
        assert secret not in everything, secret
    assert not any("evil" in str(r.url) for r in toss.seen)


# ---- 격리 ----


def test_no_key_never_falls_back(svc, toss, me, monkeypatch, tmp_path):
    (tmp_path / ".toss-invest.env").write_text(f"TOSSCTL_OPENAPI_KEY={ID}\nTOSSCTL_OPENAPI_SECRET={SECRET}\n")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("TOSSCTL_OPENAPI_KEY", ID)
    monkeypatch.setenv("TOSSCTL_OPENAPI_SECRET", SECRET)
    monkeypatch.setenv("TOSSINVEST_ENV_FILE", str(tmp_path / ".toss-invest.env"))
    with pytest.raises(StockError) as e:
        svc.holdings(me)
    assert (e.value.code, e.value.message) == ("not_registered", errors.MSG_NOT_REGISTERED) and toss.seen == []


def test_people_never_share_key_account_or_token(client, svc, toss, me, auth):  # noqa: F811
    b = invite(client, auth, B)
    svc.register(me, ID, SECRET)
    svc.register(b, ID2, SECRET2)
    for _ in range(3):
        assert (svc.holdings(me)["client"], svc.holdings(me)["account"]) == (ID, "7")
        assert (svc.holdings(b)["client"], svc.holdings(b)["account"]) == (ID2, "9")
    assert len(toss.issued) == 2
    svc.remove(b)
    assert code(svc.holdings, b) == "not_registered" and svc.holdings(me)["client"] == ID


def test_folder_has_no_fallback_and_one_order_call():
    files = {p.name: p.read_text() for p in PKG.glob("*.py")}
    assert "import_owner.py" in files and len(files) > 5
    for name, text in files.items():
        if name != "import_owner.py":
            for word in ("os.environ", "getenv", "TOSSCTL_", ".toss-invest", "TOSSINVEST", "expanduser", "Path.home", "import_owner import"):
                assert word not in text, (name, word)
        for word in ("conditional-orders", "orderAmount", ".post(", ".put(", ".delete("):
            assert word not in text.replace("self._tokens.put(", ""), (name, word)
        # 가격 정정(집주인 승인 LEADER-1354 6번)은 토스 정정 한 곳에만 — AR-56의 처음 범위(매수·매도·취소)에 더한 것
        assert text.count("/modify") == (1 if name == "toss.py" else 0), name
        if name != "toss.py":
            for word in ('"POST"', "/cancel", "_order_post", "_toss.order(", "_toss.cancel(", "_toss.modify("):
                kept = text.replace("_toss.order(", "", 1).replace("_toss.cancel(", "", 1).replace("_toss.modify(", "", 1)
                assert word not in (kept if name == "service.py" else text), (name, word)
        assert text.count(".send_once(") == (1 if name == "orders.py" else 0), name  # 발송을 부르는 자리는 하나
    assert files["toss.py"].count('"POST"') == 2 and '_send("POST", _TOKEN_PATH' in files["toss.py"]


def test_only_get_queries_are_sent(svc, toss, me):
    svc.register(me, ID, SECRET)
    everything(svc, me)
    assert {r.url.path for r in toss.seen if r.method != "GET"} == {"/oauth2/token"}
    assert {r.url.host for r in toss.seen} == {"openapi.tossinvest.com"}


def test_menu_nova_and_chat_reach_stock_only_by_the_draft_path():
    """경계(LEADER-1141이 AR-56 '노바 팩을 만들지 않는다'를 바꿈): 노바는 주식 팩 하나, 대화 링크는 확인·종목 화면 둘, 서버 동작(call)은 없다.
    로컬 창구의 주식 길은 /stock/{op} 하나이고 확인·발송을 부르지 않는다(자세한 것은 test_stock_nova)."""
    assert [k for k in FEATURE_KEYS if "stock" in k] == ["stock"]
    assert [x for x in PACKS if "stock" in x] == ["stock"]
    assert not [x for x in CHAT_UI_ACTIONS if "stock" in x]
    assert [x for x in NAVIGATE_ROUTES if "stock" in x] == ["stock/confirm", "stock/item", "stock/mandate"]  # 위임장 화면(UX-334 2단계)
    local = (PKG.parent / "rc_local.py").read_text()
    assert local.count('@app.post("/stock/') == 1 and "confirm" not in local and "send_once" not in local


def test_client_ignores_proxy_and_redirects(svc):
    assert svc._toss._client.trust_env is False and svc._toss._client.follow_redirects is False


# ---- 토큰 ----


def test_register_token_is_reused(svc, toss, me):
    svc.register(me, ID, SECRET)
    svc.holdings(me)
    svc.accounts(me)
    assert len(toss.issued) == 1


def test_revoked_query_renews_once(svc, toss, me):
    svc.register(me, ID, SECRET)
    toss.revoke()  # 맥의 다른 도구가 새 토큰을 받았다
    toss.seen.clear()
    assert svc.holdings(me)["client"] == ID
    assert [r.url.path for r in toss.seen] == ["/api/v1/holdings", "/oauth2/token", "/api/v1/holdings"]


def test_second_401_stops(svc, toss, me):
    svc.register(me, ID, SECRET)
    toss.override["/api/v1/holdings"] = httpx.Response(401, json={"error": {"code": "token-revoked"}})
    toss.seen.clear()
    with pytest.raises(StockError) as e:
        svc.holdings(me)
    assert e.value.message == errors.MSG_BAD_KEY
    assert len(toss.gets("/api/v1/holdings")) == 2 and len(toss.issued) == 2


@pytest.mark.parametrize("body", [{"error": {"code": "invalid-token"}}, {"code": "invalid-token"}, {"error": "x9"}, [], "x"])
def test_other_401_is_not_repeated_but_next_call_gets_new_token(svc, toss, me, body):
    svc.register(me, ID, SECRET)
    toss.override["/api/v1/holdings"] = httpx.Response(401, json=body)
    toss.seen.clear()
    with pytest.raises(StockError):
        svc.holdings(me)
    assert [r.url.path for r in toss.seen] == ["/api/v1/holdings"]
    toss.override.clear()
    assert svc.holdings(me)["client"] == ID and len(toss.issued) == 2


def test_many_threads_share_one_new_token(svc, toss, me):
    svc.register(me, ID, SECRET)
    toss.revoke()
    out, barrier = [], threading.Barrier(12)

    def go():
        barrier.wait()
        out.append(svc.holdings(me)["client"])

    threads = [threading.Thread(target=go) for _ in range(12)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert out == [ID] * 12 and len(toss.issued) == 2  # 등록 1 + 끊긴 뒤 1


def test_issue_limit_per_minute(make, toss, me):
    now = [1000.0]
    svc = make(tokens=Tokens(clock=lambda: now[0]))
    svc.register(me, ID, SECRET)
    for _ in range(MAX_ISSUES - 1):
        toss.revoke()
        svc.holdings(me)
    toss.revoke()
    assert code(svc.holdings, me) == "token_limit" and len(toss.issued) == MAX_ISSUES
    assert code(svc.register, me, ID, SECRET) == "token_limit"  # 등록 되풀이도 센다
    now[0] += 61
    assert svc.holdings(me)["client"] == ID


def test_expiring_token_is_renewed(make, toss, me):
    now = [1000.0]
    svc = make(tokens=Tokens(clock=lambda: now[0]))
    svc.register(me, ID, SECRET)
    now[0] += 86399 - 61
    svc.holdings(me)
    assert len(toss.issued) == 1
    now[0] += 2
    svc.holdings(me)
    assert len(toss.issued) == 2


def test_key_removed_while_issuing_leaves_no_token(client, svc, toss, me):  # noqa: F811
    svc.register(me, ID, SECRET)
    svc.forget(me)

    def slow(request):
        svc.remove(me)
        return httpx.Response(200, json={"access_token": "FAKE-token-late", "expires_in": 86399})

    toss.override["/oauth2/token"] = slow
    assert code(svc.holdings, me) == "key_changed"
    assert all(e.token is None for e in svc._tokens._entries.values())


@pytest.mark.parametrize("status,body,want", [
    (401, {"error": "invalid_client"}, errors.MSG_BAD_KEY),
    (400, {"error": "invalid_request"}, errors.MSG_BAD_KEY),
    (403, {"error": "access_denied"}, errors.MSG_IP),
    (429, {"error": {"code": "rate-limit-exceeded"}}, errors.MSG_RATE),
    (503, None, errors.MSG_UNAVAILABLE),
    (200, {"token_type": "Bearer"}, errors.MSG_UNAVAILABLE),
    (200, {"access_token": "a\r\nX: y", "expires_in": 1}, errors.MSG_UNAVAILABLE),
])
def test_token_errors(client, svc, toss, me, status, body, want):  # noqa: F811
    toss.override["/oauth2/token"] = httpx.Response(status, json=body)
    with pytest.raises(StockError) as e:
        svc.register(me, ID, SECRET)
    assert e.value.message == want and rows(client) == []


def test_order_codes_come_in_three_shapes():
    assert errors.toss_code({"error": "invalid_client"}) == "invalid_client"
    assert errors.toss_code({"error": {"code": "token-revoked"}}) == "token-revoked"
    assert errors.toss_code({"code": "account-header-required"}) == "account-header-required"
    assert {errors.toss_code(x) for x in ({}, None, [], {"error": {"code": ID}}, {"error": None})} == {"unknown"}


# ---- 삭제·정지 ----


def test_member_delete_clears_row_and_memory(client, svc, me, auth):  # noqa: F811
    b = invite(client, auth, B)
    svc.register(me, ID, SECRET)
    svc.register(b, ID2, SECRET2)
    svc.holdings(b)
    assert svc._tokens.known(b)
    remove(client, auth, b)
    assert [r.user_id for r in rows(client)] == [me] and not svc._tokens.known(b)
    assert code(svc.holdings, b) == "user" and code(svc.register, b, ID2, SECRET2) == "user"
    assert svc.holdings(me)["client"] == ID


def test_disable_keeps_ciphertext_and_drops_token(client, svc, toss, me, auth):  # noqa: F811
    b = invite(client, auth, B)
    login(client, B)
    svc.register(b, ID2, SECRET2)
    assert client.patch(f"/api/admin/members/{b}", json={"status": "disabled"}, headers=auth["headers"]).status_code == 200
    assert len(rows(client)) == 1 and not svc._tokens.known(b)
    toss.seen.clear()
    assert code(svc.holdings, b) == "user" and toss.seen == []
    assert client.patch(f"/api/admin/members/{b}", json={"status": "active"}, headers=auth["headers"]).status_code == 200
    assert svc.holdings(b)["client"] == ID2  # 다시 켜면 이어 쓴다


def test_member_deleted_during_check_is_not_saved(client, svc, toss, me, auth):  # noqa: F811
    b = invite(client, auth, B)

    def accounts(request):
        with client.app.state.db.open() as s:
            s.execute(StockCredential.__table__.metadata.tables["users"].delete().where(
                StockCredential.__table__.metadata.tables["users"].c.id == b))
            s.commit()
        return httpx.Response(200, json={"result": toss.accounts[ID]})

    toss.override["/api/v1/accounts"] = accounts
    assert code(svc.register, b, ID, SECRET) == "user"
    assert rows(client) == [] and b not in svc._tokens._entries


def test_new_tables_only(client, tmp_path):  # noqa: F811
    with sqlite3.connect(tmp_path / "test.db") as db:
        names = {r[0] for r in db.execute("select name from sqlite_master where type='table'")}
    assert {"stock_credentials", "stock_listings", "stock_orders"} <= names and "stock_pins" not in names
    assert rows(client) == [] and rows(client, StockListing) == []


# ---- 조회 ----


def everything(svc, user_id):
    svc.accounts(user_id)
    svc.holdings(user_id)
    svc.buying_power(user_id, "KRW")
    svc.buying_power(user_id, "USD")
    svc.sellable_quantity(user_id, "0101N0")
    svc.prices(user_id, ["005930", "BRK.B"])
    svc.daily_candles(user_id, "AAPL", 500)
    svc.market_calendar(user_id, "KR")
    svc.market_calendar(user_id, "US", date(2026, 11, 24))
    svc.exchange_rate(user_id)
    svc.stocks(user_id, ["005930"])
    svc.orders(user_id, "OPEN", "005930", cursor="c")
    svc.orders(user_id, "CLOSED", since=date(2026, 11, 1), until=date(2026, 11, 25), cursor="c", limit=999)


def test_query_paths_params_and_account_header(svc, toss, me):
    svc.register(me, ID, SECRET)
    toss.seen.clear()
    everything(svc, me)
    got = [(r.url.path.removeprefix("/api/v1/"), dict(r.url.params), r.headers.get("x-tossinvest-account")) for r in toss.seen]
    assert got == [
        ("accounts", {}, None),
        ("holdings", {}, "7"),
        ("buying-power", {"currency": "KRW"}, "7"),
        ("buying-power", {"currency": "USD"}, "7"),
        ("sellable-quantity", {"symbol": "0101N0"}, "7"),
        ("prices", {"symbols": "005930,BRK.B"}, None),
        ("candles", {"symbol": "AAPL", "interval": "1d", "count": "200"}, None),
        ("market-calendar/KR", {}, None),
        ("market-calendar/US", {"date": "2026-11-24"}, None),
        ("exchange-rate", {"baseCurrency": "USD", "quoteCurrency": "KRW"}, None),
        ("stocks", {"symbols": "005930"}, None),
        ("orders", {"status": "OPEN", "symbol": "005930"}, "7"),
        ("orders", {"status": "CLOSED", "from": "2026-11-01", "to": "2026-11-25", "cursor": "c", "limit": "100"}, "7"),
    ]


def test_calendar_and_fx_are_kept_briefly(svc, toss, me):
    """issue #949: 장 운영 구간·지금 환율은 홈마다 새로 부르다 429가 잦았다 — 짧게 들어 두 번째는 토스에 안 간다."""
    svc.register(me, ID, SECRET)
    toss.seen.clear()
    for _ in range(2):
        svc.market_calendar(me, "KR")
        svc.market_calendar(me, "US", date(2026, 11, 24))
        svc.exchange_rate(me)
    svc.market_calendar(me, "US", date(2026, 11, 25))  # 다른 날은 따로
    got = [r.url.path.removeprefix("/api/v1/") for r in toss.seen]
    assert got == ["market-calendar/KR", "market-calendar/US", "exchange-rate", "market-calendar/US"]
    svc._memo.clear()
    svc.exchange_rate(me)
    assert len(toss.seen) == 5


def test_day_ago_fx_is_kept_per_hour(svc, toss, me):
    """issue #1020: 하루 전 환율은 분 단위 키라 1분마다 토스를 다시 불렀다 — 정시로 내려 같은 시간 안에는 한 번만 부른다."""
    svc.register(me, ID, SECRET)
    toss.seen.clear()
    base = datetime(2026, 12, 10, 3, 0, tzinfo=UTC)
    for minute in (1, 17, 42, 59):
        svc.exchange_rate(me, base + timedelta(minutes=minute, seconds=13))
    svc.exchange_rate(me, base + timedelta(hours=1, minutes=2))  # 다음 시간은 따로
    got = [dict(r.url.params).get("dateTime") for r in toss.seen if r.url.path.endswith("/exchange-rate")]
    assert got == ["2026-12-10T03:00:00Z", "2026-12-10T04:00:00Z"]


def test_bad_query_input_never_leaves(svc, toss, me):
    svc.register(me, ID, SECRET)
    toss.seen.clear()
    for fn, a in ((svc.prices, ([],)), (svc.prices, (["A,B"],)), (svc.prices, (["../x"],)), (svc.prices, (["A"] * 201,)),
                  (svc.buying_power, ("EUR",)), (svc.sellable_quantity, ("",)), (svc.market_calendar, ("JP",)),
                  (svc.market_calendar, ("US",)), (svc.orders, ("ALL",))):
        assert code(fn, me, *a) in ("bad_symbol", "bad_input")
    assert toss.seen == []


@pytest.mark.parametrize("body", [{"result": None}, {"result": []}, [], "x"])
def test_odd_holdings_answer(svc, toss, me, body):
    svc.register(me, ID, SECRET)
    toss.override["/api/v1/holdings"] = httpx.Response(200, json=body)
    assert svc.holdings(me) == {"items": []}


def test_calc():
    h = {"totalPurchaseAmount": {"krw": "6500000", "usd": "0"}, "profitLoss": {"amount": {"krw": "650000", "usd": "1"}}}
    assert calc.profit_rate(h, "KRW") == Decimal("0.1")
    assert calc.profit_rate(h, "USD") is None and calc.profit_rate({}, "KRW") is None
    candles = [{"timestamp": "2026-11-25T00:00:00+09:00", "closePrice": "100"}, {"timestamp": "2026-11-24T00:00:00+09:00", "closePrice": "90"},
               {"timestamp": "2026-11-23T00:00:00+09:00", "closePrice": "80"}]
    assert calc.previous_close(candles, date(2026, 11, 25)) == 90  # 첫 봉이 오늘
    assert calc.previous_close(candles, date(2026, 11, 26)) == 100  # 첫 봉이 어제
    assert calc.previous_close([], date(2026, 11, 25)) is None
    assert calc.unfilled({"quantity": "10", "execution": {"filledQuantity": "3.5"}}) == Decimal("6.5")
    assert calc.unfilled({"quantity": "10"}) is None and calc.dec("NaN") is None


# ---- 종목 목록 ----


def listings(toss):
    data = {"KOSPI": [{"symbol": "005930", "name": "삼성전자", "securityType": "STOCK"}, {"symbol": "0101N0", "name": "삼성 어떤 ETF", "securityType": "ETF"}],
            "NASDAQ": [{"symbol": "AAPL", "name": "애플", "securityType": "STOCK"}, {"symbol": "bad,one", "name": "x"}, {"symbol": "NONAME"}]}
    toss.override["/api/v1/stocks/all"] = lambda r: httpx.Response(200, json={"result": data.get(r.url.params["market"], [])})
    return data


def test_listing_once_a_day_and_search(client, make, toss, me, monkeypatch):  # noqa: F811
    clock = [datetime(2026, 11, 25, 3)]  # UTC. 한국은 12시
    monkeypatch.setattr(stock_pkg.service, "_now", lambda: clock[0])
    pauses = []
    svc = make(sleep=pauses.append)
    listings(toss)
    assert code(svc.refresh_listings, me) == "not_registered" and toss.seen == []
    svc.register(me, ID, SECRET)
    assert svc.refresh_listings(me) == 2 and len(pauses) == 6  # 일곱 시장을 묻고 줄이 온 둘만 바꿨다
    assert {r.symbol for r in rows(client, StockListing)} == {"005930", "0101N0", "AAPL"}
    assert [x["symbol"] for x in svc.search(me, "삼성")] == ["005930", "0101N0"]
    assert [x["symbol"] for x in svc.search(me, "aapl")] == ["AAPL"]
    assert svc.search(me, "%") == [] and svc.search(me, "  ") == []
    toss.seen.clear()
    clock[0] = datetime(2026, 11, 25, 14, 59)  # 같은 한국 날짜 — 빈 응답을 준 시장(#881)도 다시 묻지 않는다
    assert svc.refresh_listings(me) == 0 and toss.seen == []
    clock[0] = datetime(2026, 11, 25, 15)  # 한국은 다음 날 — 모두 다시 묻는다
    toss.override["/api/v1/stocks/all"] = httpx.Response(200, json={"result": []})
    assert svc.refresh_listings(me) == 0
    assert len(toss.gets("/api/v1/stocks/all")) == 7 and len(rows(client, StockListing)) == 3  # 빈 응답으로 지우지 않는다
    toss.seen.clear()
    assert svc.refresh_listings(me) == 0 and toss.seen == []  # 앞 목록이 있는 시장의 빈 응답도 그날은 끝이다


def test_listing_keeps_what_it_got(client, make, toss, me):  # noqa: F811
    svc = make(sleep=lambda _: None)
    data = listings(toss)

    def limited(r):
        market = r.url.params["market"]
        return httpx.Response(429, json={"error": {"code": "rate-limit-exceeded"}}) if market == "NASDAQ" else httpx.Response(
            200, json={"result": data.get(market, [])})

    toss.override["/api/v1/stocks/all"] = limited
    svc.register(me, ID, SECRET)
    assert code(svc.refresh_listings, me) == "rate-limit-exceeded"
    with client.app.state.db.open() as s:
        assert s.scalar(select(func.count()).select_from(StockListing)) == 2


# ---- 집주인 등록 명령 ----


def key_file(tmp_path, text=f"# 메모\nTOSSCTL_OPENAPI_KEY={ID}\nTOSSCTL_OPENAPI_SECRET = {SECRET}\nOTHER=1\n"):
    p = tmp_path / "fake-keys.env"
    p.write_text(text)
    return p


def run_import(client, toss, path, kek=KEK):  # noqa: F811
    return import_owner.run(client.app.state.settings.model_copy(update={"stock_key": kek}), path, toss.transport)


def test_import_owner_registers_once_and_prints_no_value(client, svc, toss, me, tmp_path, capsys, caplog):  # noqa: F811
    path = key_file(tmp_path)
    before = path.read_bytes()
    assert run_import(client, toss, path) == 0
    assert capsys.readouterr().out == "등록됨: 계좌 1개\n"
    assert path.read_bytes() == before
    [row] = rows(client)
    assert row.user_id == me and svc.holdings(me)["client"] == ID
    toss.seen.clear()
    assert run_import(client, toss, path) == 0  # 이미 있으면 아무것도 하지 않는다
    out = capsys.readouterr()
    assert out.out == "이미 등록되어 있어 아무것도 하지 않음\n" and toss.seen == []
    assert rows(client)[0].ver == row.ver
    for secret in SECRETS:
        assert secret not in out.out + out.err + caplog.text


@pytest.mark.parametrize("text,kek,want", [
    ("TOSSCTL_OPENAPI_KEY=x\n", KEK, "키 파일에서 두 값을 읽지 못함"),
    (f"TOSSCTL_OPENAPI_KEY={ID}\nTOSSCTL_OPENAPI_SECRET=s_wrong\n", KEK, "invalid_client (HTTP 401)"),
    (f"TOSSCTL_OPENAPI_KEY={ID}\nTOSSCTL_OPENAPI_SECRET={SECRET}\n", "", "no_kek (HTTP None)"),
])
def test_import_owner_failures(client, toss, me, tmp_path, capsys, text, kek, want):  # noqa: F811
    assert run_import(client, toss, key_file(tmp_path, text), kek) == 1
    out = capsys.readouterr()
    assert out.out == f"실패: {want}\n" and out.err == "" and rows(client) == []


def test_import_owner_stops_at_several_accounts(client, toss, me, tmp_path, capsys):  # noqa: F811
    toss.accounts[ID].append({"accountNo": "55556666777", "accountSeq": 8, "accountType": "BROKERAGE"})
    assert run_import(client, toss, key_file(tmp_path)) == 2
    assert capsys.readouterr().out == "저장 안 함: 계좌가 2개라 골라야 함\n" and rows(client) == []


def test_import_owner_missing_file(client, toss, me, tmp_path, capsys):  # noqa: F811
    assert run_import(client, toss, tmp_path / "none") == 1


def test_privacy_mentions_stock_key(client):  # noqa: F811
    page = client.get("/privacy").text
    for words in ("토스증권 키는 암호화해", "종목·매수/매도/취소·수량·가격(금액)·시각·결과와 주문을 적은 기기의 종류(PC·웹·휴대폰)를 집주인의 서버에 저장",
                  "모델 이름·앱 설치 번호·공개 열쇠와 확인값·등록 시각·마지막 사용 시각", "지문은 서버에 오지 않습니다"):
        assert words in page
