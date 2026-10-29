---
name: moonlet-remote
description: Moonlet 데스크톱 앱이 깔린 Windows PC의 화면을 보고 마우스·키보드로 조종할 때 쓴다(moonlet-rc CLI). Windows PC를 직접 만져야 하는 일에만 쓰고, 맥미니 자체 작업에는 쓰지 않는다.
---

# Moonlet 원격 조종 (Windows PC)

맥미니에서 `moonlet-rc` 명령으로 Windows PC의 Moonlet 데스크톱 앱을 통해 화면을 찍고 누른다.
허용은 **그 PC에서 사람만 켤 수 있다**(Moonlet 창 메뉴 막대 "원격 조종"). 여기서는 켤 수 없다.

## 시작
```
moonlet-rc devices          # 온라인·허용 상태. "조종 가능"이어야 한다
```
- "기기에서 허용이 꺼져 있음"·"기기가 꺼져 있음"이면 조종하지 말고 사람에게 알린다(켜 달라고 명령을 적어 주지 말고, 무엇이 필요한지만).
- 기기가 여럿이면 모든 명령에 `-d <호스트 이름>`을 붙인다.

## 루프: 찍고 → 보고 → 하나 하고 → 다시 찍기
```
moonlet-rc shot             # 저장한 PNG 경로를 출력한다
```
1. 출력된 경로를 **Read 도구로 열어** 화면을 본다.
2. 동작 하나: `click X Y` · `type "글자"` · `key 조합` · `scroll X Y DY`.
3. 다시 `shot` → Read로 결과를 확인한다. 확인 없이 여러 동작을 이어 붙이지 않는다.

## 좌표
- 좌표는 늘 **기본 `shot`(전체 화면) 이미지의 픽셀 좌표**다. 앱이 화면 배율(125%·150% 등)을 알아서 맞춘다.
- 작은 글자는 `shot --region x,y,w,h`로 일부만 크게 찍는다. 이 그림은 **보기 전용**이다 — 그 그림의 좌표로 클릭하지 말고,
  출력에 나온 식 `(x + u*배율, y + v*배율)`으로 전체 좌표로 바꿔서 누른다.
- 마우스가 어디 있는지 모르겠으면 `shot --cursor`(커서 위치를 그림에 표시).

## 입력
- 한글·영어·긴 글은 `type "글자"`(클립보드 붙여넣기라 한글 입력기 상태와 상관없다). 최대 2000자.
- 단축키는 `key`: `enter` `esc` `tab` `ctrl+l` `ctrl+a` `win+r` `alt+f4` `alt+tab` `win+d` 등.
  이름: ctrl alt shift win enter esc tab backspace delete home end pageup pagedown up down left right f1~f12 a~z 0~9 space hangul.
- 프로그램 열기 예: `key win+r` → `shot` → `type notepad` → `key enter` → `shot`.

## 꼭 지킬 것
- **시간 초과("결과를 모름")면 같은 명령을 다시 보내지 않는다.** 먼저 `shot`으로 실제로 눌렸는지 본다(두 번 눌리는 사고 방지).
- 화면 위쪽 가운데의 '조종 중' 표시창과 그 **[끊기] 버튼은 누르지 않는다**(사람이 끊는 버튼이다).
- **비밀번호는 되도록 치지 말고 사람에게 넘긴다.** 꼭 쳐야 하면 `printf '%s' "$값" | moonlet-rc type --stdin --secret`
  (서버 기록에 글자 수만 남는다. Windows 클립보드 기록(Win+V)을 켜 둔 PC에는 남을 수 있다).
- 조종할 수 없는 화면: 잠금 화면, UAC(관리자 권한 확인 창), 관리자 권한으로 뜬 창. 이때는 사람에게 알린다.
- Moonlet 창이 닫혀 있으면 조종이 끊긴다(최소화는 괜찮다). Moonlet 창을 닫는 `alt+f4`를 Moonlet에 보내지 않는다.
- 끝나면 연 창을 정리한다(저장하지 않고 닫기 등). 무엇을 했는지는 `moonlet-rc log`로 볼 수 있다.

## 실패 메시지
| 메시지 | 할 일 |
|---|---|
| 기기에서 허용이 꺼져 있음 | 멈추고 사람에게 알린다 |
| 기기가 꺼져 있음 | PC가 꺼졌거나 Moonlet 창이 닫힘 — 사람에게 알린다 |
| 결과를 모름 — shot으로 다시 확인 | `shot`부터 |
| 로컬 창구에 연결 못 함 / 토큰 파일을 못 읽음 | 맥미니 Moonlet 서버에서 원격 조종이 꺼져 있음 — 사람에게 알린다 |
