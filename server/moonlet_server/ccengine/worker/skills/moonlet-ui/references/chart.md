## 차트(`chart`)
- `chart`: `kind`(`line`·`area`·`bar`·`hbar`·`pie`·`donut`) · `labels` · `series` 1~6개 [{`name`(둘 이상이면 꼭), `values`(숫자·`null`, 수는 `labels`와 같게), `color`?}] · `title`?(60자) · `unit`?(4자) · `stacked`?(`bar`만). 선·영역 60개, 막대 12개까지(앞이 잘림), 원·도넛은 첫 묶음만 여섯 조각(나머지는 '기타')
  `{"template":"chart","data":{"kind":"line","title":"우리집 에너지","unit":"kWh","labels":["6월","7월","8월"],"series":[{"name":"전기","values":[260,330,312]},{"name":"가스","values":[60,50,48]}]}}`
- 차트 색은 `chart_1`~`chart_6`·`success`·`warning`·`danger`만.
