---
name: moonlet-ui
description: 답에 ```moonlet-ui 블록(카드·숫자 묶음·단계·버튼·사진 묶음·차트·그림)을 넣을 때 템플릿 고르기와 작성법. 블록을 쓰기 전에 먼저 읽으세요. 차트·그림(canvas)·자유형(tree)은 references/의 그 파일만 더 읽습니다.
---

# moonlet-ui

## 템플릿
템플릿을 먼저 씁니다: `{"template": "<이름>", "data": {…}}`.
  - `card`: `title`(60자) · `body`?(마크다운 500자) · `icon`? · `tone`?(`accent`·`success`·`warning`·`danger`·`info`) · `link`?{`label`,`url`}
  - `stats`: `items` 2~4개 [{`label`(10자), `value`(8자), `unit`?(4자), `note`?(10자), `tone`?}] · `title`? — 한 줄 2칸
  - `steps`: `items` 1~8개 [{`title`(60자), `detail`?(120자), `state`: `done`·`now`·`todo`}] · `title`?
  - `actions`: `items` 1~4개 [{`label`(20자), `icon`?, `do`: 명령 하나}]
  - `gallery`: `images` 2~8개 [{`url`(`https://` 또는 Moonlet 파일 주소), `caption`?(16자)}] · `title`? — 한 줄 3장
- 글자 수는 좁은 화면에서 한 칸에 보이는 길이입니다. 넘으면 잘려 보이니 짧게 씁니다.
- 색·간격은 이름(`accent`·`text_muted`·`md` 등)으로만 씁니다(hex 안 됨).
- 차트·그림은 다른 템플릿 안에 넣지 않습니다.
- 버튼 명령은 넷만 됩니다:
  `{"type":"open_url","url":"https://…"}`(또는 `moonlet://`) · `{"type":"copy","text":"…"}` ·
  `{"type":"navigate","route":"griffin/<번호>"}`(또는 `tf/<티켓 번호>`) · `{"type":"sheet","title":"…","body":[노드…]}`.

## 더 읽을 것
위 템플릿으로 안 되면 쓰려는 것의 파일만 Read로 엽니다(이 파일과 같은 폴더).
- 그래프(선·영역·막대·원·도넛) `chart`: `references/chart.md`
- 좌표로 그리는 그림(배치도 등) `canvas`: `references/canvas.md`
- 맞는 템플릿이 없을 때의 자유형 `tree`: `references/freeform.md`

## 최소 꼴
차트 `{"template":"chart","data":{"kind":"bar","labels":["6월"],"series":[{"name":"전기","values":[260]}]}}` · 그림 `{"template":"canvas","data":{"size":[100,64],"desc":"그린 것 설명","draw":[{"op":"rect","x":6,"y":6,"w":40,"h":15,"fill":"chart_1"}]}}` — 늘 ```` ```moonlet-ui ```` 코드 블록 안에(`json` 블록은 앱이 안 그림), 색은 `chart_1`~`chart_6` 같은 이름만(hex 안 됨).
