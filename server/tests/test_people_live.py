"""생일·기념일 선물·초안 진짜 AI(`pytest -m live tests/test_people_live.py -s -n 0`) — 집주인 Claude 구독, 임시 DB에.

사람 다섯(말투 예시 있음·없음, 예산 있음·없음, 음력·기념일)으로 [지금 만들기]와 같은 호출을 한 번씩 하고 답 전문을 찍는다.
운영 DB는 건드리지 않는다. 대리 지표(꼴·예산 안·상품명 없음)는 assert로, 말투·번역투는 사람이 찍힌 글을 읽고 판정한다.
"""

import json
import os
from datetime import date

import pytest
from sqlalchemy import delete

from moonlet_server import nova_packs
from moonlet_server.config import Settings
from moonlet_server.db import Database
from moonlet_server.models import Role, User
from moonlet_server.people import gifts, store
from moonlet_server.people.models import PeopleTone

TODAY = date(2026, 12, 14)
TONES = ["아빠 생신 축하드려요! 건강하게 오래오래 산에 같이 다녀요 🙂", "엄마 오늘 고마웠어요~ 조심히 들어가세요",
         "민수야 생일 축하한다 ㅋㅋ 조만간 커피 한잔하자", "여보 오늘 저녁 내가 할게! 일찍 와", "아버지 주말에 등산 가실 때 연락 주세요"]
PEOPLE = [  # (이름, 관계, 취향, 예산, 날, 말투 예시를 쓰나)
    ("아버지", "아버지", "등산·막걸리", 100000, ("birthday", "생신", "lunar", 11, 20, 1960), True),
    ("민수", "친구", "커피·캠핑", None, ("birthday", "생일", "solar", 12, 20, None), True),
    ("아내", "배우자", "향초·와인", 200000, ("anniversary", "결혼기념일", "solar", 12, 24, 2016), True),
    ("어머니", "어머니", "꽃·정원 가꾸기", 100000, ("birthday", "생신", "lunar", 11, 25, 1963), False),
    ("김 부장님", "회사 상사", "골프", 50000, ("birthday", "생신", "solar", 12, 22, None), False),
]


@pytest.mark.live
def test_live_gifts_and_drafts(tmp_path, monkeypatch):
    monkeypatch.delenv("MOONLET_CLAUDE_TOKEN_FILE", raising=False)  # conftest가 돌려 둔 없는 토큰 파일을 되돌린다(운영과 같은 토큰)
    db = Database(f"sqlite:///{tmp_path / 'people.db'}")
    db.create_all()
    with db.open() as s:
        s.add(Role(key="captain", name="Captain"))
        u = User(email="live@example.com", role_key="captain", is_owner=True)
        s.add(u)
        s.commit()
        uid = u.id
    ask = gifts.claude(Settings(_env_file=None), nova_packs.MODEL)
    out = []
    for name, rel, likes, budget, row, with_tones in PEOPLE:
        with db.open() as s:
            s.execute(delete(PeopleTone))
            s.commit()
            if with_tones:
                for t in TONES:
                    store.save_tone(s, uid, {"text": t, "owner_said": "1"})
            saved = store.save_person(s, uid, {"name": name, "relation": rel, "likes": likes, "budget_won": budget, "owner_said": "1",
                                               "dates": [dict(zip(("kind", "label", "calendar", "month", "day", "year"), row))]}, TODAY)
            o = store.occ_of_date(s, uid, saved["person"]["dates"][0]["id"], TODAY)
            gifts.make(s, uid, o, ask)
            out.append({"사람": f"{name}({rel}) · {o.title} · 예산 {store.budget_text(budget) or '없음'} · 말투 예시 {'5개' if with_tones else '없음'}",
                        "gifts": o.rem.gifts, "draft": o.rem.draft})
            print("PEOPLE-LIVE " + json.dumps(out[-1], ensure_ascii=False))
    if path := os.environ.get("PEOPLE_LIVE_OUT"):
        with open(path, "w") as f:
            json.dump(out, f, ensure_ascii=False, indent=1)
    for o in out:
        assert len(o["gifts"]) == 3 and o["draft"]
