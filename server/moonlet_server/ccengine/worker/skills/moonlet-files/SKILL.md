---
name: moonlet-files
description: 결과 파일(보고서·그림·내보낸 데이터 등)을 이 그리핀 세션으로 보내 집주인이 Moonlet 앱에서 [받기]로 내려받게 합니다. 레포 밖(/tmp 등)에서 만든 파일이나, 집주인에게 꼭 건네야 할 파일이 있을 때 쓰세요.
---

# moonlet-files

이 세션은 **그리핀**(Moonlet 앱 안의 Claude Code 세션)입니다. 아래 명령으로 파일을 보내면 세션 엔진이 파일을 복사해 두고,
앱 대화 화면에 `📎 <이름>` 줄과 [받기] 버튼이 나옵니다. 복사본을 보내므로, 보낸 뒤 원본을 지워도 됩니다.

```bash
python3 "$MOONLET_CC_TOOL" send-file /tmp/report.html
python3 "$MOONLET_CC_TOOL" send-file out/chart.png --name "주간 차트.png"   # 상대 경로는 지금 폴더 기준
```

- 성공: `{"ok": true, "name": ..., "path": ...}`. 실패: `{"ok": false, "error": ..., "detail": ...}` — detail을 읽고 고치세요.
- 한 파일 50MB까지. 비밀 폴더(`~/srv/moonlet/secrets`)와 `.git` 안 파일은 보낼 수 없습니다.
- 레포·worktree 안에서 Write·Edit로 만든 파일은 앱이 이미 [받기]를 붙이므로 따로 보낼 필요가 없습니다.
- 건네기만 할 임시 파일은 `/tmp`에 만들고 → 보내고 → 지우세요.
- `MOONLET_CC_URL이 없다`가 나오면 그리핀 밖에서 도는 것이라 쓸 수 없습니다 — 그대로 알리세요.
