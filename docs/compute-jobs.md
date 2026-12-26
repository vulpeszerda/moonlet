# 범용 작업 프로토콜 — 데스크톱 PC를 계산 작업자로 빌려 쓰기

맥미니(Moonlet 서버)에 계산이 모자랄 때, Moonlet 데스크톱 앱이 깔린 가족 PC에 작업을 맡기고 결과를 돌려받는 방식이다.
집주인 지시 moonlet.LEADER-1480(2026-12-26, 그리핀 대화에서 "범용작업"을 고름). 1차 구현은 서버 작업 큐 + 데스크톱 실행기 + `ffmpeg` 한 종류.

- 서버: `server/moonlet_server/compute.py`(큐·상태·배정) · `routers/compute.py`(파일 길) · 표 `compute_jobs`(새 빈 표) · 시험 `tests/test_compute.py`
- 앱: `client/shared/core/.../compute/ComputeWorker.kt`(프로토콜) · `client/apps/desktop/.../DesktopComputeHost.kt`(Windows 실행기) · 시험 `ComputeWorkerTest`·`DesktopComputeHostTest`

## 1. 한눈에

```mermaid
sequenceDiagram
    participant C as 서버 코드(부르는 쪽)
    participant S as Moonlet 서버(작업 큐)
    participant P as 데스크톱 앱(PC)
    P->>S: job_hello (스위치 켜짐 · 한가함 · 아는 종류 ffmpeg)
    C->>S: submit(kind=ffmpeg, preset, 입력 파일, sfw)
    S->>P: job_offer (id · kind · params · 입력/결과 주소 · 토큰)
    P->>S: job_claim
    P->>S: GET 입력 (X-Job-Token)
    loop 15초마다
        P->>S: job_progress (heartbeat, 임대 연장)
    end
    P->>S: PUT 결과 (X-Job-Token)
    P->>S: job_result (크기 · sha256)
    S-->>C: wait() → done, output_path()
```

## 2. 방법 후보 판정

그리핀이 낸 후보를 검토한 결과다.

| 후보 | 판정 | 이유 |
|---|---|---|
| rc를 다시 쓰지 않고 같은 웹소켓에 작업 전용 메시지 | **채택** | rc는 줄을 세우지 않고 결과가 안 오면 "모름"으로 끝난다(`rc.py`). 작업은 줄·회수·재시도가 필요해 성질이 다르다. 연결·인증은 이미 있는 `/ws`를 그대로 쓴다. |
| pull 방식(기기가 능력·한가함을 알리고 받아 감) | **수정 채택** | 기기가 `job_hello`로 "맡을 수 있음"을 알리고(pull의 핵심), 서버가 그 기기에만 `job_offer`를 보낸다. 기기가 매번 폴링하지 않아도 되고, 배정 규칙이 서버 한 곳에 모인다. 기기는 `job_reject`로 거절할 수 있다. |
| 작업마다 임대(lease) + heartbeat, 끊기면 회수해 다른 곳에서 | **채택** | 임대 60초, `job_progress`가 올 때마다 연장. 끊기거나 임대가 끝나면 줄로 되돌려 다른 PC에 맡긴다(`max_attempts`까지, 기본 3). |
| `kind` 화이트리스트, 임의 코드 실행 없음 | **채택** | 1차는 `ffmpeg` 하나. `whisper`·`gradle_test`·`comfy_sdxl`은 PC 설치 결정(10절) 뒤에 같은 틀로 더한다. |
| "계산 나눠 주기" 스위치 기본 꺼짐 · 사람이 쓰면 즉시 멈추고 반납 · 작업 중 절전 막기 | **채택** | 5절. |
| Wake-on-LAN으로 밤에 몰아 처리 | **보류** | `wake.py`가 이미 있지만, 밤에 PC를 켜는 것은 가족 PC 사용 방식을 바꾸는 일이라 집주인 결정(10절 C)으로 둔다. 다시 볼 조건: 작업이 `expired`(맡을 PC 없음)로 끝난 일이 일주일에 3건 이상 생기면. |
| 큰 파일: 집 네트워크 안 HTTP 직접 전송 | **채택(형태 수정)** | 주소를 상대 경로로 주므로 앱이 지금 쓰는 서버 주소로 붙는다. 집 Wi-Fi면 이미 집 안 주소(AR-36)라 따로 만들 것이 없다. PC끼리 직접 주고받는 길은 만들지 않는다(필요해질 때). |
| 모델 미리 받아 두기 | **보류** | GPU 작업(`comfy_sdxl`)·`whisper`에 필요. 설치 범위 결정(10절 B) 뒤. |
| RunPod 경로를 대비책으로 남김 | **채택** | 6절. 그림·영상은 지금처럼 `media-gpu` 디스패처 → RunPod. 이 큐는 그 길을 바꾸지 않는다. |
| Ray·Dask | **거절** | Windows 지원이 약하고, 우리 로그인·권한(집주인 계정 기기만)을 따로 붙여야 하며, 가족 PC에 파이썬 런타임을 깔아야 한다. 우리 규모(PC 한두 대, 작업 몇 건)에는 지금 큐로 충분하다. |

## 3. 프로토콜 (웹소켓 `/ws`, 버전 1)

기기 → 서버

| 프레임 | 칸 | 뜻 |
|---|---|---|
| `job_hello` | `version` `enabled` `paused` `kinds[]` `slots` `host` | 맡을 수 있는지. 연결마다, 바뀔 때마다. |
| `job_claim` | `id` | 제안을 받음 → `running`, 임대 시작 |
| `job_reject` | `id` `reason` | 안 받음 → 다시 줄로(시도 수 안 셈) |
| `job_progress` | `id` `pct` | heartbeat. 임대의 1/4(15초)마다 |
| `job_result` | `id` `ok` `output{size,sha256}` 또는 `error{code,message}` | 결과 파일은 먼저 PUT으로 올린다 |

서버 → 기기

| 프레임 | 칸 |
|---|---|
| `job_offer` | `id` `kind` `params` `input{url,size,sha256,name}` `output{url}` `token` `lease_s` |
| `job_cancel` | `id` `reason` (`lease`·취소 등) — 기기는 돌던 일을 멈추고 결과를 보내지 않는다 |

`error.code`가 `paused`·`disabled`·`shutdown`이면 "기기가 돌려준 것"이라 시도 수로 세지 않는다. 그 밖(`tool_missing`·`tool_failed`·`bad_input` 등)은 한 번 실패로 센다.
모르는 프레임은 양쪽 다 무시한다 — 옛 앱은 `job_offer`를 모르므로 `job_hello`도 보내지 않고, 서버는 그 기기에 작업을 주지 않는다.

## 4. 상태 전이

```mermaid
stateDiagram-v2
    [*] --> queued: submit
    queued --> offered: 맡을 PC에 job_offer
    offered --> running: job_claim
    offered --> queued: job_reject · 15초 안에 claim 없음 · 스위치 끔/멈춤
    running --> done: job_result ok + 해시 맞음
    running --> queued: 임대 끝남 · 끊김 · 실패(시도 남음) · 돌려줌(paused)
    running --> failed: 실패·회수가 max_attempts에 닿음 · kind 최대 시간 넘음
    queued --> expired: wait_s 안에 맡을 PC 없음
    queued --> cancelled: cancel()
    offered --> cancelled: cancel()
    running --> cancelled: cancel() → job_cancel
```

- 서버가 다시 켜지면 `offered`·`running`은 `queued`로 돌린다(시도 수 안 셈). 토큰은 메모리에만 있어 옛 임대는 자동으로 무효다.
- 끝난(`done`·`failed`·`expired`·`cancelled`) 작업의 파일은 24시간 뒤 지운다. 표의 줄은 기록으로 남는다.

## 5. 스케줄링 — 어느 PC에 맡길지

맡을 수 있는 기기 = 연결 중 · **집주인 계정** · `desktop` · `job_hello`가 켜짐이고 멈춤 아님 · 그 kind를 앎 · 빈 자리(`slots`, 1차는 1) 있음.
가족 다른 사람 계정으로 로그인한 PC는 1차에서 빼 둔다(rc와 같은 기준). 넓히려면 집주인 결정(10절 D).

- 순서: 오래된 작업부터. 기기는 맡은 수가 적은 쪽 → 최근에 알린 쪽.
- 한가함(앱이 판단): 키보드·마우스 입력이 **5분** 없으면 맡는다. 작업 중 입력이 **2초** 안에 있으면 사람이 돌아온 것 → 바로 멈추고 `job_result(paused)`로 돌려준다. 다시 5분 쉬면 다시 맡는다.
  입력 시간을 모르는 플랫폼(macOS 앱 등)은 맡지 않는다 — 그래서 1차 실행기는 Windows만.
- 작업 중에는 `SetThreadExecutionState`로 절전에 들지 않게 한다(화면 끄기는 막지 않는다). 끝나면 원래대로.

대비책(PC를 못 쓸 때)
- 부르는 쪽이 `wait_s`(기본 30분)를 정한다. 그 안에 맡을 PC가 없으면 `expired` → 부르는 쪽이 맥미니에서 직접 돌리거나(CPU 작업) RunPod으로 보낸다(GPU 작업, 지금의 `media-gpu`).
- 큐가 대비책을 스스로 고르지 않는다. 작업마다 대비책이 다르고(맥미니 CPU·RunPod 비용), 부르는 쪽이 이미 그 길을 알고 있어서다.

## 6. 파일 이동

- 파일은 웹소켓에 싣지 않는다. 입력은 `GET /api/compute/jobs/{id}/input`, 결과는 `PUT /api/compute/jobs/{id}/output`.
- 인증은 `X-Job-Token` — `job_offer`마다 새로 만들고, 그 작업의 **지금 임대에만** 맞는다. 회수·끝나면 바로 안 맞는다. 로그인 토큰을 쓰지 않는 까닭: 임대를 쥔 기기만 그 작업 파일을 다루게 하려고.
- 무결성: 기기는 받은 입력의 sha256을 `job_offer`의 값과 맞춰 보고, 서버는 올라온 결과의 크기·sha256을 `job_result`와 맞춰 본다. 다르면 실패로 세고 다시 맡긴다.
- 주소가 상대 경로라, 집 Wi-Fi에서는 집 안 주소(AR-36)로 바로 오간다. 집 밖이면 Cloudflare를 거친다.
- 한도: 결과 4GB. 서버 작업 폴더는 `releases_dir` 옆 `compute-jobs/`(server.env 새 줄 없음).

## 7. 보안

- **임의 코드·명령줄 없음**: 서버는 `kind`와 그 kind가 받는 값만 보낸다(`ffmpeg`는 `preset` 이름과 `at` 숫자). 실제 명령줄은 **앱 안의 표**(`FfmpegPresets`)가 만든다. 서버가 뚫려도 PC에서 정해진 변환 말고는 못 돌린다.
- 서버도 `submit`에서 kind·params를 다시 검사한다(모르는 kind·preset·남는 칸은 거절).
- 앱은 입력·결과 주소가 `/api/compute/`로 시작할 때만 받는다(다른 곳으로 파일을 보내게 만들 수 없게).
- 작업마다 새 임시 폴더(앱 데이터 `compute-tmp/<id>`)에서 돌리고, 끝나면(실패·취소여도) 통째로 지운다.
- 스위치는 기본 꺼짐이고 **PC 앞 사람만** 켠다. 서버는 켤 수 없다(rc 허용과 같은 원칙).

### nsfw 처리 — 집주인이 고를 항목

1차 구현은 결정 전까지 **sfw가 아닌 작업은 PC에 내주지 않는다**(`submit`이 `sfw`를 꼭 받고, 큐가 `sfw=False`를 걸러 낸다). 결정이 나면 이 한 줄을 바꾼다.

| | A. 임시 폴더에서 돌리고 바로 지움 | B. PC에는 sfw만 (추천) |
|---|---|---|
| 가족 PC 디스크 | 작업 중 몇 분~몇십 분 임시 파일이 있다. 끝나면 지우지만 휴지통을 거치지 않는 삭제라 복구 도구로는 흔적이 남을 수 있다. | nsfw 파일이 PC에 오지 않는다. |
| 모델 파일 | nsfw 그림 생성(`comfy_sdxl`)을 맡기려면 그 모델(수 GB)을 PC에 받아 둬야 한다 — 가족 누구나 볼 수 있는 폴더에 남는다. | nsfw 모델을 PC에 두지 않는다. |
| 쓸 수 있는 작업 | 모든 작업. | nsfw 작업은 지금처럼 RunPod(`media-gpu`)·맥미니로. PC는 sfw만. |
| 사람이 PC를 쓰다 마주칠 위험 | 작업 중 화면에는 안 뜨지만, 폴더를 열면 보일 수 있다. | 없음. |

추천: **B**. 가족이 같이 쓰는 PC에 남을 수 있는 것을 처음부터 없애는 쪽이 단순하고, nsfw 작업은 이미 RunPod 길이 있어 잃는 것이 적다.

## 8. 1차 구현 범위

- `ffmpeg` 한 종류, preset 넷: `audio_wav16k`(음성 인식 앞 단계, 모노 16kHz) · `audio_m4a` · `video_720p` · `thumb_jpg`(`at`초 장면).
  `whisper`가 아니라 `ffmpeg`를 고른 까닭: whisper는 모델 파일(수백 MB~수 GB)을 PC에 받아 둬야 해 설치 결정(10절)이 먼저다. ffmpeg는 명령이 정해져 있어 화이트리스트로 묶기 쉽다.
- ffmpeg는 **설치하지 않는다**. PATH나 앱 폴더 옆 `tools/`에 있을 때만 `kinds`에 `ffmpeg`를 알린다. 없으면 앱은 "도구 없음"으로 멈춤 상태다.
- 부르는 쪽 API(서버 코드 안): `app.state.compute.submit(kind, params, 입력 경로, sfw=, origin=, wait_s=, max_attempts=)` → id · `await wait(id, timeout)` · `output_path(id)` · `cancel(id)` · `recent()` · `workers()`.
  이번에는 큐를 쓰는 기능을 붙이지 않았다 — 첫 사용처가 생길 때 붙인다(층 규칙 3절).
- 시험: 서버는 가짜 데스크톱 기기가 웹소켓·파일 길로 처음부터 끝까지(배정·임대 회수·끊김·다른 PC로 이동·돌려줌·해시 불일치·취소·재시작). 앱은 가짜 호스트로 프로토콜, 가짜 서버 + 가짜/진짜 ffmpeg로 실행기.

## 9. 데스크톱 앱 화면 — 요구만 (화면 설계·구현은 /UX)

1차 앱 코드에는 화면이 없다. 스위치가 기본 꺼짐이라 화면이 붙기 전에는 아무 작업도 맡지 않는다.

요구
- "계산 나눠 주기" 스위치(기본 꺼짐). 켜고 끄는 것은 이 PC에서만. 끄면 도는 작업을 바로 돌려준다.
- 작업 중임이 늘 보여야 한다(창 제목 또는 작업 표시줄 근처 — rc의 '조종 중' 띠처럼). 무엇을 하는지(kind)와 진행 %.
- 멈춤 이유가 보여야 한다(사람이 PC를 씀 · 도구 없음).
- 사람이 키보드·마우스를 쓰면 즉시 멈춘다 — 화면이 따로 묻지 않는다.

앱이 화면에 줄 상태(`ComputeWorker.status`)

| 상태 | 값 | 뜻 |
|---|---|---|
| 꺼짐 | `Off` | 스위치 꺼짐(기본) |
| 멈춤 | `Paused(reason)` | 켜짐이지만 맡지 않음. reason: `사람이 PC를 씀` · `도구 없음` · `사용 여부를 모름` |
| 대기 | `Waiting` | 켜짐, 작업을 기다림 |
| 작업 중 | `Working(jobId, kind, percent)` | 작업을 돌리는 중 |

서버에서 받을 수 있는 값(관리 화면을 만들 때): `workers()` = 기기마다 `host`·`enabled`·`paused`·`kinds`·`running`·`eligible`, `recent()` = 작업마다 `kind`·`state`·`progress`·`device_id`·`attempts`·`error_code`·`error_message`·`created_at`.

## 10. 집주인이 고를 항목

**A. nsfw 처리** — 7절 표. 추천 B(PC에는 sfw만).

**B. PC 설치 범위**

| 안 | PC에 생기는 것 | 쓸 수 있는 작업 | 비고 |
|---|---|---|---|
| B1. 앱 업데이트로 실행기만 | Moonlet 앱 코드만(스위치 기본 꺼짐) | 이미 PC에 있는 도구로 되는 것. 지금 PC에 ffmpeg가 없으면 사실상 없음 | 앱 배포 한 번 |
| B2. B1 + ffmpeg·whisper 도구 설치 (추천) | ffmpeg(약 100MB), whisper 실행 파일 + 모델(small 약 500MB) | 영상·소리 변환, 음성 → 글 | 설치는 DV가 rc로, 버전 고정 |
| B3. B2 + GPU 모델 받아 두기 | 그림 모델(SDXL 약 7GB) + ComfyUI | 그림 생성(sfw) | PC GPU 사양 확인 뒤(별도 ops 티켓) |

추천: **B2**. 앱만 깔면(B1) 맡길 일이 거의 없고, B3는 GPU 사양 확인 결과를 보고 따로 정하는 것이 맞다.

**C. 밤에 PC를 켜서 처리(Wake-on-LAN)** — 켜면 밤사이 쌓인 작업을 PC가 처리하지만 PC가 스스로 켜진다. 추천: 지금은 안 함(2절 보류 조건).

**D. 가족 다른 사람 계정 PC도 쓸지** — 추천: 지금은 집주인 계정 PC만.

## 11. 다음 단계

1. 집주인 결정(10절) → 앱 실행기 PR 머지·배포 여부.
2. /UX가 9절 요구로 스위치·작업 중 표시 설계 → DV 구현.
3. 첫 사용처 연결(예: 그리핀이 받은 영상의 소리 뽑기). 그때 `whisper` kind를 같은 틀로 더한다.
