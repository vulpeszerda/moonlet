"""요리 AI 진짜 한 번(`pytest -m live tests/test_cooking_live.py -s -n 0`) — 집주인 Claude 구독·진짜 유튜브 자막으로. 운영 DB는 쓰지 않는다.

1) 글 → 레시피(옛 qol 바질페스토 글) 2) 유튜브 링크 → 자막 → 레시피 3) 재료 둘 맞추기(#401 소고기 1.3kg + 돼지고기 0.7kg)
4) 사진 길(stream-json 그림 조각): 만든 JPEG 한 장으로 냉장고 찾기·체크 빼기가 JSON으로 돌아오는지. 결과를 찍는다.
"""

import json
import os
import subprocess
import time

import pytest

from moonlet_server import cooking
from moonlet_server.config import Settings

REAL_YT = cooking.youtube_text  # conftest가 시험마다 막기 전의 진짜 함수
PESTO_MD = os.environ.get("COOKING_LIVE_MD", "")


def _jpeg(tmp_path):
    """색 띠 몇 개짜리 PPM → sips JPEG(Pillow 없이)."""
    w, h = 320, 240
    rows = []
    for y in range(h):
        for x in range(w):
            rows.append((255, 255, 255) if y < 60 else (230, 120, 40) if x < 100 else (60, 160, 60) if x < 220 else (240, 240, 200))
    ppm = tmp_path / "f.ppm"
    ppm.write_bytes(f"P6 {w} {h} 255\n".encode() + bytes(c for px in rows for c in px))
    out = tmp_path / "f.jpg"
    subprocess.run(["sips", "-s", "format", "jpeg", str(ppm), "--out", str(out)], check=True, capture_output=True)
    return out.read_bytes()


@pytest.mark.live
def test_live_cooking(tmp_path):
    os.environ.pop("MOONLET_CLAUDE_TOKEN_FILE", None)
    ai = cooking.CookAi(Settings(_env_file=None))
    report = {}
    t = time.time()
    text = open(PESTO_MD).read() if PESTO_MD else "김치찌개 2인분: 김치 300g, 돼지고기 200g, 두부 반 모, 대파 1대, 고춧가루 1큰술. 볶다가 물 500ml 붓고 20분 끓인다."
    r = cooking.parse_recipe(ai, text, [])
    report["text"] = {"s": round(time.time() - t), "name": r["name"], "servings": r["servings"], "ing": [cooking.amount_text(x) + " " + x["name"] for x in r["ingredients"]][:10], "steps": len(r["steps"])}
    t = time.time()
    yt = REAL_YT("https://youtu.be/x41MVZ3pDz4", Settings(_env_file=None).cooking_yt_script)
    r = cooking.parse_recipe(ai, "https://youtu.be/x41MVZ3pDz4", [], yt)
    report["youtube"] = {"s": round(time.time() - t), "chars": len(yt), "name": r["name"], "servings": r["servings"],
                         "ing": [cooking.amount_text(x) + " " + x["name"] for x in r["ingredients"]][:12]}
    jang = {"name": "소고기 장조림", "servings": 4, "ingredients": [
        {"name": "소고기", "qty": 600, "unit": "g", "text": ""}, {"name": "돼지고기", "qty": 400, "unit": "g", "text": ""},
        {"name": "간장", "qty": 150, "unit": "ml", "text": ""}, {"name": "설탕", "qty": 3, "unit": "큰술", "text": ""},
        {"name": "마늘", "qty": 10, "unit": "쪽", "text": ""}, {"name": "후추", "qty": None, "unit": "", "text": "약간"}]}
    t = time.time()
    got = cooking.fit_amounts(ai, jang, jang["ingredients"], {0: "1.3kg", 1: "0.7kg"})
    report["fit"] = {"s": round(time.time() - t), "ing": [cooking.amount_text(x) + " " + x["name"] for x in got["ingredients"]], "note": got["note"]}
    photo = cooking.b64(cooking.photo_bytes(_jpeg(tmp_path)))
    t = time.time()
    have = cooking.find_have(ai, ["당근", "오이", "우유"], [photo])
    report["have"] = {"s": round(time.time() - t), "have": sorted(have)}
    t = time.time()
    fr = cooking.fridge(ai, [{"id": 1, "name": "소고기 장조림", "ingredients": jang["ingredients"]}], "점심용", [photo])
    report["fridge"] = {"s": round(time.time() - t), "found": fr["found"], "ready": fr["ready"], "almost": fr["almost"], "new": [x["name"] for x in fr["new"]]}
    print("COOKING-LIVE " + json.dumps(report, ensure_ascii=False))
    assert got["ingredients"][0]["qty"] == 1300 and got["ingredients"][1]["qty"] == 700
