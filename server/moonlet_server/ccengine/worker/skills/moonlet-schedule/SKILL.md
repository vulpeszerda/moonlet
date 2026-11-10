---
name: moonlet-schedule
description: 정해진 때에 같은 레포에 새 그리핀 세션을 그 프롬프트로 여는 예약을 등록·조회·삭제합니다. 반복(cron — "매일 아침 9시에 …", "매시간 점검")과 한 번("1분 뒤 …", "오늘 6시에 한 번 …") 둘 다 됩니다. 때가 되면 집주인에게 알리려면 프롬프트에 moonlet-notify를 쓰라고 적으세요.
---

# moonlet-schedule

이 세션은 **그리핀**(Moonlet 앱 안의 Claude·Codex 세션)입니다. 예약은 **이 세션의 레포**에 묶입니다.
때가 되면 세션 엔진이 `⏰ <이름>` 제목의 새 세션을 열고 예약 프롬프트로 돌립니다(기본은 이 세션의 에이전트·모델·effort를 이어받음).
**이 대화에 이어 쓰지 않습니다** — 늘 새 세션입니다.

```bash
# 한 번만(--in 지금부터 얼마 뒤 · --at 이 맥의 시각)
python3 "$MOONLET_CC_TOOL" schedule add --in 1분 --name "농담" --prompt '짧은 농담 하나를 지어, 셸에서 python3 "$MOONLET_CC_TOOL" notify "<농담>" --title "농담 한 스푼" 을 실행해 집주인에게 보내 줘(moonlet-notify)'
python3 "$MOONLET_CC_TOOL" schedule add --at "2026-11-10 18:00" --name "퇴근 알림" --prompt "…"
python3 "$MOONLET_CC_TOOL" schedule add --at 07:30 --name "아침 한 번" --prompt "…"   # 날짜가 없으면 다음에 오는 07:30
# 반복(cron)
python3 "$MOONLET_CC_TOOL" schedule add --cron "0 9 * * *" --name "일일 리포트" --prompt "어제 커밋을 요약해 줘"
python3 "$MOONLET_CC_TOOL" schedule list            # 이 레포의 예약
python3 "$MOONLET_CC_TOOL" schedule remove 3        # id로 삭제
```
`--cron`·`--in`·`--at` 중 **하나만** 줍니다.

## 다른 에이전트로(--backend · --model)
집주인이 "Codex로", "grok으로" 돌려 달라고 하면 `--backend`를 줍니다. 안 주면 이 세션의 에이전트로 돕니다.
```bash
python3 "$MOONLET_CC_TOOL" schedule add --cron "0 9 * * 1-5" --name "아침 점검" --prompt "…" --backend codex
python3 "$MOONLET_CC_TOOL" schedule add --in 10분 --name "한 번" --prompt "…" --backend kimi --model <모델 별칭>
```
- `--backend`: `claude` · `codex` · `grok` · `opencode` · `kimi`(레포에서 도는 에이전트만 — OpenRouter 채팅·bash는 예약이 없습니다).
- 다른 에이전트를 고르면 모델은 `--model`(없으면 그 에이전트 기본), 노력은 그 에이전트 기본입니다. 그 에이전트가 모르는 모델이면 거절됩니다.

## 한 번짜리(--in · --at)
- `--in`: `1분`, `30m`, `2시간`, `1h30m`, `1일`(분·시간·일, 섞어 써도 됨). `--at`: `YYYY-MM-DD HH:MM` 또는 `HH:MM`. 지난 시각·1년 넘게 뒤는 거절됩니다.
- 엔진은 **매분 0초**에 확인합니다. 그래서 정한 시각보다 **최대 1분 늦게** 돌 수 있습니다("1분 뒤"는 1~2분 뒤).
- **딱 한 번** 돕니다. 엔진이 다시 시작돼도 다시 돌지 않고, 그 시각에 엔진이 꺼져 있었으면 켜진 뒤 첫 분에 한 번 돕니다.
- 돈 뒤에도 목록에 `when: "한 번 · … · 끝남"`으로 남습니다(실행 기록을 볼 수 있게). 필요 없으면 `remove`로 지워도 됩니다.

## cron(5칸, 이 맥의 현지 시각)
```
분 0-59 · 시 0-23 · 일 1-31 · 월 1-12 · 요일 0-6(0·7 = 일요일)
```
`*`, `*/n`, `a-b`, `a-b/n`, `a,b,c`를 씁니다.

| cron | 뜻 |
|---|---|
| `0 9 * * *` | 매일 09:00 |
| `*/30 * * * *` | 30분마다 |
| `0 9 * * 1` | 매주 월요일 09:00 |
| `0 0 1 * *` | 매월 1일 00:00 |

- 엔진이 꺼져 있던 동안 지난 cron 시각은 건너뜁니다(밀린 것을 몰아 돌리지 않음).
- 30분보다 잦은 예약은 사용량을 많이 씁니다. 집주인이 그렇게 원할 때만 쓰세요.

## 공통
- 프롬프트는 **아무 맥락 없이** 시작하는 새 세션이 받습니다. 완결된 지시로 쓰세요.
- 예약이 돈 결과를 집주인에게 **알림으로** 알려야 하면("1분 뒤 알려 줘", "농담 알림") 프롬프트에 알림 **명령 자체**(`python3 "$MOONLET_CC_TOOL" notify "<내용>" --title "<제목>"`을 실행하라는 말)를 넣으세요. 스킬 이름만 적으면 새 세션이 명령을 실행하지 않고 "보냈다"고만 답할 수 있습니다(DV-697 실측).
- `add` → `{"ok": true, "schedule": {"id": ..., "next_run": ..., "once_at": ...}}`(`once_at`은 한 번짜리만). 이 세션에 등록 안내가 남습니다.
- 집주인은 앱의 그리핀 → '예약 작업' 화면에서 같은 예약을 보고·일시정지하고·지금 한 번 돌립니다(한 번짜리는 시각을 고칠 수 없어 지우고 새로 만듭니다). `list`의 `"paused": true`는 집주인이 멈춘 것이니 마음대로 지우거나 다시 만들지 마세요.
