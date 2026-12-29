"""소설 메뉴(집주인 지시 LEADER-1507): 폴더를 작품별로 묶기, 읽던 자리, 집주인만. 제목·본문은 모두 지어낸 글이다."""

import logging
import os
import unicodedata
from pathlib import Path

import pytest

from moonlet_server.novel import store
from moonlet_server.ui.nodes import COMMAND_TYPES, NODE_TYPES

from novel_fixtures import BAKERY, LIGHTHOUSE, POST, write_work
from test_api import OWNER, client, login  # noqa: F401  (fixture 재사용)
from test_ui import walk

UI = {"X-Moonlet-UI": "46"}


@pytest.fixture
def root(client):
    path = Path(client.app.state.settings.novel_dir)
    path.mkdir(parents=True)
    return path


@pytest.fixture
def owner(client):
    return login(client, OWNER)


def show(client, who, route, ui=UI, **params):
    return client.post("/api/ui/screen", json={"route": route, "params": params}, headers=who | ui)


def texts(page):
    return [n["text"] for n in walk(page["body"]) if n.get("type") == "text"]


def buttons(page):
    return [(n["label"], n["action"]["route"], n["action"]["params"]) for n in walk(page["body"]) if n.get("type") == "button"]


def groups(page):
    return [n for n in walk(page["body"]) if n.get("type") == "disclosure"]


def place(client, who, wid, n, pos, length=1000, done=(), snip=""):
    return client.put(f"/api/novel/{wid}/place", json={"n": n, "pos": pos, "len": length, "snip": snip, "done": list(done)}, headers=who)


def test_menu_only_for_owner_apps_with_the_reader(client, owner):
    def menu(who, ui):
        return {m["key"]: m for m in client.get("/api/me", headers=who | {"X-Moonlet-UI": ui}).json()["menus"]}

    new = menu(owner, "46")
    assert (new["novel"]["title"], new["novel"]["group"], new["novel"]["icon"]) == ("소설", "media", "auto_stories")
    order = list(new)
    assert order.index("novel") == order.index("studio") - 1  # 미디어 묶음 첫 줄(집주인 결정 UP-466)
    assert next(k for k, m in new.items() if m["group"] == "media") == "novel"
    assert "novel" not in menu(owner, "45")
    client.post("/api/admin/members", json={"email": "kid@example.com", "role_key": "captain"}, headers=owner)
    assert "novel" not in menu(login(client, "kid@example.com"), "46")


def test_works_are_grouped_and_other_files_left_out(client, owner, root):
    write_work(root, POST, 12)
    write_work(root, LIGHTHOUSE, 200)
    (root / "빈 작품").mkdir()
    (root / "메모만").mkdir()
    (root / "메모만" / "인물.txt").write_text("메모")
    (root / "따로 있는 파일.txt").write_text("메모")
    (root / POST / "전체.txt").write_text("모두 이은 글")
    (root / POST / "설정.md").write_text("설정")
    for sub in ("압축", "내보내기"):
        (root / POST / sub).mkdir()
        (root / POST / sub / "013화 사본.txt").write_text("사본")
    page = show(client, owner, "novel").json()
    assert page["title"] == "소설" and page["bg"] == "bg_grouped"
    assert [t for t in texts(page) if t in (POST, LIGHTHOUSE)] == [LIGHTHOUSE, POST]  # 안 읽은 작품은 새 화가 최근에 나온 순
    assert "12화까지 · 아직 안 읽음" in texts(page) and "200화까지 · 아직 안 읽음" in texts(page)
    assert {b[0] for b in buttons(page)} == {"처음부터 읽기"} and len(buttons(page)) == 2
    assert [n for n in walk(page["body"]) if n.get("type") == "grid"]


def test_no_work_shows_empty_state(client, owner):
    page = show(client, owner, "novel").json()
    assert page["body"][0]["text"] == "아직 쓴 소설이 없어요"


def test_names_from_mac_folders_match_in_nfc(client, owner, root):
    """맥 폴더 이름은 자모가 풀린 꼴(NFD)로 올 수 있다 — 화 파일도 작품 해시도 같게 본다."""
    folder = root / unicodedata.normalize("NFD", POST)
    folder.mkdir()
    (folder / unicodedata.normalize("NFD", "001화 첫눈.txt")).write_text("글")
    work = store.find(str(root), store.work_id(POST))
    assert (work.title, [e.label for e in work.episodes]) == (POST, ["1화 첫눈"])


def test_same_number_twice_uses_the_later_file(client, root):
    wid = write_work(root, POST, 3)
    (root / POST / "002화 고친 제목.txt").write_text("새 글")
    work = store.find(str(root), wid)
    assert [e.title for e in work.episodes] == ["첫눈", "고친 제목", "꺼진 등불"]


def test_list_follows_where_the_owner_is(client, owner, root):
    wid = write_work(root, LIGHTHOUSE, 70)
    write_work(root, POST, 12, at=1_799_000_000)
    assert place(client, owner, wid, 23, 410, done=range(1, 23)).json() == {"ok": True}
    page = show(client, owner, "novel").json()
    assert texts(page)[:2] == [LIGHTHOUSE, "70화까지 · 23화 41% 읽는 중"]  # 읽은 작품이 먼저
    assert buttons(page)[0] == ("이어 읽기 · 23화", "novel/read", {"work": wid})
    assert next(n for n in walk(page["body"]) if n.get("type") == "card")["click"]["route"] == "novel/work"

    place(client, owner, wid, 70, 1000, done=range(23, 71))
    page = show(client, owner, "novel").json()
    assert "70화까지 다 읽음" in texts(page) and buttons(page)[0][:2] == ("화 목록", "novel/work")
    assert buttons(show(client, owner, "novel/work", work=wid).json()) == []

    write_work(root, LIGHTHOUSE, 71, first=71)  # 새 화 — 앱도 서버도 그대로인데 바로 보인다
    page = show(client, owner, "novel").json()
    assert "71화까지 · 새 화 1개" in texts(page) and buttons(page)[0] == ("이어 읽기 · 71화", "novel/read", {"work": wid})
    assert client.get(f"/api/novel/{wid}", headers=owner).json()["place"] == {"n": 71, "pos": 0, "snip": "", "len": 0}


def test_episode_list_folds_by_ten(client, owner, root):
    wid = write_work(root, LIGHTHOUSE, 200)
    place(client, owner, wid, 23, 410, done=range(1, 23))
    page = show(client, owner, "novel/work", work=wid).json()
    assert page["title"] == LIGHTHOUSE
    assert buttons(page) == [("이어 읽기 · 23화 41%", "novel/read", {"work": wid})]
    found = groups(page)
    assert len(found) == 20 and [g["title"] for g in found][:3] == ["1~10화", "11~20화", "21~30화"]
    assert [g["title"] for g in found if g.get("open")] == ["21~30화"]
    side = [[t["text"] for t in g["head"]["children"]][1:] for g in found]
    assert side[:4] == [["다 읽음"], ["다 읽음"], ["읽는 중"], []]
    rows = found[2]["children"]
    assert rows[2]["headline"] == "23화 꺼진 등불" and rows[2]["color"] == "accent" and rows[2]["trailing"]["text"] == "41%"
    assert rows[1]["trailing"]["text"] == "✓ 읽음" and "trailing" not in rows[3] and "color" not in rows[3]
    assert rows[3]["action"]["params"] == {"work": wid, "n": "24"}

    # 읽고 돌아와 다음 묶음으로 넘어갔으면 그 묶음의 key가 바뀐다 — 앱은 open을 처음 그릴 때만 보기 때문
    place(client, owner, wid, 31, 0, done=range(23, 31))
    after = groups(show(client, owner, "novel/work", work=wid).json())
    assert [g["title"] for g in after if g.get("open")] == ["31~40화"]
    assert after[3]["key"] != found[3]["key"] and after[2]["key"] != found[2]["key"] and after[0]["key"] == found[0]["key"]


def test_episode_list_open_group_and_gaps(client, owner, root):
    wid = write_work(root, POST, 12)
    os.remove(root / POST / "003화 꺼진 등불.txt")
    page = show(client, owner, "novel/work", work=wid).json()
    assert [(g["title"], g.get("open")) for g in groups(page)] == [("1~10화", True), ("11~12화", None)]
    assert buttons(page)[0][0] == "처음부터 읽기" and len(groups(page)[0]["children"]) == 9  # 빠진 번호는 채우지 않는다
    place(client, owner, wid, 12, 5, 5, done=range(1, 13))
    page = show(client, owner, "novel/work", work=wid).json()
    assert [g.get("open") for g in groups(page)] == [None, True] and buttons(page) == []


def test_place_whose_episode_is_gone_goes_to_the_next(client, owner, root):
    wid = write_work(root, POST, 5)
    place(client, owner, wid, 3, 500)
    os.remove(root / POST / "003화 꺼진 등불.txt")
    assert client.get(f"/api/novel/{wid}", headers=owner).json()["place"] == {"n": 4, "pos": 0, "snip": "", "len": 0}


def test_renamed_episode_keeps_the_place_on_every_device(client, owner, root):
    wid = write_work(root, POST, 5)
    place(client, owner, wid, 3, 500, done=[1, 2], snip="등대의 불")
    os.rename(root / POST / "003화 꺼진 등불.txt", root / POST / "003화 다시 지은 제목.txt")
    other = login(client, OWNER)  # 같은 집주인의 다른 기기
    data = client.get(f"/api/novel/{wid}", headers=other).json()
    assert data["place"] == {"n": 3, "pos": 500, "snip": "등대의 불", "len": 1000} and data["episodes"][2]["title"] == "다시 지은 제목"


def test_reader_gets_episodes_one_by_one(client, owner, root):
    wid = write_work(root, LIGHTHOUSE, 200)
    data = client.get(f"/api/novel/{wid}", headers=owner).json()
    assert data["title"] == LIGHTHOUSE and len(data["episodes"]) == 200 and data["started"] is False
    assert data["episodes"][23] == {"n": 24, "title": "바다 안개"} and "text" not in str(data["episodes"][0])
    (root / LIGHTHOUSE / "024화 바다 안개.txt").write_bytes("안개\r\n둘째 줄".encode("cp949"))
    assert client.get(f"/api/novel/{wid}/24", headers=owner).json() == {"n": 24, "title": "바다 안개", "text": "안개\n둘째 줄"}
    assert client.get(f"/api/novel/{wid}/201", headers=owner).status_code == 404
    assert client.get("/api/novel/nothing", headers=owner).status_code == 404


def test_place_and_marks_are_kept(client, owner, root):
    wid = write_work(root, POST, 12)
    mark = {"n": 2, "pos": 30, "snip": "등대의 불", "len": 900}
    assert client.put(f"/api/novel/{wid}/mark", json=mark | {"on": True}, headers=owner).json() == {"marks": [mark]}
    assert client.get(f"/api/novel/{wid}", headers=owner).json()["started"] is False  # 책갈피만으로는 읽던 작품이 되지 않는다
    assert client.get(f"/api/novel/{wid}", headers=owner).json()["marks"] == [mark]
    place(client, owner, wid, 3, 41, 900, done=[1], snip="노인은 성냥을")
    place(client, owner, wid, 3, 50, 900, done=[2], snip="주머니를")
    data = client.get(f"/api/novel/{wid}", headers=owner).json()
    assert data["place"] == {"n": 3, "pos": 50, "snip": "주머니를", "len": 900} and data["done"] == [1, 2] and data["marks"] == [mark]
    assert client.put(f"/api/novel/{wid}/mark", json=mark | {"on": False}, headers=owner).json() == {"marks": []}


def test_only_the_owner_gets_in(client, owner, root):
    wid = write_work(root, POST, 3)
    client.post("/api/admin/members", json={"email": "kid@example.com", "role_key": "captain"}, headers=owner)
    kid = login(client, "kid@example.com")
    for route, params in (("novel", {}), ("novel/work", {"work": wid}), ("novel/read", {"work": wid})):
        assert show(client, kid, route, **params).status_code == 403
    assert client.get(f"/api/novel/{wid}", headers=kid).status_code == 403
    assert client.get(f"/api/novel/{wid}/1", headers=kid).status_code == 403
    assert place(client, kid, wid, 1, 1).status_code == 403
    assert client.put(f"/api/novel/{wid}/mark", json={"n": 1, "pos": 0, "len": 1, "on": True}, headers=kid).status_code == 403
    assert client.get(f"/api/novel/{wid}").status_code == 401


def test_blocked_folder_says_so_without_titles(client, owner, root, caplog, monkeypatch):
    wid = write_work(root, BAKERY, 3)

    def denied(*_):
        raise PermissionError(1, "Operation not permitted", str(root / BAKERY))

    with caplog.at_level(logging.INFO):
        show(client, owner, "novel/work", work=wid)
        show(client, owner, "novel/work", work="nothing")
        client.get(f"/api/novel/{wid}/1", headers=owner)
        monkeypatch.setattr(store.os, "scandir", denied)
        assert show(client, owner, "novel").status_code == 400
        assert client.get(f"/api/novel/{wid}", headers=owner).status_code == 503
    assert BAKERY not in caplog.text and "첫눈" not in caplog.text


@pytest.mark.parametrize("ui", ["1", "42", "46"])
def test_screens_use_known_nodes(client, owner, root, ui):
    wid = write_work(root, POST, 12)
    for route, params in (("novel", {}), ("novel/work", {"work": wid}), ("novel/read", {"work": wid})):
        page = show(client, owner, route, {"X-Moonlet-UI": ui}, **params).json()
        kinds = {n["type"] for n in walk(page["body"]) if n.get("type")}
        assert kinds <= NODE_TYPES | COMMAND_TYPES | ({"grid"} if ui == "46" else set()), (route, kinds)
