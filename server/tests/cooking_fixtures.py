"""요리(LEADER-1343) 시험 공통: 가짜 AI(진짜 claude를 부르지 않는다)와 화면 장면 채우기."""

import json
import re
import time

from moonlet_server import cooking
from moonlet_server.ui import store

# 집주인 그리핀 대화 #401의 바로 그 요청 — 소고기·돼지고기 장조림(가짜 AI 답의 바탕)
JANGJORIM = {
    "ok": True, "name": "소고기 장조림", "servings": 4, "time": "1시간",
    "ingredients": [
        {"name": "소고기 (홍두깨)", "qty": 600, "unit": "g", "text": ""},
        {"name": "돼지고기 (앞다리)", "qty": 400, "unit": "g", "text": ""},
        {"name": "메추리알", "qty": 20, "unit": "개", "text": ""},
        {"name": "간장", "qty": 150, "unit": "ml", "text": ""},
        {"name": "설탕", "qty": 3, "unit": "큰술", "text": ""},
        {"name": "마늘", "qty": 10, "unit": "쪽", "text": ""},
        {"name": "꽈리고추", "qty": 100, "unit": "g", "text": ""},
        {"name": "후추", "qty": None, "unit": "", "text": "약간"},
    ],
    "steps": ["고기를 찬물에 1시간 담가 핏물을 뺀다.", "물 1L에 고기를 넣고 40분 삶는다.", "간장·설탕·마늘을 넣고 20분 더 조린다.",
              "메추리알·꽈리고추를 넣고 5분 끓인다."],
    "notes": ["식혀서 냉장 보관, 1주 안에 먹는다."],
}


class FakeAi:
    """CookAi 자리. 단계마다 정해진 답을 주고 받은 것을 남긴다. fail=단계 이름이면 그 단계에서 CookError."""

    def __init__(self):
        self.calls: list[tuple[str, str, int]] = []
        self.fail: set[str] = set()
        self.have = [0]  # A6 체크 빼기: 사진에 보인 재료 번호

    def ask(self, stage, system, prompt, photos=(), timeout=0):
        self.calls.append((stage, prompt, len(photos)))
        if stage in self.fail:
            raise cooking.CookError("AI가 답하지 못했어요 — 다시 해 주세요")
        if stage == "parse":
            if "레시피 아님" in prompt:
                return {"ok": False, "why": "레시피가 아니에요"}
            return json.loads(json.dumps(JANGJORIM))
        if stage == "fit":
            # 받은 재료 줄 수만큼, 가진 양 비율(소고기 기준)로 — 양념은 조금 덜(맞췄다는 표시)
            rows = re.findall(r"^\d+\. ", prompt, re.M)
            ings = [dict(x) for x in JANGJORIM["ingredients"]][:len(rows)]
            for x in ings:
                if x["qty"] is not None:
                    x["qty"] = round(x["qty"] * 2.0, 1)
            return {"ingredients": ings, "servings": 8, "note": "고기 2kg에 맞춰 간장은 300ml로 늘렸어요"}
        if stage == "have":
            return {"have": self.have}
        if stage == "fridge":
            ids = [int(m) for m in re.findall(r"^(\d+)\. ", prompt, re.M)]
            recipes = [{"id": ids[0], "missing": []}] if ids else []
            if len(ids) > 1:
                recipes.append({"id": ids[1], "missing": ["꽈리고추", "메추리알"]})
            return {"found": ["달걀", "양파", "대파", "두부", "김치", "애호박", "당근"], "recipes": recipes,
                    "new": [{"name": "김치 두부조림", "servings": 2, "time": "20분",
                             "ingredients": [{"name": "두부", "qty": 1, "unit": "모", "text": ""}, {"name": "김치", "qty": 200, "unit": "g", "text": ""}],
                             "steps": ["두부를 썬다.", "김치와 함께 조린다."], "notes": []}]}
        raise AssertionError(stage)


PNG = ("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")


def wait_idle(timeout: float = 5.0) -> None:
    """백그라운드 정리가 끝날 때까지."""
    until = time.time() + timeout
    while time.time() < until:
        with cooking._LOCK:
            if not cooking._RUNNING:
                return
        time.sleep(0.02)
    raise AssertionError("요리 작업이 끝나지 않음")


def fill_cooking(client, owner, owner_id: int) -> dict:
    """스냅샷 장면: 레시피북(옮긴 바질페스토 + 장조림 + 실패한 줄) · 장조림 재료 둘 맞춤(#401) · 이번 주 장보기 · 냉장고 결과."""
    from moonlet_server.ui.screens import cooking as ui
    from test_ui import action

    def act(route, name, params=None, args=None, form=None):
        return action(client, owner, route, name, params=params, args=args, form=form)

    client.app.state.cooking_ai = FakeAi()
    assert client.post("/api/ui/screen", json={"route": "cooking", "params": {}}, headers=owner).status_code == 200  # 첫 열기 = 바질페스토 옮기기
    r = act("cooking/add", "submit", form={"text": "소고기 장조림 레시피: 소고기 600g, 돼지고기 400g …"})
    assert r.status_code == 200, r.text
    wait_idle()
    db = client.app.state.db
    with db.open() as s:
        recs = store.records(s, cooking.COLLECTION)
        pesto = next(r.id for r in recs if r.data.get("name", "").startswith("만능"))
        jang = next(r.id for r in recs if r.data.get("name") == "소고기 장조림")
        store.add(s, cooking.COLLECTION, {"status": "failed", "source": "youtube", "error": "유튜브 영상 내용을 가져오지 못했어요",
                                          "input": {"text": "https://youtu.be/abcdEFGhijk", "url": "https://youtu.be/abcdEFGhijk"}})
    # 장보기: 후추·꽈리고추를 빼고 넣음 → '이번 주에 해 먹을 것' + '할 일' 줄
    form = {f"buy0:{j}": j not in (6, 7) for j in range(8)}
    assert act("cooking/recipe", "shop", params={"id": str(jang)}, args={"gen": 0}, form=form).status_code == 200
    # #401: 소고기 1.3kg + 돼지고기 0.7kg(재료 둘 → AI 한 번)
    r = act("cooking/recipe", "fit", params={"id": str(jang)}, args={"row": 0}, form={"have0:0": "1.3kg", "have0:1": "0.7kg"})
    assert r.status_code == 200, r.text
    # 냉장고 결과(작업을 끝난 상태로 바로 둔다 — 썸네일 파일 포함)
    jid = "0123456789abcdef"
    d = cooking.root(client.app.state.settings) / "fridge" / jid
    d.mkdir(parents=True, exist_ok=True)
    import base64
    (d / "thumb").write_bytes(base64.b64decode(PNG))
    with db.open() as s:
        book = [{"id": r.id, "name": r.data["name"], "ingredients": r.data["ingredients"]}
                for r in store.records(s, cooking.COLLECTION) if r.data.get("status", "ready") == "ready"]
    ui._FRIDGE[jid] = {"user": owner_id, "state": "done", "text": "", "at": time.time(),
                       "result": cooking.fridge(client.app.state.cooking_ai, list(reversed(book)), "", [("image/png", PNG)])}
    return {"cooking-pesto": str(pesto), "cooking-jangjorim": str(jang), "cooking-fridge-job": jid}
