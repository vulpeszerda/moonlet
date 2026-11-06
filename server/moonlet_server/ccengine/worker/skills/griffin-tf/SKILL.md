---
name: griffin-tf
description: 집주인이 Moonlet 개선 일을 moonlet tf(Moonlet을 고치는 모듈 팀)에 맡기라고 하거나, tf 보고·결정을 보거나 답하려 할 때 씁니다. mcp__moonlet_tf__send·show·inbox·answer 도구 사용법입니다.
---

# griffin-tf

이 세션은 **그리핀**(Moonlet 앱 안의 Claude Code 세션)입니다. moonlet tf에 맡긴 일의 보고·결정은 **이 대화로 돌아옵니다**.
셸로 `taskforce human … send`를 부르면 엔진이 막습니다 — 아래 도구만 쓰세요.

| 도구 | 하는 일 |
|---|---|
| `mcp__moonlet_tf__send` | 지시 보내기. 확인 없이 바로 갑니다(잘못 보냈으면 집주인이 '지시 취소'로 되돌립니다) |
| `mcp__moonlet_tf__show` | 티켓 하나 읽기(상태·담당·본문·결과·최근 스레드·첨부의 로컬 경로) |
| `mcp__moonlet_tf__inbox` | 집주인 답을 기다리는 보고·결정 목록 |
| `mcp__moonlet_tf__answer` | 결정 카드를 대화에 띄우기. **답은 집주인이 카드에서 고릅니다** — 대신 고르지 마세요 |

## 지시 쓰기 (send)
- `title`: 무엇을·왜 한 문장(80자까지). `body`: 맨 앞에 배경 1~3문장 → 할 일. ID·약어는 처음에 풀어 씁니다.
- 결정을 요청하면 질문 → 선택지(각각 무엇이 달라지나) → 추천과 근거 순서로.
- `files`: 집주인이 올린 파일의 `file_id`(업로드 안내의 파일 이름), 또는 이 세션 레포·worktree 안 경로. 10개까지.
- 보내면 결과의 `ticket`(예: `LEADER-12`)을 집주인에게 한 줄로 알려 주세요.

## 소식이 왔을 때
- "(Moonlet 안내) 이 대화에서 tf에 맡긴 일에 소식이 왔다"로 시작하는 턴이 옵니다. `show`로 읽고 3줄 안으로 요약하고 짚을 점을 말하세요.
- 결정 요청이면 `answer`로 카드를 띄우세요. 보내고 나서 결과를 기다리며 `show`를 되풀이하지 마세요 — 알아서 옵니다.
