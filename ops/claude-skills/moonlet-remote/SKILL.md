---
name: moonlet-remote
description: Moonlet 데스크톱 앱이 깔린 Windows PC의 화면을 보고 마우스·키보드로 조종하거나 PowerShell 명령을 돌릴 때 쓴다(moonlet-rc CLI). Windows PC를 직접 만져야 하는 일에만 쓰고, 맥미니 자체 작업에는 쓰지 않는다.
---

# Moonlet 원격 조종 (Windows PC)

맥미니에서 `moonlet-rc` 명령으로 Windows PC의 Moonlet 데스크톱 앱을 통해 화면을 찍고 누른다.
허용은 **그 PC에서 사람만 켤 수 있다**(Moonlet 창 메뉴 막대 "원격 조종"). 여기서는 켤 수 없다.

## 시작
```
moonlet-rc devices          # 온라인·허용 상태. "조종 가능"이어야 한다
moonlet-rc info             # 사람이 지금 쓰는 중인지, 맨 앞 창, 잠금 화면인지
```
- "기기에서 허용이 꺼져 있음"·"기기가 꺼져 있음"이면 조종하지 말고 사람에게 알린다(켜 달라고 명령을 적어 주지 말고, 무엇이 필요한지만).
- 기기가 여럿이면 모든 명령에 `-d <호스트 이름>`을 붙인다.
- **사람이 쓰고 있으면 손대지 않는다.** `info`의 "판단: 사람이 N초 전에 입력함"이 2분 안이면 기다렸다 다시 본다
  (마지막 입력 시간은 사람·조종을 가리지 않아, 마지막 조종 입력보다 뒤에 입력이 있으면 사람이다). 영상 재생처럼 입력 없이 쓰는 것은 `shot`으로 본다.
- "보안 화면"(잠금 화면·UAC 확인 창)이면 조종할 수 없다 — 사람에게 알린다.

## 루프: 찍고 → 보고 → 하나 하고 → 다시 찍기
```
moonlet-rc shot             # 저장한 PNG 경로를 출력한다
```
1. 출력된 경로를 **Read 도구로 열어** 화면을 본다.
2. 동작 하나: `click X Y` · `type "글자"` · `key 조합` · `scroll X Y DY` · `drag X Y X2 Y2`.
3. 다시 `shot` → Read로 결과를 확인한다.
- 결과가 뻔한 짧은 묶음(프로그램 열기 등)은 `batch`로 한 번에 보내고 끝에 한 번만 찍는다:
  `moonlet-rc batch "key win+r" "wait 400" "type notepad" "key enter" "wait 1500" --shot`.
  중간에 실패하면 거기서 멈추고 뒤 단계는 보내지 않는다. 화면을 보고 판단해야 하는 단계는 batch에 넣지 않는다.

## 좌표
- 좌표는 늘 **기본 `shot`(전체 화면) 이미지의 픽셀 좌표**다. 앱이 화면 배율(125%·150% 등)을 알아서 맞춘다.
- 작은 글자는 `shot --region x,y,w,h`로 일부만 크게 찍는다. 이 그림은 **보기 전용**이다 — 그 그림의 좌표로 클릭하지 말고,
  출력에 나온 식 `(x + u*배율, y + v*배율)`으로 전체 좌표로 바꿔서 누른다.
- 마우스가 어디 있는지 모르겠으면 `shot --cursor`(그림에 표시) 또는 `info`(좌표).
- 주 모니터만 찍고 누를 수 있다. `devices`에 "모니터 N대"가 보이면 다른 모니터의 창은 `focus`로 불러오거나 `win+shift+left/right`로 옮긴다.

## 마우스
- `click X Y` · `--double` · `--triple`(줄·문단 선택) · `--right`(메뉴) · `--middle`.
- `click X Y --mods ctrl` (Ctrl+클릭 = 여러 개 고르기·새 탭), `--mods shift` (범위 선택).
- `drag X Y X2 Y2`: 끌어 놓기(창 옮기기·글자 범위 선택·슬라이더·파일 아이콘 옮기기).
- `scroll X Y DY`(+아래 −위), 가로는 `scroll X Y 0 --dx N`(+오른쪽).

## 키보드·글자
- 한글·영어·긴 글은 `type "글자"`(클립보드 붙여넣기라 한글 입력기 상태와 상관없다). 최대 2000자.
- 단축키는 `key`: `enter` `esc` `tab` `ctrl+l` `ctrl+a` `win+r` `alt+f4` `alt+tab` `win+d` 등.
  이름: ctrl alt shift win enter esc tab backspace delete insert home end pageup pagedown up down left right space
  f1~f24 a~z 0~9 hangul hanja capslock numlock scrolllock printscreen pause menu,
  문장 부호 minus equals comma period slash semicolon quote bracketleft bracketright backslash backquote(기호 그대로 `-` `=` `,` `.` `/` `;` `'` `[` `]` `\`도 된다),
  소리·재생 volumeup volumedown volumemute playpause nexttrack prevtrack(하나씩만).
- 누르고 있기: `key shift --hold 1000`(최대 5000ms).

## 창
- `moonlet-rc windows`: 창 목록(id · 프로그램 · 위치 · 제목, `*` = 맨 앞). 화면에 가려진 창도 보인다.
- `moonlet-rc focus 메모장` 또는 `focus <창 id>`: 그 창을 앞으로(최소화면 되살림). 제목·프로그램 이름이 여럿 맞으면 id로 고른다.

## 글자 읽기
- `moonlet-rc copy`: 지금 선택한 글자를 Ctrl+C로 복사해 출력한다. 화면 글자를 그림으로 읽는 것보다 정확하다.
  예: `click X Y --triple` 또는 `key ctrl+a` → `copy`. PC의 원래 클립보드는 되돌리고, 사람이 전에 복사한 것은 읽지 않는다.

## PowerShell
- `moonlet-rc ps "명령"`: PC에서 PowerShell 5.1로 돌리고 표준 출력·오류를 그대로 보여 준다. 종료 코드가 0이 아니면 CLI도 1로 끝난다.
  여러 줄은 `moonlet-rc ps --stdin < 파일` 또는 `printf '%s' "$스크립트" | moonlet-rc ps --stdin`.
- 제한 시간 기본 60초(`--timeout N`, 최대 600). 넘으면 PC가 그 명령과 자식 프로세스를 끝내고 그때까지의 출력을 준다.
  출력은 각각 앞 10만 자까지만 온다 — 긴 결과는 `| Select-Object -First 50`, `| Out-String -Width 200`처럼 줄여서 받는다.
- 화면을 찍어 글자를 읽는 것보다 정확하고 빠르다. 상태 확인(`Get-Process`, `Get-ChildItem`, `Get-Service`, 디스크·네트워크 정보)은 이것을 먼저 쓴다.
- **PC 상태를 바꾸는 명령(설치·삭제·설정 변경·재시작·종료·서비스 멈춤)은 그 일을 맡긴 티켓의 범위 안에서만** 쓴다. 범위 밖이면 하지 말고 보고한다.
- 창 없이 도는 명령이라 사람이 보지 못한다. 실행한 명령 원문과 종료 코드는 서버 기록(`moonlet-rc log`, 집주인 화면)에 남는다.
- 관리자 권한은 없다(UAC 창이 뜨는 명령은 안 된다). 입력을 기다리는 명령(`Read-Host`, 확인 질문)은 바로 실패한다 — `-Confirm:$false`·`-Force`를 쓰거나 그 일은 하지 않는다.
- 비밀 값을 명령에 넣지 않는다(기록에 그대로 남는다).
- 옛 앱(rc v2 이하)은 이 명령을 모른다("업데이트해야 함").

## 꼭 지킬 것
- **시간 초과("결과를 모름")면 같은 명령을 다시 보내지 않는다.** 먼저 `shot`으로 실제로 눌렸는지 본다(두 번 눌리는 사고 방지).
- 화면 위쪽 가운데의 '조종 중' 표시창과 그 **[끊기] 버튼은 누르지 않는다**(사람이 끊는 버튼이다).
- 명령을 돌릴 때는 `moonlet-rc ps`를 쓴다(사람 결정 UP-94). 명령 프롬프트·PowerShell·터미널 창을 열어 키 입력으로 명령을 치지 않는다 — 기록에 명령이 제대로 남지 않는다.
- **비밀번호는 되도록 치지 말고 사람에게 넘긴다.** 꼭 쳐야 하면 `printf '%s' "$값" | moonlet-rc type --stdin --secret`
  (서버 기록에 글자 수만 남는다. Windows 클립보드 기록(Win+V)을 켜 둔 PC에는 남을 수 있다).
- 파일을 저장·삭제하거나 PC 밖으로 보내는 일(메일·업로드)은 사람이 시킨 것만 한다.
- 조종할 수 없는 화면: 잠금 화면, UAC(관리자 권한 확인 창), 관리자 권한으로 뜬 창(입력이 무시된다). 이때는 사람에게 알린다.
- Moonlet 창이 닫혀 있으면 조종이 끊긴다(최소화는 괜찮다). Moonlet 창을 닫는 `alt+f4`를 Moonlet에 보내지 않는다.
- 끝나면 연 창을 정리한다(저장하지 않고 닫기 등). 무엇을 했는지는 `moonlet-rc log`로 볼 수 있다.

## 실패 메시지
| 메시지 | 할 일 |
|---|---|
| 기기에서 허용이 꺼져 있음 | 멈추고 사람에게 알린다 |
| 기기가 꺼져 있음 | PC가 꺼졌거나 Moonlet 창이 닫힘 — 사람에게 알린다 |
| 결과를 모름 — shot으로 다시 확인 | `shot`부터 |
| 기기의 Moonlet 앱이 이 명령을 모름 | PC의 Moonlet이 옛 버전 — `devices`의 rc 버전을 보고 그 버전이 아는 명령만 쓴다(v1: shot·click·type·key·scroll·move, v2: +drag·info·windows·focus·copy, v3: +ps) |
| N초 안에 끝나지 않아 PC에서 끝냄 | 같은 명령을 바로 다시 보내지 않는다. 출력을 보고 `--timeout`을 늘리거나 명령을 나눈다 |
| 복사된 글자가 없음 | 글자를 먼저 선택했는지 `shot`으로 본다 |
| 로컬 창구에 연결 못 함 / 토큰 파일을 못 읽음 | 맥미니 Moonlet 서버에서 원격 조종이 꺼져 있음 — 사람에게 알린다 |
