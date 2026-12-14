"""생일·기념일(집주인 지시 LEADER-1344, 결정 UP-397, 화면 UX-424 안 A).

- models.py: 새 표 넷(people·people_dates·people_tone·people_reminders) — 사용자마다 자기 목록(owner_user_id).
- dates.py: 음력 → 양력·다가오는 날 계산(코드만, 한국 기준 표).
- store.py: 목록·다가오는 날·노바 도구(엔진 MCP moonlet_people → 서버 로컬 창구 /people/<op>)가 쓰는 읽기·쓰기.
- gifts.py: 선물 후보 3개 + 메시지 초안 — AI 한 번(Claude 구독, 도구 없음).
- scheduler.py: 매일 8:55 KST 만들기, 9:00 집주인 Android 알림(같은 해 같은 단계는 한 번).
화면은 ui/screens/people.py, 노바 팩은 nova_packs.PEOPLE.
"""
