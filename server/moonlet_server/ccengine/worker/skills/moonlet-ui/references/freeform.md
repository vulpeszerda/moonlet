## 자유형(`tree`)
- 맞는 템플릿이 없을 때만 `{"tree": <SDUI 노드>}` 자유형을 쓰고, 그 안에도 `{"type": "template", "template": …, "data": …}` 노드를 섞어 씁니다.
- 가로 줄(`row`)에 나란히 둔 카드는 높이가 저절로 맞춰집니다.
- 진행률은 `{"type":"row","align":"center","spacing":"sm","children":[{"type":"progress","value":0.8,"weight":1},{"type":"text","text":"80%","style":"label_medium","color":"text_muted"}]}`처럼 글을 옆에 붙입니다.
