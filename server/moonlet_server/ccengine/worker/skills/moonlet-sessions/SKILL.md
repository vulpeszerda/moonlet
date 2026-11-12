---
name: moonlet-sessions
description: 다른 그리핀 세션의 목록과 최근 대화(집주인 메시지·Claude 답)를 읽습니다. moonlet-spawn·moonlet-schedule로 연 세션의 결과를 확인하거나, 다른 세션에서 한 일을 이어받을 때, 집주인이 인용한 답(`[인용: … — 대화 #N m=M]`)이 지금 맥락에 없을 때 쓰세요. 읽기만 합니다.
---

# moonlet-sessions

이 세션은 **그리핀**(Moonlet 앱 안의 Claude Code 세션)입니다. 다른 세션은 읽기만 할 수 있습니다(메시지를 보내거나 멈추지 못함).

```bash
python3 "$MOONLET_CC_TOOL" sessions list                 # 최근 세션 30개: id·레포·제목·상태·마지막 줄
python3 "$MOONLET_CC_TOOL" sessions read 12 --limit 10   # 세션 12의 최근 메시지 10개(최대 50)
python3 "$MOONLET_CC_TOOL" sessions read 12 --answer 34  # 인용 `[인용: … — 대화 #12 m=34]`이 가리키는 답 하나(자르지 않음)
```

- 인용 표시가 이 대화를 가리키고 그 답(따옴표 안 글로 시작)이 맥락에 그대로 있으면 읽지 말고 그 답을 쓰세요. 맥락에 없을 때만 `--answer`로 읽습니다.

- `read`는 집주인 메시지(`user`)와 Claude 답(`text`)만 돌려줍니다. 글 하나는 4000자에서 자릅니다.
- 세션 상태: `running`(도는 중)·`queued`(차례 기다림)·`idle`(쉼)·`interrupted`(엔진 재시작으로 끊김)·`closed`(끝남).
