---
name: griffin-tf
description: 집주인이 일을 tf(moonlet tf·tftf 같은 모듈 팀)에 맡기라고 하거나, tf 보고·결정을 보거나 답하려 할 때 씁니다. mcp__moonlet_tf__send·show·inbox·answer·cancel 도구 사용법입니다.
---

# griffin-tf

이 세션은 **그리핀**(Moonlet 앱 안의 Claude Code 세션)입니다. tf에 맡긴 일의 보고·결정은 **이 대화로 돌아옵니다**.
아래 도구는 **이 세션 레포의 tf 인스턴스**로 갑니다(tftf 레포 세션 → tftf, tf 인스턴스가 아닌 레포 → moonlet tf).
다른 인스턴스로 보내려면 `instance`(예: `"tftf"`)를 주고, `tftf.LEADER-1`처럼 접두어가 붙은 번호는 그 인스턴스에서 읽습니다.
moonlet tf를 셸로 부르면(`taskforce human … send`) 엔진이 막습니다 — 아래 도구를 쓰세요.

| 도구 | 하는 일 |
|---|---|
| `mcp__moonlet_tf__send` | 지시 보내기. 확인 카드 없이 바로 갑니다 — 집주인에게 "보낼까요?" 묻지 말고 보내세요 |
| `mcp__moonlet_tf__show` | 티켓 하나 읽기(상태·담당·본문·결과·최근 스레드·첨부의 로컬 경로) |
| `mcp__moonlet_tf__inbox` | 집주인 답을 기다리는 보고·결정 목록 |
| `mcp__moonlet_tf__answer` | 결정 카드를 대화에 띄우기. **답은 집주인이 카드에서 고릅니다** — 대신 고르지 마세요 |
| `mcp__moonlet_tf__cancel` | 보낸 지시 취소. 대기 중이면 즉시 취소, 실행 중이면 취소 요청 기록 |

## 지시 쓰기 (send)
- `title`: 무엇을·왜 한 문장(80자까지). `body`: 맨 앞에 배경 1~3문장 → 할 일. ID·약어는 처음에 풀어 씁니다.
- 결정을 요청하면 질문 → 선택지(각각 무엇이 달라지나) → 추천과 근거 순서로.
- `files`: 집주인이 올린 파일의 `file_id`(업로드 안내의 파일 이름), 또는 이 세션 레포·worktree 안 경로. 10개까지.
- 보낸 뒤에는 무엇을 보냈는지(티켓 번호·제목·한 줄 요약) 대화에 짧게 남기세요.

## 지시 취소 (cancel)
- 집주인이 지시를 취소하면 `mcp__moonlet_tf__cancel`에 `ticket`과 선택 사항인 `reason`을 준다. 철회 지시 티켓을 새로 보내지 않는다.
- `status=cancelled`면 취소 완료다. `status=doing`·`cancel_requested=true`면 취소 요청만 기록된 것이므로 완료라고 말하지 않는다.

## 소식이 왔을 때
- "(Moonlet 안내) 이 대화에서 tf에 맡긴 일에 소식이 왔다"로 시작하는 턴이 옵니다. `show`로 읽고 3줄 안으로 요약하고 짚을 점을 말하세요.
- 결정 요청이면 `answer`로 카드를 띄우세요. 보내고 나서 결과를 기다리며 `show`를 되풀이하지 마세요 — 알아서 옵니다.
