---
name: moonlet-image
description: 그림을 만듭니다(sfw 이미지 생성) — 앱 아이콘·UI 그래픽 후보, 실사 사진, 일러스트, 영어 글자 포스터·썸네일·배경. "아이콘 만들어 줘", "아이콘 후보", "그림 그려 줘", "이미지 뽑아 줘", "썸네일/배경/일러스트 만들어 줘"처럼 새 그림이 필요하면 SVG를 손으로 그리기 전에 이것을 쓰세요.
---

# moonlet-image

이 맥의 `image-gen` CLI(`~/workspace/image-gen`)로 그림을 만듭니다. 요청은 GPU 디스패처(작업을 줄 세우는 상시 프로세스)의 큐에 들어가고,
GPU는 디스패처가 켜고 끕니다. 어느 레포의 세션에서든 쓸 수 있습니다.

## 규칙 (집주인이 정함)
- **디스패처 큐로만** 만듭니다. `scripts/pod.sh`·`image-gen pod`·`worker`·`service`로 GPU Pod를 직접 켜거나 끄지 않습니다.
- **묻지 않고 만드는 것은 요청 하나에 8장까지**(아이콘 8장 약 $0.08). 장수 = **장면(설명) 수 × `-n`**. 다시 뽑기도 같은 요청이면 더해서 셉니다.
  넘으면 만들기 전에 `mcp__moonlet__ask_choice`로 장수와 이유를 묻습니다.
  - `-n`을 늘 적고 장면도 직접 줍니다 — `-n`을 빼면 장면마다 4장(레시피는 그 값)이고, 레시피에 장면을 안 주면 레시피의 장면이 모두 들어갑니다.
- 앱 아이콘 교체처럼 **눈에 띄는 변경은 비교 HTML을 보여 주고 집주인이 고른 뒤** 반영합니다. 만든 것만으로 파일을 바꾸지 않습니다.
- **sfw만.** 금칙어 검사(`guard.py`)와 안전 네거티브를 돌려 말하기·다른 워크플로로 피하지 않습니다. 실존 인물을 특정해 합성하지 않습니다.
  인물은 성인 나이를 적습니다(`in her late 20s`). 어려 보이거나 노출이 섞인 장은 보여 주지 말고 지웁니다(아래 "지우기").
- 아이콘 모델(Ideogram 4)의 가중치는 **비상업 라이선스**라 가족 전용 Moonlet 안에서만 씁니다. 밖에 공개·판매할 것에는 쓰지 않습니다.

## 고르기
| 원하는 것 | 명령의 앞부분 |
|---|---|
| 앱 아이콘·UI 그래픽 | `gen --recipe icon "<설명 한 줄, 한국어도 됨>" -n 8` |
| 사진 | `gen "<영어 장면>" --model photo -n 4` |
| 일러스트 | `gen "<영어 장면>" --model illust -n 4` |
| 영어 글자가 든 포스터·썸네일 | `gen --recipe poster "<글자를 따옴표로 적은 영어 장면>" -n 4` |

그 밖의 레시피·모델·프롬프트 주의점은 `~/workspace/image-gen/docs/models.md`와 `~/workspace/image-gen/.venv/bin/image-gen recipes`(장면 수 × 장수가 보임)를 봅니다.
`icon`은 설명 하나가 8장입니다 — 설명을 둘 주면 16장이라 먼저 묻습니다. 장면은 영어로 옮기고 무엇을 넣었는지 집주인에게 말합니다.
`icon` 말고는 디스패처가 GPU Pod를 켜고(약 4분) 30분 쉰 뒤 꺼서, 한 장만 만들어도 약 $0.5입니다. UI 그래픽은 `icon`을 먼저 봅니다.

## 만들기
몇 분 걸립니다(아이콘 8장 약 3~5분, 사진·일러스트는 GPU가 꺼져 있으면 첫 장까지 5분 넘게). 셸 제한에 끊기지 않게 뒤로 띄우고 나눠 봅니다.
`moon-icon`은 이 요청의 짧은 이름(영문)으로 바꿉니다.

1. 띄우고 작업 번호(`j_…`)가 나올 때까지만 봅니다.
```bash
nohup ~/workspace/image-gen/.venv/bin/image-gen gen --recipe icon "달 모양 앱 아이콘" -n 8 --name moon-icon > /tmp/image-gen-moon-icon.log 2>&1 &
for i in $(seq 1 20); do grep -qE 'j_|오류' /tmp/image-gen-moon-icon.log && break; sleep 5; done; tail -n 9 /tmp/image-gen-moon-icon.log
```
2. 끝날 때까지 되풀이합니다(한 번에 2분 아래).
```bash
for i in $(seq 1 20); do grep -qE '완료|오류|실패' /tmp/image-gen-moon-icon.log && break; sleep 5; done; tail -n 3 /tmp/image-gen-moon-icon.log
```
(로그는 `tail`로 봅니다 — OpenCode는 작업 폴더 밖 `cat`·`cp`를 거절합니다.) `완료 → <폴더>`가 나오면 끝입니다. 폴더는 `~/Pictures/image-gen/<시각>-<이름>/`입니다.

- **끊겼거나 로그가 멈췄으면 다시 만들지 말고 먼저 봅니다** — 명령이 죽어도 작업은 큐에서 계속 돕니다(다시 넣으면 돈이 두 번 듭니다).
  `~/workspace/image-gen/.venv/bin/image-gen jobs --json --limit 5`에 `queued`·`running`·`done`인 내 작업이 있으면 그것을 기다립니다:
  `~/workspace/image-gen/.venv/bin/image-gen show --json <j_…>`. 거기 없을 때만 다시 넣습니다.
- `실패`·`오류`는 그대로 알립니다. 한 번 다시 만들 때도 이미 나온 장수까지 8장에 셉니다.
- `GPU 디스패처가 멈춰 있어`가 나오면 만들지 않은 것입니다. 디스패처를 켜지 말고 집주인에게 알립니다.

## 보여 주기
- 결과 폴더: `p<장면>_s<seed>.png`(원본) · `sheet.png`(모아 보기) · `meta.json`. 아이콘은 `compare.html`(비교 페이지) · `icons/`(크기별 파일) · `check.json`(모서리 검사)도 있습니다.
- 먼저 **`sheet.png`를 Read로 열어** 요청과 맞는지, 보여 주면 안 되는 장이 없는지 봅니다. 작업 폴더 밖이라 읽기가 막히는 에이전트(OpenCode)는 아래처럼 보낸 뒤 돌아온 `path`를 읽습니다. 그림을 못 보는 모델이면 못 봤다고 말합니다.
- 집주인에게는 `moonlet-files`로 보냅니다(아이콘은 `compare.html`, 그 밖은 `sheet.png`나 고른 장):
```bash
python3 "$MOONLET_CC_TOOL" send-file ~/Pictures/image-gen/<폴더>/compare.html --name "아이콘 후보.html"
```
- 고른 장을 다시 뽑을 때는 파일 이름의 seed를 씁니다: `gen "<같은 장면>" -n 1 --seed <seed>`.
- 결과 세트는 Moonlet의 집주인 비공개 기록에도 보입니다.

## 지우기
`~/workspace/image-gen/.venv/bin/image-gen delete --json <폴더 이름> [<장 이름, 확장자 없이>]` — 휴지통으로 옮깁니다.
**내가 이 대화에서 만든 것 중 노출이 섞이거나 어려 보이는 장만** 지웁니다. 그 밖의 세트는 집주인이 지우라고 할 때만 지웁니다.
