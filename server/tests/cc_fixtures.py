"""Claude Code 세션 화면(admin.cc) 시험 데이터: EngineClient 자리에 끼우는 가짜 엔진.

test_cc.py(동작)와 test_ui_snapshot.py(화면 그림)가 같이 쓴다. 실제 엔진 응답 꼴(ccengine/api.py)을 따른다.
"""

import time
from datetime import datetime

from moonlet_server.cc import EngineError, EngineOff
from moonlet_server.ccengine.backends.grok import GrokBackend

NOW = time.time()
REPOS = [
    {"id": 1, "name": "moonlet", "path": "/Users/stella/workspace/moonlet", "created_at": NOW - 86400},
    {"id": 2, "name": "image-gen", "path": "/Users/stella/workspace/image-gen", "created_at": NOW - 3600},
]


def _s(sid, title, status, last, ago, repo=1, workspace="none", branch=None, model=None, effort=None, used=None, asks=0,
       unread=False, failed=False, model_used=None, effort_used=None):
    return {"id": sid, "repo_id": repo, "repo_name": REPOS[repo - 1]["name"], "repo_path": REPOS[repo - 1]["path"],
            "title": title, "status": status, "workspace": workspace,
            "worktree_path": f"/Users/stella/srv/moonlet/worktrees/moonlet/{sid}" if workspace == "worktree" else None, "branch": branch,
            "model": model, "effort": effort, "last_line": last, "pending": 0, "created_at": NOW - ago - 600, "updated_at": NOW - ago,
            # 엔진 요약(DV-432): 열린 질문 수 · 마지막 턴 컨텍스트(목록의 '컨텍스트 N%')
            "asks": asks, "context_tokens": used, "context_window": used and 200000,
            "unread": unread, "failed": failed,  # 목록 아이콘(LEADER-581)
            "model_used": model_used,  # 마지막 턴이 실제로 쓴 모델(claude summary, LEADER-702)
            "effort_used": effort_used}  # 기본 effort가 풀린 실제 단계(claude summary — 훅 입력, LEADER-705)


# 긴 대화(AR-41 PR-3 — [이전 보기] = load_more를 화면·에뮬레이터로 본다). 목록(SESSIONS)에는 넣지 않는다 — 다른 목록 시험의 수가 그대로.
LONG_SESSION = _s(22, "긴 대화 — 이전 보기", "idle", "", 400)
LONG_EVENTS = [{"seq": i, "session": 22, "turn": (i + 1) // 2, "kind": "user" if i % 2 else "text", "at": NOW - 7200 + i * 60,
                "data": {"text": (f"{(i + 1) // 2}번째 질문이에요. 앞에서 한 이야기를 이어서 물어봐요." if i % 2
                                  else f"{i // 2}번째 답이에요. 위로 올리면 더 옛 대화가 이 화면 위에 붙어요.")}}
               for i in range(1, 71)]

SESSIONS = [
    _s(3, "체크리스트 정렬이 이상해, 고쳐 줘", "running", "정렬 함수를 찾았어요", 20, workspace="worktree", branch="moonlet/3",
       model="opus", effort="medium", used=74000, model_used="claude-opus-5-5"),
    _s(2, "README 첫 줄 읽어 줘", "idle", "README 첫 줄은 ‘# Moonlet — 작업 가이드’예요", 1800, used=166000, asks=1, unread=True,
       model_used="claude-opus-5-5[1m]", effort_used="high"),
    _s(4, "이미지 생성 로그 정리", "interrupted", "", 7200, repo=2, asks=2),
    _s(5, "이미지 썸네일 크기 맞춰 줘", "queued", "", 3600 * 3, repo=2),  # 대기 중: 지금 턴 카드가 없다(issue #234)
    # 레포 2 목록에 상태 아이콘 4종이 나란히 보이게(LEADER-586): 안 읽음 · 끝남
    _s(20, "사진 올리기가 느린 이유 찾아 줘", "idle", "원인을 찾았어요", 600, repo=2, unread=True),
    _s(21, "알림 문구 다듬어 줘", "idle", "다 고쳤어요", 5400, repo=2),
    _s(1, "서버 시험 돌려 줘", "closed", "250개 모두 통과했어요", 86400 * 2),
]


def _ev(seq, kind, data, sid=3):
    return {"seq": seq, "session": sid, "turn": 1, "kind": kind, "at": NOW - 100 + seq, "data": data}


EVENTS = [
    _ev(1, "user", {"text": "체크리스트 정렬이 이상해, 고쳐 줘", "queued": False}),
    _ev(2, "state", {"status": "running"}),
    _ev(3, "turn_start", {"model": "claude-opus-5-5", "claude_session_id": "u"}),
    _ev(4, "tool", {"id": "t1", "name": "Grep", "summary": "def sort_items"}),
    _ev(5, "tool_result", {"id": "t1", "ok": True, "summary": "server/moonlet_server/ui/screens/checklist.py:42"}),
    _ev(6, "text", {"text": "정렬 함수를 찾았어요. **끝낸 항목**이 위로 올라가는 게 문제예요.\n\n- `checklist.py` 42줄\n- 시험은 `test_ui.py`"}),
    _ev(7, "answer", {"ask": 1, "choice": "worktree"}),
    _ev(8, "notice", {"text": "worktree `~/srv/moonlet/worktrees/moonlet/3`(브랜치 `moonlet/3`)로 옮겨 이어서 해요"}),
    _ev(9, "tool_result", {"id": "t2", "ok": False, "summary": "Exit code 1: 시험 2개 실패"}),
]
LIVE = {"text": "시험을 다시 돌리는 중이에요. 실패한 둘은 정렬 기준", "status": "도구 Bash · 1분 12초 · 하위 작업 1",
        "todos": [{"text": "정렬 함수 찾기", "status": "completed"}, {"text": "고치기", "status": "in_progress"},
                  {"text": "시험 돌리기", "status": "pending"}]}
# 답 끝(AR-35): 답은 나왔고 끝나지 않는 백그라운드 명령만 남은 턴. 목록(SESSIONS)에는 넣지 않는다 — 목록 그림을 바꾸지 않게.
BG_SESSION = {**_s(18, "codex 어디 있는지 찾아 줘", "running", "찾는 중이에요", 30), "answered": True, "jobs": 1}
BG_LIVE = {"text": "", "todos": [], "status": "답 끝 · 백그라운드 작업 1개 실행 중", "answered": True,
           "jobs": [{"id": "b7x2", "kind": "bash", "label": "find / -name codex 2>/dev/null", "elapsed": "4분 10초"}]}
BG_EVENTS = [
    _ev(1, "user", {"text": "codex 어디 있는지 찾아 줘", "queued": False}, 18),
    _ev(2, "tool", {"id": "b1", "name": "Bash", "summary": "find / -name codex 2>/dev/null"}, 18),
    _ev(3, "tool_result", {"id": "b1", "ok": True, "summary": "Command running in background with ID: b7x2"}, 18),
    _ev(4, "text", {"text": "디스크 전체에서 찾는 중이에요. 끝나면 알려 드릴게요."}, 18),
    _ev(5, "answered", {"result": "디스크 전체에서 찾는 중이에요.", "jobs": [{"id": "b7x2", "kind": "bash", "label": "find / -name codex"}]}, 18),
]
ASK = {"id": 2, "session_id": 2, "turn_id": 5, "kind": "workspace", "status": "open", "answer": None, "created_at": NOW,
       "answered_at": None, "payload": {"tool": "Edit", "summary": "/Users/stella/workspace/moonlet/README.md",
                                        "choices": ["worktree", "main"], "note": "main에서는 커밋이 막힐 수 있어요"}}
# 보호 경로 승인(설계 7.3)·선택지(7.5) — 세션 4(끊김 상태 그림을 겸한다)에 둘 다 걸어 둔다
ASK_PERMISSION = {**ASK, "id": 5, "session_id": 4, "kind": "permission",
                  "payload": {"tool": "Write", "summary": "/Users/stella/workspace/image-gen/.claude/settings.json",
                              "choices": ["allow", "deny", "always"]}}
ASK_CHOICE = {**ASK, "id": 6, "session_id": 4, "kind": "choice",
              "payload": {"question": "로그를 어디까지 지울까요?", "choices": ["7일 넘은 것", "30일 넘은 것", "지우지 않기"], "free": True}}
# 닫힌 질문 기록(issue #621): 고른 답 · 허락 [X](답하지 않음 = 거부) · 10분 무응답, 그리고 열린 질문 둘(직접 답 받음 → 받지 않음)
ASK_DONE_SESSION = _s(26, "로그 정리 기준 정하기", "running", "", 40, asks=2)
ASK_DONE_EVENTS = [
    _ev(1, "user", {"text": "오래된 로그 정리해 줘"}, 26),
    _ev(2, "ask", {"ask": 11, "kind": "choice", "question": "어느 폴더부터 볼까요?", "choices": ["logs", "tmp"], "free": True}, 26),
    _ev(3, "answer", {"ask": 11, "choice": "logs"}, 26),
    _ev(4, "ask", {"ask": 12, "kind": "permission", "tool": "Bash", "summary": "rm -rf logs/2025", "choices": ["allow", "deny", "always"]}, 26),
    _ev(5, "answer", {"ask": 12, "choice": None, "dismissed": True}, 26),
    _ev(6, "ask", {"ask": 13, "kind": "choice", "question": "압축해 둘까요?", "choices": ["예", "아니요"], "free": True}, 26),
    _ev(7, "notice", {"text": "답이 없어 선택지 질문을 닫았어요"}, 26),
    _ev(8, "text", {"text": "2025년 로그는 남겨 두고, 지울 기준을 하나만 더 물을게요."}, 26),
    _ev(9, "ask", {"ask": 14, "kind": "choice", "question": "며칠 넘은 로그를 지울까요?", "choices": ["7일", "30일", "90일"], "free": True}, 26),
    _ev(10, "ask", {"ask": 15, "kind": "choice", "question": "지운 뒤 알림을 보낼까요?", "choices": ["예", "아니요"]}, 26),
]
ASK_FREE = {**ASK, "id": 14, "session_id": 26, "kind": "choice",
            "payload": {"question": "며칠 넘은 로그를 지울까요?", "choices": ["7일", "30일", "90일"], "free": True}}
ASK_FIXED = {**ASK, "id": 15, "session_id": 26, "kind": "choice",
             "payload": {"question": "지운 뒤 알림을 보낼까요?", "choices": ["예", "아니요"]}}
ASKS = {2: [ASK], 4: [ASK_PERMISSION, ASK_CHOICE], 26: [ASK_FREE, ASK_FIXED]}
TF_SESSION = _s(8, "tf에 첨부 상한 맡기기", "running", "", 60)
TF_EVENTS = [
    _ev(1, "user", {"text": "첨부 상한 올리는 거 tf에 맡겨 줘"}, 8),
    _ev(2, "text", {"text": "tf에 LEADER-301로 보냈어요: 그리핀 로그 화면 정리."}, 8),
    _ev(3, "tf_ticket", {"ticket": "LEADER-301", "title": "그리핀 로그 화면 정리", "node": "tftf:/"}, 8),
    _ev(4, "tf_notice", {"items": [{"ticket": "UP-120", "kind": "report", "title": "PR 머지"}], "wake": "pending"}, 8),
    # 결정 카드(AR-32 4.5): 스냅샷 board의 inbox에 있는 UP-10 — 아직 답을 기다린다
    _ev(5, "tf_ask", {"ticket": "UP-10", "title": "알림 화면을 새로 만들까요?", "kind": "decision", "node": "tftf:/",
                      "choices": ["A: 작게 (추천)", "B: 크게", "기각", "보류", "다른 방향"],
                      "question": "알림 화면이 길어져 찾기 어렵다는 말이 있었어요. 작게 다듬을지 새로 만들지 골라 주세요."}, 8),
    _ev(6, "tf_unwoken", {"items": [{"ticket": "UP-122", "kind": "report", "title": "서버 반영"}], "reason": "limit",
                          "text": "자동 요약 한도를 넘어 알림만 남겼어요"}, 8),
]
# 결정 카드 장면(AR-32 2단계): 답한 결정(UP-9, 스냅샷 show가 결과를 준다) · 답을 기다리는 결정(UP-10, board inbox)
TF_ASK_SESSION = _s(13, "알림 화면 손보기", "idle", "", 200)
TF_ASK_EVENTS = [
    _ev(1, "tf_notice", {"items": [{"ticket": "UP-9", "kind": "decision", "title": "알림 묶기 방식"}], "wake": "pending"}, 13),
    _ev(2, "tf_ask", {"ticket": "UP-9", "title": "알림 묶기 방식", "kind": "decision", "node": "tftf:/",
                      "choices": ["채택", "기각"], "question": "같은 종류 알림을 하나로 묶을까요?"}, 13),
    _ev(3, "text", {"text": "UP-9는 '채택'으로 답하셨어요. 이어서 UP-10 결정이 왔어요 — 아래 카드에서 골라 주세요."}, 13),
    _ev(4, "turn_end", {"status": "ok", "duration_ms": 7000}, 13),
    _ev(5, "tf_ask", {"ticket": "UP-10", "title": "알림 화면을 새로 만들까요?", "kind": "decision", "node": "tftf:/",
                      "choices": ["A: 작게 (추천)", "B: 크게", "기각", "보류", "다른 방향"],
                      "question": "알림 화면이 길어져 찾기 어렵다는 말이 있었어요. 작게 다듬을지 새로 만들지 골라 주세요."}, 13),
]
# 연결 표(엔진 cc_tf_links): 세션 8이 UP-10의 뿌리를 냈다(시험용 — SHOW의 trace가 없어 티켓 번호 자신이 뿌리)
TF_LINKS = [{"id": 1, "session_id": 8, "node": "tftf:/", "root": "UP-10", "title": "알림 화면", "origin": "send",
             "session_status": "running", "session_updated_at": NOW},
            # 세션 11(티켓 카드 장면)이 LEADER-120을 냈다 — 좌상단 메뉴 [모두 보기]를 누르면 보이는 이 대화의 tf 지시
            {"id": 2, "session_id": 11, "node": "tftf:/", "root": "LEADER-120", "title": "하루 보고 정리", "origin": "send",
             "session_status": "idle", "session_updated_at": NOW},
            # 진행 띠(LEADER-582) — 세션 20: 리더가 하위 일(DV-581)에 넘긴 지시 · 세션 21: 집주인 답을 기다리는 지시(UP-14)
            {"id": 3, "session_id": 20, "node": "tftf:/", "root": "LEADER-582", "title": "입력창 위 tf 진행 띠", "origin": "send",
             "session_status": "idle", "session_updated_at": NOW},
            {"id": 4, "session_id": 21, "node": "tftf:/", "root": "LEADER-583", "title": "세션 목록 검색 넓히기", "origin": "send",
             "session_status": "idle", "session_updated_at": NOW},
            # 진행 띠 실제 모양(LEADER-587, 집주인 스크린샷): 같은 대화가 낸 지시 셋 — 처리 중 · 다른 지시의 일을 기다림 · 내 답 기다림
            {"id": 5, "session_id": 21, "node": "tftf:/", "root": "LEADER-585",
             "title": "LEADER-584 범위 확대: 화면 하나 땜질 말고 공통 목록·여백 체계를 바로잡기", "origin": "send",
             "session_status": "idle", "session_updated_at": NOW},
            {"id": 6, "session_id": 21, "node": "tftf:/", "root": "LEADER-586",
             "title": "세션 목록 '진행 중' 아이콘을 새로고침 화살표에서 돌아가는 원형 스피너로 바꾸기", "origin": "send",
             "session_status": "idle", "session_updated_at": NOW},
            # 세션 11이 [그리핀에서 이어 얘기하기]로 이어 받은 티켓 — 맡긴 지시와 똑같이 보인다(LEADER-797)
            {"id": 7, "session_id": 11, "node": "tftf:/", "root": "LEADER-616", "title": "그리핀 대화 링크 복사", "origin": "continue",
             "session_status": "idle", "session_updated_at": NOW}]
# 티켓 카드만 보이는 짧은 대화(AR-32 스크린샷): 보낸 지시 둘(하나는 진행 중, 하나는 board에 없어 '끝남') · 알림 줄.
TF_CARD_SESSION = _s(11, "오늘 보고 정리 맡기기", "idle", "", 120)
TF_CARD_EVENTS = [
    _ev(1, "user", {"text": "오늘 보고 정리하는 거 tf에 맡겨 줘"}, 11),
    # 스냅샷 board(BOARD_FULL)에서 LEADER-120은 리더가 처리 중
    _ev(2, "tf_ticket", {"ticket": "LEADER-120", "title": "하루 보고 정리", "node": "tftf:/"}, 11),
    _ev(3, "text", {"text": "LEADER-120으로 맡겼어요. 보고·결정이 오면 이 대화로 알려 드릴게요."}, 11),
    _ev(4, "turn_end", {"status": "ok", "duration_ms": 9000}, 11),
    _ev(5, "tf_ticket", {"ticket": "LEADER-99", "title": "지난주 맡긴 알림 문구 정리", "node": "tftf:/"}, 11),
    _ev(6, "tf_notice", {"items": [{"ticket": "UP-120", "kind": "report", "title": "PR 머지"}], "wake": "pending"}, 11),
    # 집주인이 "안 이뻐"라고 한 실제 모양(LEADER-598): 긴 제목 + 하위 일 기다림(board에서 LEADER-582는 DV-581을 기다림)
    _ev(7, "tf_ticket", {"ticket": "LEADER-582", "node": "tftf:/",
                         "title": "tf 티켓 화면 맨 아래 입력창을 오버레이로: 구분선 없애고 시스템 바 영역까지 채우기"}, 11),
]
# 진행 띠 장면(LEADER-582): 맡긴 지시가 아직 안 끝난 대화 둘 — 하위 일 진행 중(20) · 내 답 기다림(21, 결정 카드도 대화에)
TF_BAND_SESSION = _s(20, "입력창 위에 tf 진행 띠 넣기", "idle", "", 90)
TF_BAND_EVENTS = [
    _ev(1, "user", {"text": "tf에 맡긴 일이 어떻게 되고 있는지 입력창 위에 보여 줘"}, 20),
    _ev(2, "tf_ticket", {"ticket": "LEADER-582", "title": "입력창 위 tf 진행 띠", "node": "tftf:/"}, 20),
    _ev(3, "text", {"text": "LEADER-582로 맡겼어요. 진행은 입력창 위 띠에서 보여요."}, 20),
    _ev(4, "turn_end", {"status": "ok", "duration_ms": 6000}, 20),
]
TF_BAND_ASK_SESSION = _s(21, "세션 목록 검색 넓히기", "idle", "", 60)
TF_BAND_ASK_EVENTS = [
    _ev(1, "user", {"text": "세션 목록 검색이 대화 내용까지 찾게 해 줘"}, 21),
    _ev(2, "tf_ticket", {"ticket": "LEADER-583", "title": "세션 목록 검색 넓히기", "node": "tftf:/"}, 21),
    _ev(3, "turn_end", {"status": "ok", "duration_ms": 5000}, 21),
    _ev(4, "tf_ask", {"ticket": "UP-14", "title": "머지 요청: PR #371 — 검색 색인 표를 새로 만들어요", "kind": "decision",
                      "node": "tftf:/", "choices": ["채택", "기각", "보류"],
                      "question": "대화 내용 검색에 새 표가 필요해요. 기존 표는 바꾸지 않아요. 머지할까요?"}, 21),
]

# 긴 마크다운 답(DV-411): 실제 Claude 답처럼 굵게·기울임·인라인 코드·제목·목록·표·코드 블록·링크를 한 답에 다 담는다.
# 목록(SESSIONS)에는 넣지 않고 세션 화면에서만 연다 — 목록 그림을 바꾸지 않게.
MD_SESSION = _s(6, "지금 세션 잘동작하나", "idle", "", 600)
MD_ANSWER = """원인은 두 가지가 섞여 있는 것 같아요.

이크란 코드(`~/workspace/ikran`)를 보니 계산이 이미 다 돼 있었어요.

- **창 크기**: Claude Code가 주는 `modelUsage.<model>.contextWindow` 값을 써요(`src/ikran/core/parser.py:251`).
- **사용량**: input, cache_read, cache_creation 토큰을 합쳐요. 턴 도중에도 계속 갱신해요(`src/ikran/core/session/turn.py:171`).
- **경고**: 83.5% 이상 차면 autocompact 경고를 띄워요(`src/ikran/core/types.py:72`).

## 왜 눈에 안 들어오나

**1. 제 글 자체가 빽빽해요**
항목마다 굵은 제목에 긴 문장이 붙어 있고, `/mcp`나 `IME inset` 같은 기술 용어도 많이 섞여 있어요. *결론을 먼저 한 줄로* 쓰고 항목은 짧게 줄일게요.

**2. 앱이 글을 꾸며 주지 못해요**
`/mcp`, `runpod` 같은 코드 표기가 그냥 일반 글자로 나왔어요. 마크다운이 서식 없이 평문처럼 보인다는 뜻이에요.

### 고칠 것

1. 굵게·기울임·`인라인 코드`를 그린다
2. 문단 사이를 띄운다
   - 제목 위는 더 넓게
   - 목록 항목 사이는 좁게
3. 내 말과 Claude 말을 나눈다

| 요소 | 지금 | 고친 뒤 |
|---|---|---|
| **굵게** | 본문과 같음 | 굵게 |
| `코드` | 일반 글자 | 회색 상자 + 고정폭 |

```
cd server && uv run pytest
```

```console
$ cd client
$ ./gradlew :shared:ui:jvmTest
BUILD SUCCESSFUL in 41s
```

```
server/
├── moonlet_server/
└── tests/
```

자세한 건 [CLAUDE.md](https://github.com/vulpeszerda/moonlet/blob/main/CLAUDE.md)를 보세요."""
# 보관(DV-437): 세션 3의 worktree에는 커밋 안 한 변경이 있고(지우기 막힘), 세션 7은 깨끗한 worktree(지우기 됨).
# 세션 7도 목록(SESSIONS)에는 넣지 않는다 — 목록 그림을 바꾸지 않게.
WT_SESSION = _s(7, "홈 화면 오늘 한 줄 다듬기", "idle", "다 고쳤어요. 시험도 통과했어요", 900, workspace="worktree", branch="moonlet/7")
# 입력창 모델 칩으로 바꾼 뒤(DV-432, LEADER-466 보고 장면): 세션 3과 같은 대화에서 모델만 sonnet·노력 높음.
# 번호 12: 8은 tf 세션(AR-32), 9는 새 세션이 받는 번호, 10은 OpenRouter 채팅, 11은 tf 티켓 카드다.
MODEL_AFTER = {**SESSIONS[0], "id": 12, "model": "sonnet", "effort": "high", "model_used": None}  # 바꾼 뒤 아직 안 돌아 실제 모델을 모름
# 긴 모델 칩(moonlet #295): 노력 매우 높음 — 칩 줄이 모자라면 칩 줄을 옆으로 밀어 본다(LEADER-625)
EFFORT_XHIGH = {**SESSIONS[0], "id": 14, "model": "opus", "effort": "xhigh"}
WORKTREES = {
    3: {"changes": [" M server/moonlet_server/ui/screens/checklist.py", "?? server/tests/test_sort.py"], "ahead": 0},
    7: {"changes": [], "ahead": 2},
}
# OpenRouter 채팅(AR-33·34): 레포 없음(repo_id 0) · 모델 · 세션 비용. 중간에 모델을 바꿔 답마다 이름이 다르다.
# 엔진 요약 꼴(backends/openrouter.py summary) · turn_end usage는 실제 응답 모양(PR #285 본문)을 따른다.
CHAT_SESSION = {**_s(10, "제주 2박 3일 일정 짜 줘", "idle", "", 300), "repo_id": 0, "repo_name": "", "repo_path": "",
                "backend": "openrouter", "model": "openai/gpt-4o-mini", "model_name": "gpt-4o-mini", "system_prompt": None,
                "cost_usd": 0.0123, "tokens": 3400, "context_tokens": None, "context_window": None}
CHAT_EVENTS = [
    _ev(1, "user", {"text": "제주 2박 3일 일정 짜 줘. 아이 둘이랑 가"}, 10),
    _ev(2, "text", {"text": "아이와 함께라면 이동을 줄이는 게 좋아요.\n\n1. **첫날** — 공항 근처 바다\n2. **둘째 날** — 동쪽 오름·수목원\n3. **셋째 날** — 시장 들렀다 공항",
                    "model": "deepseek/deepseek-chat"}, 10),
    _ev(3, "turn_end", {"status": "ok", "result": "…", "model": "deepseek/deepseek-chat", "duration_ms": 4200, "cost_usd": 0.0008,
                        "usage": {"prompt_tokens": 1200, "completion_tokens": 340, "total_tokens": 1540, "cost": 0.0008}}, 10),
    _ev(4, "notice", {"text": "다음 턴부터 model openai/gpt-4o-mini(으)로 해요"}, 10),
    _ev(5, "user", {"text": "이 사진 속 해변이 어디야?", "files": [
        {"name": "해변.jpg", "path": "/Users/stella/srv/moonlet/data/cc/uploads/10/1-해변.jpg"}]}, 10),
    _ev(6, "text", {"text": "검은 모래와 현무암이 보여서 **삼양 해수욕장** 같아요.", "model": "openai/gpt-4o-mini"}, 10),
    _ev(7, "turn_end", {"status": "ok", "result": "…", "model": "openai/gpt-4o-mini", "duration_ms": 2900, "cost_usd": 0.0115,
                        "usage": {"prompt_tokens": 1610, "completion_tokens": 250, "total_tokens": 1860, "cost": 0.0115}}, 10),
]
BACKENDS = [
    # default_model: 엔진이 마지막 기본 턴의 init 줄에서 배운 실제 모델(LEADER-702 — 지시를 보낸 세션이 실제로 쓴 값)
    # default_effort: 마지막 기본 턴의 훅 입력에서 배운 실제 effort 단계(LEADER-705 — 값은 2026-11-11 실측, LEADER-708)
    {"name": "claude", "label": "Claude Code", "pick": "repo", "agent": True, "options": ["model", "effort"],
     "default_model": "claude-opus-5-5[1m]", "default_effort": "medium"},
    # grok: init 줄·대화 기록 summary.json에서 배운 기본(LEADER-708 실측) · 모델 목록은 엔진 상수(DV-5464)
    {"name": "grok", "label": "grok", "pick": "repo", "agent": True, "options": ["model", "effort"], "default_model": "grok-4.7",
     "default_effort": "high", "models": GrokBackend().model_list(None)},
    # Codex 모델 목록(DV-608): 엔진이 `~/.codex/models_cache.json`에서 읽어 싣는 꼴(2026-11-09 실측에서 둘만)
    # 기본: 대화 기록 turn_context에서 배운 모델 · 그 모델의 목록 기본 노력(LEADER-708 실측)
    {"name": "codex", "label": "Codex", "pick": "repo", "agent": True, "options": ["model", "effort"],
     "default_model": "gpt-6.1-sol", "default_effort": "low", "models": [
        {"id": "gpt-6.1-sol", "name": "GPT-6.1-Sol", "note": "Latest workhorse model for coding and everyday work.",
         "efforts": ["low", "medium", "high", "xhigh", "max", "ultra"], "default_effort": "low"},
        {"id": "gpt-6-luna", "name": "GPT-6-Luna", "note": "Fast model for simple tasks.",
         "efforts": ["low", "medium", "high", "xhigh", "max"], "default_effort": "medium"}]},
    {"name": "opencode", "label": "OpenCode", "pick": "repo", "agent": True, "options": ["model"]},
    # Kimi Code 모델 목록(DV-654): 엔진이 `~/.kimi-code/config.toml`의 별칭에서 읽어 싣는 꼴 · 노력은 못 고르고
    # 모델마다 늘 쓰는 노력(default_effort, support_efforts 없는 모델은 노력 없음 — LEADER-708 실측)
    {"name": "kimi", "label": "Kimi Code", "pick": "repo", "agent": True, "options": ["model"],
     "default_model": "kimi-code/kimi-for-coding", "default_effort": "max", "models": [
        {"id": "kimi-code/kimi-for-coding", "name": "K2.8 Preview", "note": "기본 모델", "efforts": [], "default_effort": "max", "no_effort": False},
        {"id": "kimi-code/kimi-for-coding-highspeed", "name": "K2.7 Code Highspeed", "note": "", "efforts": [], "default_effort": None,
         "no_effort": True}]},
    {"name": "openrouter", "label": "OpenRouter 채팅", "pick": "model", "agent": False, "options": ["model", "system_prompt"]},
    {"name": "bash", "label": "bash", "pick": "repo", "agent": False, "options": []},
]
# grok 세션(AR-34 PR-4): 처음부터 worktree · 도구 이름은 claude 이름으로 바뀌어 온다 · 뒤 그물이 끊은 턴(실제 엔진 이벤트 꼴, test_cc_grok)
GROK_SESSION = {**_s(16, "README 고쳐 줘", "idle", "", 90, workspace="worktree", branch="moonlet/16"), "backend": "grok"}
GROK_EVENTS = [
    _ev(1, "user", {"text": "README 첫 줄을 더 알아보기 쉽게 고쳐 줘"}, 16),
    _ev(2, "notice", {"text": "grok 세션은 전용 작업 폴더에서 돌아요: worktree `/Users/stella/srv/moonlet/worktrees/moonlet/16`(브랜치 `moonlet/16`)",
                      "worktree": "/Users/stella/srv/moonlet/worktrees/moonlet/16"}, 16),
    _ev(3, "turn_start", {"model": "grok-code", "claude_session_id": "0b6c…"}, 16),
    _ev(4, "tool", {"id": "g1", "name": "Read", "summary": "README.md"}, 16),
    _ev(5, "tool_result", {"id": "g1", "ok": True, "summary": "# Moonlet"}, 16),
    _ev(6, "tool", {"id": "g2", "name": "Edit", "summary": "/Users/stella/srv/moonlet/worktrees/moonlet/16/README.md",
                    "path": "/Users/stella/srv/moonlet/worktrees/moonlet/16/README.md"}, 16),
    _ev(7, "tool_result", {"id": "g2", "ok": True, "summary": "ok"}, 16),
    _ev(8, "text", {"text": "첫 줄을 **Moonlet — 집주인과 가족의 앱**으로 바꿨어요."}, 16),
    _ev(9, "turn_end", {"status": "ok", "result": "…", "duration_ms": 5900, "cost_usd": 0.0185}, 16),
    _ev(10, "user", {"text": "배포 키도 확인해 줘"}, 16),
    _ev(11, "tool", {"id": "g3", "name": "Bash", "summary": "ls ~/srv/moonlet/secrets"}, 16),
    _ev(12, "turn_end", {"status": "error", "error": "grok이 비밀 폴더 `/Users/stella/srv/moonlet/secrets`를 건드리려 해서 이 턴을 끊었어요"}, 16),
]
# Codex 세션(LEADER-625 확인 그림): 긴 모델 칩(GPT-6.1-Sol · ultra) + 브랜치 칩 — 폰 폭에 다 안 들어가 칩 줄을 옆으로 민다
CODEX_SESSION = {**_s(23, "로그인 오류 메시지 고쳐 줘", "idle", "", 70, workspace="worktree", branch="moonlet/23", model="gpt-6.1-sol", effort="ultra"),
                 "backend": "codex"}
CODEX_EVENTS = [
    _ev(1, "user", {"text": "로그인 실패할 때 나오는 문구를 더 알기 쉽게 고쳐 줘"}, 23),
    _ev(2, "turn_start", {"model": "gpt-6.1-sol"}, 23),
    _ev(3, "tool", {"id": "x1", "name": "Read", "summary": "server/moonlet_server/auth.py"}, 23),
    _ev(4, "tool_result", {"id": "x1", "ok": True, "summary": "ok"}, 23),
    _ev(5, "text", {"text": "문구를 **비밀번호가 맞지 않아요. 다시 입력해 주세요**로 바꿨어요."}, 23),
    _ev(6, "turn_end", {"status": "ok", "result": "…", "duration_ms": 7200, "cost_usd": 0.021}, 23),
]
# [다시 받기]가 실패해 답 없이 오류만 남은 Codex 대화(LEADER-657): 옛 답은 regen 표지로 가려지고, 오류 줄 아래에 [다시 받기]
REGEN_FAIL_SESSION = {**CODEX_SESSION, "id": 24, "title": "로그인 오류 메시지 더 짧게"}
REGEN_FAIL_EVENTS = [{**e, "session": 24} for e in CODEX_EVENTS] + [
    _ev(7, "user", {"text": "더 짧게 줄여 줘"}, 24),
    _ev(8, "text", {"text": "**비밀번호가 틀렸어요**로 줄였어요."}, 24),
    _ev(9, "turn_end", {"status": "ok", "result": "…", "duration_ms": 3100}, 24),
    _ev(10, "regen", {"after": 7, "fork": None}, 24),
    # 풀리는 시각이 없는 한도 글 — 시각을 못 읽으면 [다시 받기]는 그대로 준다(issue #1135)
    _ev(11, "turn_end", {"status": "error", "error": "Codex 사용 한도에 걸렸어요(usage limit reached)"}, 24),
]


def _clock_en(at: float) -> str:
    t = datetime.fromtimestamp(at)
    return f"{t.hour % 12 or 12}:{t.minute:02d} {'AM' if t.hour < 12 else 'PM'}"


# 사용 한도에 걸린 Codex 대화(issue #1135): 엔진의 실제 영어 원문(풀리는 시각은 2시간 뒤) → 한국어 한 줄, 풀리기 전이라 [다시 받기] 없음
LIMIT_WAIT_SESSION = {**CODEX_SESSION, "id": 27, "title": "로그인 오류 메시지 더 짧게"}
LIMIT_WAIT_EVENTS = [{**e, "session": 27} for e in CODEX_EVENTS] + [
    _ev(7, "user", {"text": "더 짧게 줄여 줘"}, 27),
    _ev(8, "turn_end", {"status": "error", "error": "You've hit your usage limit. Upgrade to Pro (https://chatgpt.com/explore/pro), "
                                                    f"visit https://chatgpt.com/codex/settings/usage to purchase more credits or try again at {_clock_en(NOW + 7200)}."}, 27),
]
# OpenCode 세션(DV-470): grok처럼 처음부터 worktree · 모델은 OpenRouter id · 도구는 claude 이름 · 비용·토큰은 요약에(실제 엔진 이벤트 꼴, test_cc_opencode)
OPENCODE_SESSION = {**_s(17, "체크리스트 정렬 고쳐 줘", "idle", "", 80, workspace="worktree", branch="moonlet/17"), "backend": "opencode",
                    "model": "qwen/qwen3-coder", "model_name": "qwen3-coder", "cost_usd": 0.0041, "tokens": 15520,
                    "context_tokens": 15400, "context_window": 262144}
OPENCODE_EVENTS = [
    _ev(1, "user", {"text": "체크리스트를 끝난 것이 아래로 가게 고쳐 줘"}, 17),
    _ev(2, "notice", {"text": "OpenCode 세션은 전용 작업 폴더에서 돌아요: worktree `/Users/stella/srv/moonlet/worktrees/moonlet/17`(브랜치 `moonlet/17`)",
                      "worktree": "/Users/stella/srv/moonlet/worktrees/moonlet/17"}, 17),
    _ev(3, "turn_start", {"model": "qwen/qwen3-coder", "claude_session_id": "ses_e517…"}, 17),
    _ev(4, "tool", {"id": "c1", "name": "Grep", "summary": "sorted\\("}, 17),
    _ev(5, "tool_result", {"id": "c1", "ok": True, "summary": "server/moonlet_server/checklist.py:42"}, 17),
    _ev(6, "tool", {"id": "c2", "name": "Edit", "summary": "/Users/stella/srv/moonlet/worktrees/moonlet/17/server/moonlet_server/checklist.py",
                    "path": "/Users/stella/srv/moonlet/worktrees/moonlet/17/server/moonlet_server/checklist.py"}, 17),
    _ev(7, "tool_result", {"id": "c2", "ok": True, "summary": "Edit applied successfully."}, 17),
    _ev(8, "text", {"text": "정렬 기준에 **끝남 여부**를 먼저 넣어 끝난 항목이 아래로 가게 했어요."}, 17),
    _ev(9, "turn_end", {"status": "ok", "result": "…", "model": "qwen/qwen3-coder", "cost_usd": 0.0041, "duration_ms": 6200,
                        "usage": {"prompt_tokens": 15400, "completion_tokens": 120, "total_tokens": 15520},
                        "context_tokens": 15400, "context_window": 262144}, 17),
]
# bash 세션(AR-34 PR-3): 한 메시지 = 명령 하나. 출력은 코드 블록 text 이벤트, turn_end에 종료 코드·notify(backends/bash.py 꼴)
BASH_SESSION = {**_s(15, "git status", "idle", "", 120), "backend": "bash", "context_tokens": None, "context_window": None}
BASH_EVENTS = [
    _ev(1, "user", {"text": "git status --short && git log --oneline -3"}, 15),
    _ev(2, "text", {"text": "```\n M server/moonlet_server/cc.py\n?? server/tests/test_cc_bash.py\n2950d8d 그리핀 입력창: 칩 사이 8dp\n"
                            "5afea36 Android 0.1.46 · 데스크톱 1.0.43 게시 (#294)\n8ab3a28 Android 0.1.45 게시 반영 (#293)\n```"}, 15),
    _ev(3, "turn_end", {"status": "ok", "result": "…", "exit_code": 0, "notify": False, "duration_ms": 180}, 15),
    _ev(4, "user", {"text": "cd server && uv run pytest -q tests/test_nope.py"}, 15),
    _ev(5, "text", {"text": "```\nERROR: file or directory not found: tests/test_nope.py\n\nno tests ran in 0.01s\n```"}, 15),
    _ev(6, "turn_end", {"status": "error", "error": "명령이 코드 4로 끝났어요", "exit_code": 4, "notify": False, "duration_ms": 900}, 15),
]
# 에이전트 세션의 `! 명령`(LEADER-740, bang.py): 내 말 → shell 이벤트(출력 코드 블록 + 상태 줄). 출력 없음·실패·중지 · 다음 답
SHELL_SESSION = {**CODEX_SESSION, "id": 25, "title": "! ls 해 보기"}
SHELL_EVENTS = [
    _ev(1, "user", {"text": "! ls", "shell": True}, 25),
    _ev(2, "shell", {"command": "ls", "output": "```\nCLAUDE.md\nREADME.md\nclient\ndocs\nscripts\nserver\n```", "exit_code": 0,
                     "duration_ms": 1200, "status": "done", "limit_s": 600}, 25),
    _ev(3, "user", {"text": "! false", "shell": True}, 25),
    _ev(4, "shell", {"command": "false", "output": "", "exit_code": 1, "duration_ms": 400, "status": "done", "limit_s": 600}, 25),
    _ev(5, "user", {"text": "! sleep 600", "shell": True}, 25),
    _ev(6, "shell", {"command": "sleep 600", "output": "", "exit_code": None, "duration_ms": 3100, "status": "stopped",
                     "limit_s": 600}, 25),
    _ev(7, "user", {"text": "방금 결과 요약해 줘"}, 25),
    _ev(8, "text", {"text": "레포 맨 위에는 `client`·`server`·`docs`·`scripts` 폴더와 `CLAUDE.md`·`README.md`가 있어요."}, 25),
    _ev(9, "turn_end", {"status": "ok", "duration_ms": 4100, "context_tokens": 20000, "context_window": 262144}, 25),
]
# tf 모듈 대화(#571 3단계, UX-184 시안 A-1·A-3): 레포 없는 claude 세션 · 소속 tf_module · 대상 = 시험 tf 노드의 /DV.
# 그리핀 목록(SESSIONS)에는 넣지 않는다 — 엔진 목록 기본이 griffin이라 그리핀 그림이 그대로다. FakeEngine.scoped_에 넣어 쓴다.
TF_MODULE_TARGET = "tftf:/:/DV"


def _tf_chat(sid, title, status, ago, target=TF_MODULE_TARGET, **kw):
    return {**_s(sid, title, status, "", ago, **kw), "repo_id": 0, "repo_name": None, "repo_path": None, "model": "opus",
            "scope": "tf_module", "target": target}


TF_CHAT_RUNNING = _tf_chat(31, "요즘 일 정리", "running", 5)
TF_CHAT_UNREAD = _tf_chat(32, "DV-938은 왜 멈췄어?", "idle", 7200, unread=True)
TF_CHAT_OLD = _tf_chat(35, "지난주 보고 다시 보기", "idle", 86400 * 3)
TF_CHAT_ARCHIVED = _tf_chat(33, "옛 대화", "closed", 86400 * 9)
TF_CHAT_OTHER = _tf_chat(34, "UX와 대화", "idle", 60, target="tftf:/:/UX")  # 다른 모듈 — DV 목록에 섞이지 않는다
TF_CHATS = [TF_CHAT_RUNNING, TF_CHAT_UNREAD, TF_CHAT_OLD, TF_CHAT_ARCHIVED, TF_CHAT_OTHER]
TF_CHAT_EVENTS = [  # 세션 32: 읽기 도구 줄 · 답 · 턴 끝(엔진 이벤트 꼴 그대로 — 맥락은 대화 줄에 없다)
    _ev(1, "user", {"text": "DV-938은 왜 멈췄어? 명세가 없어서야?"}, 32),
    _ev(2, "turn_start", {"model": "claude-opus-5-5", "claude_session_id": "u32", "asked": "opus"}, 32),
    _ev(3, "tool", {"id": "r1", "name": "Read", "summary": "MODULE.md"}, 32),
    _ev(4, "tool_result", {"id": "r1", "ok": True, "summary": "# DV 플레이북"}, 32),
    _ev(5, "tool", {"id": "r2", "name": "Grep", "summary": "UX 명세"}, 32),
    _ev(6, "tool_result", {"id": "r2", "ok": True, "summary": "skills/moonlet-fix/SKILL.md:42"}, 32),
    _ev(7, "text", {"text": "네. DV-938은 화면이 바뀌는 일이라 **LEADER-734** 규칙대로 UX 명세를 기다리며 멈췄어요.\n\n"
                            "- 명세가 오면 /UX가 새 티켓으로 다시 보내요.\n- 그 전에는 제가 짐작해서 만들지 않아요."}, 32),
    _ev(8, "turn_end", {"status": "ok", "duration_ms": 9000, "context_tokens": 30000, "context_window": 200000}, 32),
]
# 롤플레이 메뉴(UX 명세 DV-5532): 롤플레이 레포(엔진이 git 설정으로 가려냄 — 가짜는 rp 칸) · 그 레포의 grok 세션(엔진 요약의 menu)
RP_REPO = {"id": 61, "name": "roleplay", "path": "/Users/stella/workspace/roleplay", "created_at": NOW - 86400 * 2, "rp": True}


def _rp(sid, title, status, ago, **kw):
    return {**_s(sid, title, status, "", ago, **kw), "repo_id": 61, "repo_name": "roleplay", "repo_path": RP_REPO["path"],
            "backend": "grok", "model": "grok-4.7", "menu": "roleplay"}


RP_PLAY = _rp(350, "비 오는 포장마차에서 우연히 다시 만난 첫사랑", "idle", 60)
RP_CHATS = [RP_PLAY, _rp(351, "우주 정거장의 마지막 요리사", "running", 5), _rp(352, "새벽 세 시의 편의점", "idle", 86400, unread=True),
            _rp(353, "보관한 상황극", "closed", 86400 * 9)]
RP_EVENTS = [  # 세션 350: rp turn을 부르는 셸 줄 · 캐릭터 답(대사·지문) · 턴 끝 — 엔진 이벤트 꼴 그대로
    # 대사 + OOC 지시를 한 번에(UX-371) — 앱은 지시를 점선 블록으로 대사 말풍선 위에 그린다
    _ev(1, "user", {"text": "우산을 접으며 포장마차 천막 안으로 들어간다. \"여기… 자리 있어요?\"",
                    "ooc": "다음 장면은 비가 그친 새벽으로. 둘이 첫차를 기다리는 정류장."}, 350),
    _ev(2, "turn_start", {"model": "grok-4.7", "claude_session_id": "g350"}, 350),
    _ev(3, "tool", {"id": "p1", "name": "Bash", "summary": "python3 tools/rp.py turn --session 350"}, 350),
    _ev(4, "tool_result", {"id": "p1", "ok": True, "summary": "장면: 비 오는 포장마차"}, 350),
    _ev(5, "text", {"text": "*국자를 든 손이 멈춘다. 김이 오르는 어묵 국물 너머로 익숙한 얼굴이 보인다.*\n\n"
                            "\"…서연이? 너 맞지?\"\n\n*그가 어색하게 웃으며 옆 의자의 빗물을 소매로 훔친다.*\n\n"
                            "\"앉아. 십 년 만인데, 우산 하나는 여전히 작은 걸로 들고 다니네.\""}, 350),
    _ev(6, "turn_end", {"status": "ok", "duration_ms": 240000}, 350),
    # 둘째·셋째 턴 — 답이 달린 앞 말을 [✎ 수정]으로 고치는 장면(LEADER-1228·UX-374)
    _ev(7, "user", {"text": "\"우동 어때요? 국물이 끝내줘요.\"", "ooc": "손님이 우산을 두고 가게 해 줘"}, 350),
    _ev(8, "turn_start", {"model": "grok-4.7", "claude_session_id": "g350"}, 350),
    _ev(9, "text", {"text": "*그는 고개를 끄덕이고 젖은 우산을 의자에 기대 놓았다.*\n\n\"우동 좋지. 너도 하나 할래?\""}, 350),
    _ev(10, "turn_end", {"status": "ok", "duration_ms": 90000}, 350),
    _ev(11, "user", {"text": "\"저는 어묵 하나만요. 근데… 우산 두고 가실 거예요?\""}, 350),
    _ev(12, "turn_start", {"model": "grok-4.7", "claude_session_id": "g350"}, 350),
    _ev(13, "text", {"text": "*그가 우산을 힐끗 보더니 웃는다.*\n\n\"들켰네. 다음에 돌려받으러 올 핑계.\""}, 350),
    _ev(14, "turn_end", {"status": "ok", "duration_ms": 80000}, 350),
]
# 노바 대화(LEADER-889, UX-232): 세션 41 — 그리핀 팩 읽기 도구(MCP moonlet_nova) 줄 · 글 흐름 안의 세션 링크가 든 답
NOVA_EVENTS = [
    _ev(1, "user", {"text": "버튼 색 얘기했던 세션 찾아줘"}, 41),
    _ev(2, "turn_start", {"model": "claude-sonnet-5", "claude_session_id": "u41", "asked": "claude-sonnet-5"}, 41),
    _ev(3, "tool", {"id": "n1", "name": "mcp__moonlet_nova__find_sessions", "summary": "버튼 색"}, 41),
    _ev(4, "tool_result", {"id": "n1", "ok": True, "summary": "found 2"}, 41),
    _ev(5, "text", {"text": "버튼 색 얘기는 두 세션에 있어요.\n\n"
                            "- [앱 바 색 고치기](moonlet://griffin/3)에서 노바 버튼 그라데이션을 정했어요.\n"
                            "- [체크리스트 정렬](moonlet://griffin/7)에서는 완료 버튼 색을 잠깐 얘기했어요."}, 41),
    _ev(6, "turn_end", {"status": "ok", "duration_ms": 7000, "context_tokens": 12000, "context_window": 200000}, 41),
]

CATALOG = [
    {"id": "anthropic/claude-sonnet-5", "name": "Anthropic: Claude Sonnet 5", "context_length": 200000, "vision": True},
    {"id": "deepseek/deepseek-chat", "name": "DeepSeek: DeepSeek V3", "context_length": 163840, "vision": False},
    {"id": "google/gemini-2.5-flash", "name": "Google: Gemini 2.5 Flash", "context_length": 1048576, "vision": True},
    {"id": "meta-llama/llama-4-maverick", "name": "Meta: Llama 4 Maverick", "context_length": 1048576, "vision": True},
    {"id": "openai/gpt-4o-mini", "name": "OpenAI: GPT-4o-mini", "context_length": 128000, "vision": True},
    {"id": "qwen/qwen3-32b", "name": "Qwen: Qwen3 32B", "context_length": 40960, "vision": False},
]
MD_EVENTS = [
    _ev(1, "user", {"text": "지금 세션 잘동작하나? 너가 말하는게 너무 눈에 안들어오는데 왜지"}, 6),
    _ev(2, "text", {"text": MD_ANSWER}, 6),
    _ev(3, "turn_end", {"status": "ok", "cost_usd": 0.62, "duration_ms": 22000, "num_turns": 1,
                        "context_tokens": 74000, "context_window": 200000}, 6),  # 컨텍스트 63% 남음
]


# 예약 작업(DV-544): 매일(실행 기록 둘) · 평일(일시정지, 그리핀 대화에서 Claude가 만듦) · 15분마다(다른 레포, 아직 안 돎)
PREVIEW_FROM = datetime(2026, 11, 7, 10, 0)  # 스냅샷 그림이 날마다 바뀌지 않게 미리보기·다음 실행은 이 시각 기준
_NEXT = {"0 9 * * *": datetime(2026, 11, 8, 9, 0), "20 8 * * 1-5": datetime(2026, 11, 9, 8, 20),
         "*/15 * * * *": datetime(2026, 11, 7, 10, 15)}


def _sc(sid, repo, name, expr, when, prompt, runs=(), paused=False, model=None, effort=None, backend="claude"):
    return {"id": sid, "repo_id": repo, "repo_name": REPOS[repo - 1]["name"], "name": name, "cron": expr, "when": when,
            "prompt": prompt, "paused": paused, "model": model, "effort": effort, "backend": backend, "next_at": _NEXT[expr].timestamp(),
            "next_run": _NEXT[expr].strftime("%Y-%m-%d %H:%M"), "last_run": None, "runs": list(runs)}


SCHED_SESSION = {**_s(19, "⏰ 아침 커밋 요약", "idle", "어제 커밋 7개를 요약했어요", 3600, model="opus", effort="high"), "schedule_id": 1}
SCHEDULES = [
    _sc(1, 1, "아침 커밋 요약", "0 9 * * *", "매일 09:00",
        "어제 main에 들어간 커밋을 모아 무엇이 바뀌었는지 가족이 읽을 수 있게 다섯 줄로 요약해 줘. 서버·앱 배포가 있었으면 버전도 적어 줘.",
        runs=[{"id": 2, "schedule_id": 1, "session_id": 19, "manual": 0, "at": datetime(2026, 11, 7, 9, 0).timestamp(),
               "session_title": "⏰ 아침 커밋 요약", "session_status": "idle"},
              {"id": 1, "schedule_id": 1, "session_id": 1, "manual": 1, "at": datetime(2026, 11, 6, 21, 12).timestamp(),
               "session_title": "서버 시험 돌려 줘", "session_status": "closed"}],
        model="opus", effort="high"),
    _sc(2, 1, "출근 전 서버 점검", "20 8 * * 1-5", "평일 08:20", "운영 서버 /health와 어제 오류 로그를 보고 이상이 있으면 알려 줘.", paused=True),
    _sc(3, 2, "큐 확인", "*/15 * * * *", "15분마다", "이미지 생성 큐에 30분 넘게 멈춘 작업이 있는지 봐 줘.",
        model="gpt-6-luna", effort="medium", backend="codex"),  # Codex로 도는 예약(LEADER-701)
]


GIT_STATE = {"git": True, "branch": "main", "head": None, "branches": ["main", "fix/checklist-sort", "moonlet/3"], "changes": 0,
             "strict": False, "default": "main", "top": True}


def previews_fixture() -> list[dict]:
    """엔진 /v1/previews 꼴 미리보기 둘(최근 것 먼저): 공개 링크가 52분 남은 가계부 대시보드 · 제목·레포 없는 포트 3000.
    시각은 부를 때 기준(NOW는 모듈을 읽은 때라, 긴 시험 묶음 뒤에 쓰면 '10분 전'·'52분'이 밀린다)."""
    NOW = time.time()  # noqa: N806
    return [
        {"id": "k3f9a1b2", "session": 1, "session_title": "가계부 화면 만들기", "repo": "ledger-web", "title": "가계부 대시보드",
         "port": 5173, "url": "https://pv-k3f9a1b2.stella-forge.com", "app_link": "moonlet://preview?id=k3f9a1b2",
         "created": NOW - 600, "last_seen": NOW - 60, "expires_at": NOW + 41400, "websockets": 1, "down": False,
         "public_expires_at": NOW + 52 * 60 + 30, "public_url": "https://pv-k3f9a1b2.stella-forge.com/__moonlet/share?k=k1"},
        {"id": "77c0de55", "session": 2, "session_title": None, "repo": None, "title": "포트 3000", "port": 3000,
         "url": "https://pv-77c0de55.stella-forge.com", "app_link": "moonlet://preview?id=77c0de55", "created": NOW - 7200,
         "last_seen": NOW - 300, "expires_at": NOW + 36000, "websockets": 0, "down": False, "public_expires_at": None, "public_url": None},
    ]


class FakeEngine:
    """EngineClient와 같은 이름의 메서드. off=True면 모든 호출이 EngineOff."""

    def __init__(self, off: bool = False, backends=None, schedules=SCHEDULES):
        self.off = off
        self.calls: list[tuple] = []
        self.repos_ = list(REPOS)
        self.backends_ = BACKENDS if backends is None else backends
        self.schedules_ = None if schedules is None else list(schedules)
        self.waiting: dict[int, dict] = {}
        self.commands: dict[str, int] = {}
        self.rp_saved: list[dict] = []  # 롤플레이 세이브(DV-14883)
        self.rp_dir = {"기억": True, "마음": True, "반복 감시": True, "정리 주기": 1, "자율": True, "적극성": 3, "모르는 것": True,
                       "시간": True, "검수": True, "연출": True, "사건": "드물게", "묘사": "보통"}

    def _go(self, name, *args):
        self.calls.append((name, *args))
        if self.off:
            raise EngineOff("꺼짐")

    # 미리보기(AR-69, 엔진 api.py /v1/previews…). 기본은 없다 — 시험이 previews_에 PREVIEWS를 넣는다
    previews_: list = []

    def previews(self):
        self._go("previews")
        return [dict(p) for p in self.previews_]

    def _preview(self, pid):
        p = next((x for x in self.previews_ if x["id"] == pid), None)
        if p is None:
            raise EngineError("not_found", "그런 미리보기가 없어요. 닫혔을 수 있어요", 404)
        return p

    def preview_ticket(self, pid):
        self._go("preview_ticket", pid)
        p = self._preview(pid)
        n = sum(1 for c in self.calls if c[0] == "preview_ticket")  # 누를 때마다 새 표
        return {"ticket": f"t{n}", "expires_in": 60, "url": f"{p['url']}/__moonlet/open?t=t{n}"}

    def preview_public(self, pid, hours):
        self._go("preview_public", pid, hours)
        p = self._preview(pid)
        if not isinstance(hours, int) or not 1 <= hours <= 24:
            raise EngineError("bad_hours", "만료는 1~24시간 사이 정수로 골라야 해요", 400)
        p["public_expires_at"] = time.time() + hours * 3600
        p["public_url"] = f"{p['url']}/__moonlet/share?k=k-{pid}"
        return {"url": p["public_url"], "expires_at": p["public_expires_at"]}

    def preview_unshare(self, pid):
        self._go("preview_unshare", pid)
        p = self._preview(pid)
        p["public_expires_at"] = p["public_url"] = None

    def preview_close(self, pid):
        self._go("preview_close", pid)
        self.previews_ = [x for x in self.previews_ if x["id"] != self._preview(pid)["id"]]

    def repos(self, git=False, menu=None):
        """menu: 엔진처럼 기본은 롤플레이 레포(줄의 rp)를 빼고, roleplay면 그것만(AR-64)."""
        self._go("repos", *([menu] if menu else []))
        return [r for r in self.repos_ if bool(r.get("rp")) == (menu == "roleplay")]

    def add_repo(self, path, name):
        self._go("add_repo", path, name)
        if path.startswith("/Users/stella/srv"):
            raise EngineError("forbidden", "/Users/stella/srv 아래 폴더는 등록할 수 없어요(배포 클론 보호)", 400)
        repo = {"id": len(self.repos_) + 1, "name": name or path.rstrip("/").split("/")[-1], "path": path, "created_at": NOW}
        self.repos_.append(repo)
        return repo

    def delete_repo(self, repo_id):
        self._go("delete_repo", repo_id)

    # 소속 세션(#571 3단계) — 기본은 없다. 시험이 tf_module 세션을 넣는다(엔진처럼 목록 기본은 griffin만)
    scoped_: list = []

    def sessions(self, status=None, limit=50, repo_id=None, backend=None, scope=None, target=None, menu=None):
        """menu: 엔진처럼 griffin 소속 목록의 기본은 롤플레이 세션(요약의 menu)을 빼고, roleplay면 그것만(AR-64)."""
        self._go("sessions", status, *([scope] if scope else []), *([menu] if menu else []))
        rows = [s for s in [*SESSIONS, CHAT_SESSION, *self.scoped_] if status is None or (s["status"] == "closed") == (status == "closed")]
        rows = [s for s in rows if (repo_id is None or s["repo_id"] == repo_id)
                and (backend is None or (s.get("backend") or "claude") == backend)
                and (s.get("scope") or "griffin") == (scope or "griffin") and (target is None or s.get("target") == target)
                and ((scope or "griffin") != "griffin" or (s.get("menu") == "roleplay") == (menu == "roleplay"))]
        return rows[:limit]

    def backends(self):
        self._go("backends")
        if isinstance(self.backends_, Exception):  # 표를 모르는 옛 엔진
            raise self.backends_
        return self.backends_

    # 입력창 브랜치 칩(DV-608). git_: 레포 폴더 상태에 덮어쓸 값(예: {"strict": True, "changes": 2})
    git_: dict = {}

    def repo_git(self, repo_id):
        self._go("repo_git", repo_id)
        return {**GIT_STATE, "where": "repo", "busy": False, "strict": repo_id == 2, **self.git_}  # image-gen은 strict 레포

    def session_git(self, sid):
        self._go("session_git", sid)
        s = next((x for x in [*SESSIONS, CHAT_SESSION, OPENCODE_SESSION, GROK_SESSION, CODEX_SESSION] if x["id"] == sid), None)
        if s is None or s.get("backend") == "openrouter" or s.get("workspace") == "folder":
            return {"git": False}
        wt = s.get("workspace") == "worktree"
        return {**GIT_STATE, "strict": s["repo_id"] == 2, **({"branch": s["branch"]} if wt and s.get("branch") else {}), **self.git_,
                "where": "worktree" if wt else "repo", "busy": s["status"] in ("running", "queued"),
                "can_worktree": (s.get("backend") or "claude") == "claude" and not wt, "repo_id": s["repo_id"]}

    def git_op(self, sid, op, branch=""):
        self._go("git_op", sid, op, branch)
        return {**next(s for s in SESSIONS if s["id"] == sid), **({"branch": f"moonlet/{sid}"} if op == "worktree" else {"branch": branch})}

    def repo_switch(self, repo_id, branch):
        self._go("repo_switch", repo_id, branch)
        return self.repo_git(repo_id)

    def set_strict(self, repo_id, on):
        self._go("set_strict", repo_id, on)
        return self.repo_git(repo_id)

    def models(self, q="", limit=30):
        self._go("models", q, limit)
        hits = [m for m in CATALOG if not q or q.lower() in m["id"].lower() or q.lower() in m["name"].lower()]
        return {"default": CATALOG[1], "recent": [CATALOG[4], CATALOG[1]], "models": hits[:limit], "catalog": len(CATALOG)}

    def search(self, q, sessions):
        self._go("search", q, sessions)
        return {"2": "…첫 줄은 ‘# Moonlet — 작업 가이드’예요"} if "가이드" in q and 2 in sessions else {}

    def create_session(self, repo_id, text, files=None, **extra):
        self._go("create_session", repo_id, text, files or [], *([extra] if extra else []))
        cid = extra.get("cid")  # 엔진의 요청 ID 기록(#590)을 흉내 — 같은 ID면 앞 세션에 again
        if cid in self.commands:
            return {**SESSIONS[0], "id": self.commands[cid], "again": True}
        if cid:
            self.commands[cid] = 9
        return {**SESSIONS[0], "id": 9, "title": text[:40]}

    def command(self, key):
        self._go("command", key)
        if key not in self.commands:
            raise EngineError("not_found", "그 요청 번호로 연 것이 없어요", 404)
        return {"kind": "open_session", "session": {"id": self.commands[key]}, "at": 0}

    def stage(self, name, mime, data, size=None):
        self._go("stage", name, mime, *([size] if size is not None else []))
        return {"file_id": f"st_{len(self.calls)}-{name}", "name": name}

    def append(self, file_id, data):
        self._go("append", file_id, len(data))
        return {"file_id": file_id, "name": file_id.split("-", 1)[1]}

    def session(self, sid):
        self._go("session", sid)
        s = next((s for s in [*SESSIONS, MD_SESSION, WT_SESSION, TF_SESSION, MODEL_AFTER, CHAT_SESSION, TF_CARD_SESSION,
                              TF_ASK_SESSION, EFFORT_XHIGH, BASH_SESSION, GROK_SESSION, OPENCODE_SESSION, BG_SESSION, SCHED_SESSION,
                              TF_BAND_SESSION, TF_BAND_ASK_SESSION, LONG_SESSION, CODEX_SESSION, REGEN_FAIL_SESSION, SHELL_SESSION,
                              ASK_DONE_SESSION, LIMIT_WAIT_SESSION, *self.scoped_]
                  if s["id"] == sid), None)
        if s is None:
            raise EngineError("not_found", "그런 세션이 없어요", 404)
        live = (BG_LIVE if sid == BG_SESSION["id"] else LIVE) if s["status"] == "running" else None
        # regen: 엔진이 센 [다시 받기] 가능 여부(LEADER-641·642) — 가짜는 bash가 아닌 쉬는 세션이면 된다고 본다
        regen = s["status"] == "idle" and s.get("backend") != "bash"
        # edit: 내 말 [✎ 수정](LEADER-1228) — 그리핀·bash 아님·열린 세션(답 만드는 중이어도 true, 앱이 흐리게)
        edit = s["status"] != "closed" and s.get("backend") != "bash" and (s.get("scope") or "griffin") == "griffin"
        # rp_branch: 롤플레이 내 말 [⑂ 여기서 갈라 내기](DV-14883) — [✎ 수정]이 되는 롤플레이 세션(branch는 git 브랜치 이름)
        rp_branch = edit and s.get("menu") == "roleplay"
        return {"session": {**s, "regen": regen, "edit": edit, "rp_branch": rp_branch}, "live": live, "asks": ASKS.get(sid, []),
                "waiting": self.waiting.get(sid)}  # 답하는 중에 보낸 대기 말풍선(LEADER-656)

    def send_now(self, sid):
        self._go("send_now", sid)

    def cancel_waiting(self, sid, wid):
        self._go("cancel_waiting", sid, wid)
        items = (self.waiting.get(sid) or {}).get("items") or []
        item = next((w for w in items if w["id"] == wid), None)
        if item is None:
            raise EngineError("not_found", "이미 보냈거나 없는 메시지예요", 404)
        items.remove(item)
        return item

    def events(self, sid, limit=30):
        self._go("events", sid, limit)
        if sid == LONG_SESSION["id"]:
            return LONG_EVENTS[-limit:]
        if sid == 2:
            return [_ev(1, "user", {"text": "README 첫 줄 읽어 줘"}, 2), _ev(2, "text", {"text": "README 첫 줄은 ‘# Moonlet — 작업 가이드’예요"}, 2),
                    _ev(3, "turn_end", {"status": "ok", "cost_usd": 0.04, "duration_ms": 8200, "num_turns": 2,
                                        "context_tokens": 166000, "context_window": 200000}, 2),  # 17% — 주황
                    # 올린 파일·Claude가 고친 파일에는 [받기](P3)
                    _ev(4, "user", {"text": "README 맨 끝에 이 메모를 한 줄 더해 줘", "files": [
                        {"name": "메모.txt", "path": "/Users/stella/srv/moonlet/data/cc/uploads/2/1-메모.txt"}]}, 2),
                    _ev(5, "tool", {"name": "Edit", "summary": "/Users/stella/workspace/moonlet/README.md",
                                    "path": "/Users/stella/workspace/moonlet/README.md"}, 2),
                    # moonlet-files 스킬로 보낸 파일(DV-436)
                    _ev(6, "file", {"name": "변경 요약.html", "path": "/Users/stella/srv/moonlet/data/cc/outbox/2/1-변경 요약.html"}, 2)]
        if sid == 6:
            return MD_EVENTS[-limit:]
        if sid == 7:  # 붙여 넣은 대화 링크(DV-437): 내 말풍선 안에서 누른다. 새 주소는 이름으로, 옛 주소([글](주소))도 열린다(LEADER-661)
            return [_ev(1, "user", {"text": "체크리스트 정렬 고친 대화 참고해: moonlet://griffin/3"}, 7),
                    _ev(2, "text", {"text": "그 대화([그리핀 대화 #3](moonlet://admin.cc/session?s=3))에서 고친 정렬 기준을 홈 화면에도 맞췄어요."}, 7)]
        if sid == 8:
            return TF_EVENTS[-limit:]
        if sid == 10:
            return CHAT_EVENTS[-limit:]
        if sid == 11:
            return TF_CARD_EVENTS[-limit:]
        if sid == 13:
            return TF_ASK_EVENTS[-limit:]
        if sid == 20:
            return TF_BAND_EVENTS[-limit:]
        if sid == 21:
            return TF_BAND_ASK_EVENTS[-limit:]
        if sid == 15:
            return BASH_EVENTS[-limit:]
        if sid == BG_SESSION["id"]:
            return BG_EVENTS[-limit:]
        if sid == 16:
            return GROK_EVENTS[-limit:]
        if sid == 17:
            return OPENCODE_EVENTS[-limit:]
        if sid == 23:
            return CODEX_EVENTS[-limit:]
        if sid == 24:
            return REGEN_FAIL_EVENTS[-limit:]
        if sid == 25:
            return SHELL_EVENTS[-limit:]
        if sid == LIMIT_WAIT_SESSION["id"]:
            return LIMIT_WAIT_EVENTS[-limit:]
        if sid == 32:
            return TF_CHAT_EVENTS[-limit:]
        if sid == 41:
            return NOVA_EVENTS[-limit:]
        if sid == RP_PLAY["id"]:
            return RP_EVENTS[-limit:]
        if sid == 26:
            return ASK_DONE_EVENTS[-limit:]
        if sid == 5:
            return [_ev(1, "user", {"text": "이미지 썸네일 크기 맞춰 줘", "queued": True}, 5)]
        if sid == 1:  # 끝난 세션: 코드 블록(고정폭)·글 안 링크(DV-404)
            return [_ev(1, "user", {"text": "시험 어떻게 돌려?"}, 1),
                    _ev(2, "text", {"text": "서버 시험은 이렇게 돌려요.\n\n```\ncd server && uv run pytest\n```\n\n"
                                            "자세한 건 [CLAUDE.md](https://github.com/vulpeszerda/moonlet/blob/main/CLAUDE.md)에 있어요."}, 1),
                    # 컨텍스트 값이 붙기 전의 옛 턴(DV-429 전): 시간만
                    _ev(3, "turn_end", {"status": "ok", "cost_usd": 0.02, "duration_ms": 5100, "num_turns": 1}, 1)]
        return EVENTS[-limit:]

    def send(self, sid, text, files=None, cid=None, **extra):
        self._go("send", sid, text, files or [], *([cid] if cid else []), *([extra] if extra else []))
        return {"queued": False}

    def upload(self, sid, name, mime, data):
        self._go("upload", sid, name, mime)
        return {"file_id": f"1-{name}", "path": f"/Users/stella/srv/moonlet/data/cc/uploads/{sid}/1-{name}", "name": name}

    def stop(self, sid):
        self._go("stop", sid)

    def regenerate(self, sid):
        self._go("regenerate", sid)
        return {"ok": True, "fork": True}

    def edit(self, sid, seq, text, files=None, ooc="", cid=""):
        self._go("edit", sid, seq, text, list(files or []), ooc, cid)
        return {"ok": True, "fork": True}

    # 롤플레이 평행세계·디렉터 패널(DV-14883) — 엔진 rpsave.py와 같은 꼴. 세이브·디렉터 값은 이 가짜가 들고 있다
    def _rp_new(self, nid, turn):
        """갈라 낸 새 롤플레이 줄 — 열 수 있게 이 가짜의 세션에도 넣는다(에뮬레이터 찍기가 그 대화로 간다)."""
        row = {**RP_PLAY, "id": nid, "title": f"{RP_PLAY['title']} · 턴 {turn}에서"}
        self.scoped_ = [*(s for s in self.scoped_ if s["id"] != nid), row]
        return {"session": row, "turn": turn}

    def rp_branch(self, sid, seq):
        self._go("rp_branch", sid, seq)
        return self._rp_new(360, 1)

    def rp_saves(self, sid):
        self._go("rp_saves", sid)
        if sid == 352:  # 스냅샷 장면 "세이브 한 줄"(rp-saves)
            return {"saves": [{"id": "s1797300000000", "turn": 12, "head": "편의점 유리문 너머로 첫눈…", "at": 1797300000}],
                    "turn": 18, "busy": False, "title": "새벽 세 시의 편의점"}
        return {"saves": [s for s in self.rp_saved if not s.get("deleted")], "turn": 3, "busy": sid == 351, "title": "비 오는 포장마차"}

    def rp_save(self, sid):
        self._go("rp_save", sid)
        s = {"id": f"s17970000{len(self.rp_saved):05d}", "turn": 3, "head": "…서연이? 너 맞지?", "at": 1797408000 + len(self.rp_saved)}
        self.rp_saved.insert(0, s)
        return {"save": s}

    def rp_unsave(self, sid, save_id, undo=False):
        self._go("rp_unsave", sid, save_id, undo)
        s = next(s for s in self.rp_saved if s["id"] == save_id)
        s["deleted"] = not undo
        return {"save": s}

    def rp_load(self, sid, save_id):
        self._go("rp_load", sid, save_id)
        return self._rp_new(361, 3)

    def rp_director(self, sid, sets=None):
        self._go("rp_director", sid, *([sets] if sets else []))
        for k, v in (sets or {}).items():
            if k == "적극성" and v not in "12345":
                raise EngineError("rp_failed", "적극성은 1~5", 409)
            self.rp_dir[k] = int(v) if k in ("적극성", "정리 주기") else v if k in ("사건", "묘사") else v == "켬"
        if sid == 352:  # 스냅샷 장면 "자율·기억 끔"(rp-director-dim): 적극성·모르는 것이 흐린 판(issue #1103)
            return {"director": {**self.rp_dir, "자율": False, "기억": False}, "play": True, "title": "새벽 세 시의 편의점"}
        return {"director": dict(self.rp_dir), "play": True, "title": "비 오는 포장마차"}

    def stop_job(self, sid, job_id):
        self._go("stop_job", sid, job_id)
        return {"ok": True, "label": "find / -name codex"}

    def close(self, sid, worktree="keep"):
        self._go("close", sid, worktree)
        return {"worktree_removed": worktree == "remove" and not WORKTREES.get(sid, {}).get("changes")}

    def worktree(self, sid):
        self._go("worktree", sid)
        s = self.session(sid)["session"]
        wt = WORKTREES.get(sid) if s["worktree_path"] else None
        if wt is None:
            return {"path": None, "branch": s["branch"], "changes": [], "changes_count": 0, "ahead": 0}
        return {"path": s["worktree_path"], "branch": s["branch"], "changes": wt["changes"],
                "changes_count": len(wt["changes"]), "ahead": wt["ahead"]}

    def reopen(self, sid):
        self._go("reopen", sid)
        return {**self.session(sid)["session"], "status": "idle"}

    def answer(self, ask_id, choice):
        self._go("answer", ask_id, choice)
        return {}

    def dismiss(self, ask_id):
        self._go("dismiss", ask_id)
        return {}

    def tf_links(self, sid=None):
        self._go("tf_links", sid)
        return [x for x in TF_LINKS if sid is None or x["session_id"] == sid]

    # 예약(DV-544). 진짜 엔진과 끝에서 끝까지는 test_cc.test_schedule_screens_with_real_engine
    def schedules(self, repo_id=None):
        self._go("schedules", repo_id)
        if self.schedules_ is None:  # 예약 API를 모르는 옛 엔진 — 화면은 '예약 작업' 줄을 그리지 않는다
            raise EngineError("error", "엔진 오류 404", 404)
        return [s for s in self.schedules_ if repo_id is None or s["repo_id"] == repo_id]

    def schedule(self, schedule_id, runs=10):
        self._go("schedule", schedule_id)
        sc = next((s for s in self.schedules_ or [] if s["id"] == schedule_id), None)
        if sc is None:
            raise EngineError("not_found", "그런 예약이 없어요", 404)
        return sc

    def add_schedule(self, repo_id, fields):
        self._go("add_schedule", repo_id, fields)
        return {**SCHEDULES[0], **fields, "id": 9, "when": "매일 18:30"}

    def update_schedule(self, schedule_id, fields):
        """시험 서버(android-shot)에서 저장 뒤 상세에 바뀐 값이 보이게 이 가짜 엔진의 목록을 고친다."""
        self._go("update_schedule", schedule_id, fields)
        from moonlet_server.ccengine import cron
        old = self.schedule(schedule_id)  # 모듈의 SCHEDULES를 다른 시험과 함께 쓰니 바꾼 사본으로 갈아 끼운다
        sc = {**old, **fields, **({"when": cron.describe(fields["cron"])} if fields.get("cron") else {})}
        self.schedules_[self.schedules_.index(old)] = sc
        return sc

    def cron_preview(self, expr, n=5):
        self._go("cron_preview", expr)
        from moonlet_server.ccengine import cron  # 서버는 엔진을 import하지 않지만, 시험의 가짜 엔진은 같은 규칙을 빌린다
        try:
            raw = cron.parse(expr).raw
        except cron.CronError as e:
            raise EngineError("bad_cron", str(e), 400) from None
        gap = cron.min_gap_minutes(raw, PREVIEW_FROM)
        return {"cron": raw, "when": cron.describe(raw), "next": [d.timestamp() for d in cron.upcoming(raw, PREVIEW_FROM, n)],
                "min_gap": gap, "frequent": gap is not None and gap < 30}

    def rename(self, sid, title):
        self._go("rename", sid, title)
        return {**self.session(sid)["session"], "title": title}

    def seen(self, sid):
        self._go("seen", sid)
        return True

    def set_options(self, sid, fields):
        self._go("set_options", sid, fields)
        if fields.get("effort") not in (None, "", "low", "medium", "high", "xhigh", "max"):
            raise EngineError("bad_effort", "effort는 low·medium·high·xhigh·max 중 하나예요", 400)
        return next(s for s in [*SESSIONS, CHAT_SESSION, OPENCODE_SESSION, *getattr(self, "scoped_", [])] if s["id"] == sid)
