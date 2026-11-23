---
name: moonlet-screen
description: 집주인이 Moonlet 앱에서 보고 있는(또는 그리핀으로 넘어오기 직전에 보던) 화면의 사진과 화면 정보(메뉴·SDUI route·params·노드 트리·화면 스택·기기)를 받습니다. 집주인이 "이 화면", "지금 보는 화면", "앱 화면 봐 줘"처럼 앱 화면을 가리키면 캡처를 올려 달라고 하지 말고 이것을 먼저 쓰세요.
---

# moonlet-screen

이 세션은 **그리핀**(Moonlet 앱 안의 Claude Code 세션)입니다. 집주인 기기의 Moonlet 앱 화면을 받아 봅니다.

```bash
python3 "$MOONLET_CC_TOOL" screen                 # 가장 최근에 쓴 기기, 알아서 고름(아래)
python3 "$MOONLET_CC_TOOL" screen --live          # 지금 화면을 찍는다(데스크톱에서 옆에 그리핀을 띄운 경우)
python3 "$MOONLET_CC_TOOL" screen --last          # 그리핀으로 넘어오기 직전에 보관한 화면(휴대폰)
python3 "$MOONLET_CC_TOOL" screen -d android      # 기기 고르기: 기기 id · 앞 4자 이상 · PC 이름 · 플랫폼(android|ios|desktop|web)
python3 "$MOONLET_CC_TOOL" screen devices         # 화면을 볼 수 있는 기기 목록(최근에 쓴 것부터)
```

## 받은 것 보기
- 성공: `{"ok": true, "image": "<PNG 경로>", "info": "<JSON 경로>", "device", "source", "at", "age_s", "screen", ...}`.
- **`image`를 Read 도구로 열어** 화면을 봅니다.
- `screen`: 메뉴(`menu`) · 화면 종류(`kind`: sdui = 서버 정의 화면, native = 앱 코드 화면) · `route`·`params` · 제목 · 메뉴별 화면 스택(`stacks`).
- SDUI 화면의 노드 트리는 `info` 파일의 `tree`에 있습니다(크니 Grep으로 필요한 노드만). `tree_source`: app = 앱이 보낸 것, server = 서버가 route·params로 다시 만든 것(앱이 그린 뒤 바뀐 내용은 다를 수 있음).
- `source`: live = 지금 찍음, snap = 그리핀으로 넘어오기 직전에 보관함(`age_s`초 전).
- 기본(옵션 없음)은 기기가 지금 그리핀 대화만 보이고 있으면 보관한 화면, 아니면 지금 찍은 화면입니다.

## 지킬 것
- 사진·정보 파일은 10분 뒤 지워집니다. 오래 남길 것이면 요약을 글로 남기세요(사진을 레포에 커밋하지 마세요).
- 집주인 계정 기기만 됩니다. 가족 기기 화면은 볼 수 없습니다.
- 실패하면 `detail`을 그대로 읽고 알립니다:

| 코드 | 뜻 · 할 일 |
|---|---|
| `no_device` | 화면을 보낸 기기가 없음 — 앱이 켜져 있고 새 버전인지 집주인에게 알림 |
| `no_snap` | 보관한 화면이 없음(10분 지남 등) — `--live`를 써 보거나, 집주인에게 그 화면을 한 번 열었다 오라고 부탁 |
| `offline` · `needs_update` | 기기가 꺼짐 · 앱이 화면 찍기를 모름(업데이트 필요) |
| `timeout` | 기기가 답하지 않음 — 한 번만 다시, 또 실패하면 알림 |
| `ambiguous` · `not_found` | `screen devices`로 보고 `-d`에 기기 id |
| `server_down` · `no_token` | Moonlet 서버 쪽 창구가 꺼져 있음 — 그대로 알림 |

- `MOONLET_CC_URL이 없다`가 나오면 그리핀 밖에서 도는 것이라 쓸 수 없습니다 — 그대로 알리세요.
