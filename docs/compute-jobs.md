# 범용 작업 프로토콜 — 데스크톱 PC를 계산 작업자로 빌려 쓰기

맥미니(Moonlet 서버)에 계산이 모자랄 때, Moonlet 데스크톱 앱이 깔린 가족 PC에 작업을 맡기고 결과를 돌려받는 방식이다.
집주인 지시 moonlet.LEADER-1480(2026-12-26, 그리핀 대화에서 "범용작업"을 고름). 서버 작업 큐 + 데스크톱 실행기 + 작업 종류 `ffmpeg`(영상·소리 변환)·`whisper`(음성 → 글)·`comfy_sdxl`(글 → 그림).
집주인 결정: nsfw는 임시 폴더에서 돌리고 바로 지움(moonlet.UP-449 A), PC 설치는 ffmpeg·whisper까지(moonlet.UP-450 B3에서 ComfyUI·SDXL은 moonlet.LEADER-1490으로 멈춤, 10절 B).

- 서버: `server/moonlet_server/compute.py`(큐·상태·배정) · `routers/compute.py`(파일 길) · 표 `compute_jobs`(새 빈 표) · 시험 `tests/test_compute.py`
- 앱: `client/shared/core/.../compute/ComputeWorker.kt`(프로토콜) · `client/apps/desktop/.../DesktopComputeHost.kt`(Windows 실행기)·`Comfy.kt`(그림 생성) · 시험 `ComputeWorkerTest`·`DesktopComputeHostTest`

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
| `kind` 화이트리스트, 임의 코드 실행 없음 | **채택** | `ffmpeg`·`whisper`·`comfy_sdxl`. |
| "계산 나눠 주기" 스위치 기본 꺼짐 · 사람이 쓰면 즉시 멈추고 반납 · 작업 중 절전 막기 | **채택** | 5절. |
| Wake-on-LAN으로 밤에 몰아 처리 | **보류** | `wake.py`가 이미 있지만, 밤에 PC를 켜는 것은 가족 PC 사용 방식을 바꾸는 일이라 집주인 결정(10절 C)으로 둔다. 다시 볼 조건: 작업이 `expired`(맡을 PC 없음)로 끝난 일이 일주일에 3건 이상 생기면. |
| 큰 파일: 집 네트워크 안 HTTP 직접 전송 | **채택(형태 수정)** | 주소를 상대 경로로 주므로 앱이 지금 쓰는 서버 주소로 붙는다. 집 Wi-Fi면 이미 집 안 주소(AR-36)라 따로 만들 것이 없다. PC끼리 직접 주고받는 길은 만들지 않는다(필요해질 때). |
| 모델 미리 받아 두기 | **채택** | 집주인이 설치 범위 B3을 골랐다(10절). 모델은 작업 때 받지 않고 미리 깔아 둔다(8절 표). |
| RunPod 경로를 대비책으로 남김 | **채택** | 6절. 그림·영상은 지금처럼 `media-gpu` 디스패처 → RunPod. 이 큐는 그 길을 바꾸지 않는다. |
| Ray·Dask | **거절** | Windows 지원이 약하고, 우리 로그인·권한(집주인 계정 기기만)을 따로 붙여야 하며, 가족 PC에 파이썬 런타임을 깔아야 한다. 우리 규모(PC 한두 대, 작업 몇 건)에는 지금 큐로 충분하다. |

## 3. 프로토콜 (웹소켓 `/ws`, 버전 1)

기기 → 서버

| 프레임 | 칸 | 뜻 |
|---|---|---|
| `job_hello` | `version` `enabled` `paused` `kinds[]` `slots` `host` `wipes` | 맡을 수 있는지. 연결마다, 바뀔 때마다. `wipes`는 남은 임시 폴더까지 지우는 버전이라는 뜻(7절) — 옛 앱은 이 칸이 없다. |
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

맡을 수 있는 기기 = 연결 중 · **집주인 계정** · `desktop` · `job_hello`가 켜짐이고 멈춤 아님 · 그 kind를 앎 · 빈 자리(`slots`, 1차는 1) 있음 · nsfw 작업이면 `wipes`가 true(7절).
가족 다른 사람 계정으로 로그인한 PC는 1차에서 빼 둔다(rc와 같은 기준). 넓히려면 집주인 결정(10절 D).

- 순서: 오래된 작업부터. 기기는 맡은 수가 적은 쪽 → 최근에 알린 쪽.
- 한가함(앱이 판단): 키보드·마우스 입력이 **5분** 없으면 맡는다. 작업 중 입력이 **2초** 안에 있으면 사람이 돌아온 것 → 바로 멈추고 `job_result(paused)`로 돌려준다. 다시 5분 쉬면 다시 맡는다.
  입력 시간을 모르는 플랫폼(macOS 앱 등)은 맡지 않는다 — 그래서 1차 실행기는 Windows만.
- 게임·영상(집주인에게 "게임 중에는 맡지 않음"이라고 알림, UP-450): 게임패드로 게임하거나 영상을 보면 키보드·마우스 입력이 없다.
  그래서 입력이 5분 없어도 아래 중 하나면 "사람이 PC를 씀"으로 본다. 모든 작업 종류에 똑같이 적용한다.

  | 보는 것 | 잡는 것 | 언제 |
  |---|---|---|
  | 어느 모니터든 화면을 다 덮은 창(바탕 화면·최대화한 보통 창·드라이버 오버레이는 뺌) | 전체 화면 게임·영상 | 1초마다. 작업 중에 뜨면 바로 멈추고 돌려준다 |
  | 다른 앱이 건 "화면을 끄지 마" 요청(`ES_DISPLAY_REQUIRED`) | 창으로 보는 영상, 화상 통화 | 1초마다. 작업 중에도 |
  | GPU 사용률 20% 이상(`nvidia-smi`, 10초마다). 쉬는 속도(P8 이상)면 0%로 본다 — 느린 속도에서는 화면을 조금만 그려도 20%를 넘는다(#1172) | 창으로 하는 게임 | 맡기 전에만 — 작업 중에는 우리 작업이 쓰는 GPU와 못 가린다 |

  전체 화면·화면 요청을 알아내지 못하면 쓰는 중으로 본다(모르면 맡지 않는다). NVIDIA GPU가 아니면 GPU는 보지 않는다.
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

- **임의 코드·명령줄 없음**: 서버는 `kind`와 그 kind가 받는 값만 보낸다(`ffmpeg`는 `preset` 이름과 `at` 숫자, `whisper`는 `language`와 `format` 이름, `comfy_sdxl`은 크기·장수·seed 숫자와 프롬프트 글). 실제 명령줄과 ComfyUI 작업 흐름(모델·노드)은 **앱 안의 표**(`FfmpegPresets`·`WhisperArgs`·`ComfyArgs`)가 만든다. 서버가 뚫려도 PC에서 정해진 일 말고는 못 돌린다.
- 서버도 `submit`에서 kind·params를 다시 검사한다(모르는 kind·preset·남는 칸은 거절).
- 앱은 입력·결과 주소가 `/api/compute/`로 시작할 때만 받는다(다른 곳으로 파일을 보내게 만들 수 없게).
- 작업마다 새 임시 폴더(앱 데이터 `compute-tmp/<id>`)에서 돌리고, 끝나면(실패·취소여도) 통째로 지운다.
- 스위치는 기본 꺼짐이고 **PC 앞 사람만** 켠다. 서버는 켤 수 없다(rc 허용과 같은 원칙).

### nsfw 처리 — 집주인 결정: 임시 폴더에서 돌리고 바로 지움 (moonlet.UP-449 A)

nsfw 작업도 PC에 맡긴다. 파일은 `compute-tmp/<id>` 안에만 있고, 다음 때마다 지운다.

| 때 | 지우는 곳 |
|---|---|
| 성공 · 실패 · 취소 · 반납(사람이 돌아옴, 스위치 끔) | 실행기의 `finally`. 도구 프로세스가 끝난 것을 확인하고 지운다(Windows는 쓰는 중인 파일을 못 지운다) |
| 창 닫기 · 앱 업데이트 · 로그오프 | 앱이 꺼질 때 도는 훅(`wipeOnExit`) |
| 앱 강제 종료 · 정전 | 앱이 다시 켜질 때, 스위치가 꺼져 있어도(`tidy`). 도구는 앱과 묶여 있어(작업 개체) 앱이 죽으면 같이 끝난다 |
| 파일이 잠겨 못 지움 | `tidy`가 1초마다 다시 |

- 이 지우기를 갖춘 앱은 `job_hello`에 `wipes: true`를 보낸다. 서버는 그런 기기에만 nsfw 작업을 준다. **옛 앱에는 예전처럼 sfw만 준다.**
- 임시 폴더 밖에 남기지 않는 것: 원래 파일 이름은 PC에 보내지 않는다(nsfw면 `name`이 빈 값, 도구에는 늘 `input`). 도구의 임시 폴더(`TEMP`)도 작업 폴더로 돌린다.
  ffmpeg 로그(`FFREPORT`)는 끈다. 도구가 찍는 글(받아쓴 문장 포함)은 진행 %만 읽고 버린다. `whisper-cli`는 캐시를 만들지 않는다.
- `submit`은 `sfw`를 꼭 받는다(부르는 쪽이 밝힌다).
- ComfyUI(ComfyUI v0.42.1 소스에서 확인): 입력·결과·임시·사용자 폴더를 모두 작업 폴더로 돌린다. PNG 안에 프롬프트를 적는 기능(`--disable-metadata`)과
  그림 목록 DB(`--disable-assets`)를 끈다. 로그 파일은 따로 켜지 않으면 만들지 않는다. 작업 기록(history)은 메모리에만 있고 작업이 끝나면 ComfyUI를 끄므로 사라진다.
  `127.0.0.1`의 그때그때 빈 포트에서만 듣고, 작업할 때만 켠다. 다른 사람이 만든 노드와 바깥 서비스 노드는 싣지 않는다(`--disable-all-custom-nodes --offline`).
- 프롬프트는 `params`가 아니라 입력 파일로 받는다. `params`는 서버 표에 기록으로 남지만, 입력 파일은 끝나고 24시간 뒤 서버에서도 지워진다.

막지 못하는 것
- 앱이 강제로 꺼진 뒤 다시 켜지 않으면, 그때까지는 임시 폴더가 남아 있다.
- 휴지통을 거치지 않고 지우지만 덮어쓰지는 않는다. 복구 도구로는 흔적이 나올 수 있다(결정 요청 때 알린 점).
- Windows가 스스로 쓰는 것(메모리 스왑 파일, 도구가 비정상 종료했을 때의 오류 보고)은 앱이 다루지 않는다.

## 8. 작업 종류와 PC에 까는 도구

| kind | 받는 값 | 결과 | 입력 |
|---|---|---|---|
| `ffmpeg` | `preset`: `audio_wav16k`(음성 인식 앞 단계, 모노 16kHz) · `audio_m4a` · `video_720p` · `thumb_jpg`(+`at`초) | wav · m4a · mp4 · jpg | ffmpeg가 읽는 영상·소리 |
| `whisper` | `language`: `ko`(기본) · `en` · `ja` · `auto` / `format`: `txt`(기본) · `srt`(시각이 붙은 자막) | txt · srt(UTF-8) | wav · mp3 · flac · ogg. 영상은 먼저 `ffmpeg` `audio_wav16k`로 |
| `comfy_sdxl` | `width`·`height`(512~1536, 8의 배수, 곱 150만 이하. 기본 1024) · `count`(1~4, 기본 1) · `seed`(없으면 서버가 골라 기록. 장마다 +1) | zip(`01.png`, `02.png`, …) | JSON 파일 `{"prompt": "…", "negative": "…"}`(각 4000자까지, `negative`는 없어도 됨) |

`comfy_sdxl`은 SDXL 기본 모델로 30스텝, 한 번에 한 장씩 그린다(VRAM 8GB). 장마다 ComfyUI를 새로 켜지 않지만 작업마다는 새로 켠다 — 끝나면 GPU 메모리가 비워진다.

앱은 도구를 **설치하지 않는다**. 도구(와 모델)가 정한 자리에 있을 때만 그 kind를 알린다. 하나도 없으면 "도구 없음"으로 멈춤 상태다.
1초마다 다시 찾으므로 깐 뒤 앱을 다시 켤 필요는 없다.

**놓을 자리**: `%LOCALAPPDATA%\MoonletTools\`. 앱 폴더(`%LOCALAPPDATA%\Moonlet\`) 안이나 옆 `tools/`는 앱 업데이트가 통째로 비워서 쓰지 않는다.

| 도구 | 고정할 판본 · 받는 곳 | 크기 | sha256 | 놓을 자리 |
|---|---|---|---|---|
| whisper.cpp CPU판 | `b5907`(2026-11-20) `https://github.com/ggml-org/whisper.cpp/releases/download/b5907/whisper-bin-x64.zip` | 9,168,428바이트(풀면 약 24MB) | `ecca07b277d943e9b9f4712856a144b857271a6b333104e511e1988e80db582b` | zip의 `Release\` 안 `whisper-cli.exe`·`whisper.dll`·`ggml*.dll`을 `MoonletTools\whisper\`에 |
| whisper 모델 small(여러 언어) | Hugging Face `ggerganov/whisper.cpp` 커밋 `5359861c739e955e79d9a303bcbc70fb988958b1`의 `ggml-small.bin` `https://huggingface.co/ggerganov/whisper.cpp/resolve/5359861c739e955e79d9a303bcbc70fb988958b1/ggml-small.bin` | 487,601,967바이트 | `1be3a9b2063867b937e64e2ec7483364a79917e157fa98c5d94b5c1fffea987b` | `MoonletTools\whisper\ggml-small.bin` |
| ffmpeg | 설치 티켓 moonlet.DV-22234가 고정 | | | PATH에 있는 폴더 또는 `MoonletTools\ffmpeg.exe` |
| ComfyUI 포터블(NVIDIA, 파이썬·PyTorch 포함) | `v0.42.1`(2026-10-19) `https://github.com/Comfy-Org/ComfyUI/releases/download/v0.42.1/ComfyUI_windows_portable_nvidia.7z` | 2,018,444,114바이트(푼 크기는 안 재 봄) | `496afd18790ec685d99ebba2edf200d7371a29fbdd3a992bb0f4f52f244a6874` | 압축 안의 `ComfyUI_windows_portable\`을 `E:\MoonletTools\comfy\`로(안에 `python_embeded\`·`ComfyUI\`) |
| SDXL 기본 모델 | Hugging Face `stabilityai/stable-diffusion-xl-base-1.0` 커밋 `462165984030d82259a11f4367a4eed129e94a7b`의 `sd_xl_base_1.0.safetensors` `https://huggingface.co/stabilityai/stable-diffusion-xl-base-1.0/resolve/462165984030d82259a11f4367a4eed129e94a7b/sd_xl_base_1.0.safetensors` | 6,938,078,334바이트 | `31e35c80fc4829d14f90153f4c74cd59c90b779f6afe05a74cd6120b893f7e5b` | `E:\MoonletTools\comfy\ComfyUI\models\checkpoints\` |

- ComfyUI는 커서 `E:`에 두고, 앱이 찾는 자리에서 정션(폴더 바로가기)으로 잇는다: `mklink /J "%LOCALAPPDATA%\MoonletTools\comfy" "E:\MoonletTools\comfy"`(관리자 권한 필요 없음).
  모델은 다른 이름으로 받아 sha256을 맞춘 뒤 이름을 바꾼다 — 앱은 그 이름의 파일이 있으면 바로 맡는다. 자동 시작에 넣지 않고, 포터블에 든 `run_*.bat`도 쓰지 않는다.
- `v0.42.1`인 까닭: RunPod에서 이미 돌려 본 판본이다(image-gen `pod_setup.sh`).
- `v1.9.6` 같은 정식 태그에는 Windows 실행 파일이 붙어 있지 않다. 그래서 실행 파일이 있는 `b5907`로 고정한다.
- **GPU(CUDA)판이 아니라 CPU판인 까닭**: CUDA판은 zip만 736MB라, 모델까지 1.2GB가 넘는다(집주인에게 알린 크기는 약 500MB). CPU판은 모델까지 약 512MB다.
  명령줄이 같아서, 느리면 같은 폴더의 파일만 CUDA판(`whisper-bin-win-cuda-12.4.0-x64.zip`)으로 바꾸면 되고 앱은 고치지 않는다.
- faster-whisper를 쓰지 않는 까닭: PC에 파이썬 런타임이 필요하다.

- 부르는 쪽 API(서버 코드 안): `app.state.compute.submit(kind, params, 입력 경로, sfw=, origin=, wait_s=, max_attempts=)` → id · `await wait(id, timeout)` · `output_path(id)` · `cancel(id)` · `recent()` · `workers()`.
  아직 큐를 쓰는 기능을 붙이지 않았다 — 첫 사용처가 생길 때 붙인다(층 규칙 3절).
- 시험: 서버는 가짜 데스크톱 기기가 웹소켓·파일 길로 처음부터 끝까지(배정·임대 회수·끊김·다른 PC로 이동·돌려줌·해시 불일치·취소·재시작·옛 앱에 nsfw를 안 줌). 앱은 가짜 호스트로 프로토콜, 가짜 서버 + 가짜/진짜 ffmpeg·가짜 whisper·가짜 ComfyUI로 실행기(비정상 종료 뒤 지우기·전체 화면 포함).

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
`workers()`는 맥미니 안에서도 읽을 수 있다: 로컬 창구(`rc_local.py`, `127.0.0.1`+토큰) `GET /compute/workers`. 읽기만 하고 작업 넣기는 없다. `kinds`가 비면 `paused`는 늘 참(`도구 없음`)이라 사람이 쓰는지 알 수 없다.

## 10. 집주인 결정

**A. nsfw 처리** — 결정됨: 임시 폴더에서 돌리고 바로 지움(moonlet.UP-449, 7절).

**B. PC 설치 범위** — 결정됨: B3(moonlet.UP-450) = 실행기 + ffmpeg·whisper + ComfyUI·SDXL.

| 까는 것 | 쓰는 kind | 티켓 |
|---|---|---|
| ffmpeg | `ffmpeg` | moonlet.DV-22234 |
| whisper.cpp + small 모델(8절 표) | `whisper` | moonlet.DV-22237 |
| ComfyUI + SDXL 기본 모델(받는 크기 약 9GB, `E:`, 8절 표) | `comfy_sdxl` | **멈춤** — 깔지 않는다(아래) |

ComfyUI·SDXL 설치와 그림 경로 잇기는 집주인 정정(moonlet.LEADER-1490, 2026-12-26)으로 멈췄다. 집주인이 뜻한 작업은 그림 생성이 아니라 `gradle test` 같은 빌드·테스트였다.
만들어 둔 `comfy_sdxl` 코드는 남아 있지만, 도구가 없는 PC는 이 종류를 알리지 않으므로 돌지 않는다.

아래 둘은 아직 정하지 않았고, 추천대로 하지 않고 있다.

**C. 밤에 PC를 켜서 처리(Wake-on-LAN)** — 켜면 밤사이 쌓인 작업을 PC가 처리하지만 PC가 스스로 켜진다. 추천: 지금은 안 함(2절 보류 조건).

**D. 가족 다른 사람 계정 PC도 쓸지** — 추천: 지금은 집주인 계정 PC만.

## 11. 다음 단계

1. PC에 whisper 설치·실제 확인(moonlet.DV-22237). ComfyUI·SDXL은 깔지 않는다.
2. 첫 사용처 연결(예: 그리핀이 받은 영상의 소리 뽑기 → 글로).
3. ~~지금의 그림 생성 경로를 `comfy_sdxl`에 잇기~~ — ComfyUI·SDXL 설치와 그림 경로 잇기는 집주인 정정(moonlet.LEADER-1490)으로 멈춤. 아래 조사는 기록으로만 남긴다.

### 지금의 그림 생성 경로를 이으려면 (moonlet.DV-22236 조사, 2026-12-26. 코드를 읽기만 함)

그림은 Moonlet 레포 밖의 세 레포(맥미니의 `~/workspace/`)가 만든다: `image-gen`(sfw), `shorts-factory`(sfw·nsfw), 둘의 작업을 줄 세우는 `media-kit`의 `media-gpu` 디스패처.

| 고칠 곳 | 고칠 것 |
|---|---|
| Moonlet 서버 | 큐가 지금은 서버 코드 안에서만 불린다. 맥미니 안의 도구가 부를 길(작업 넣기·상태·결과 받기·취소)이 필요하다 |
| `media-kit` `gpu/__init__.py`·`backends.toml` | 백엔드 종류가 `serverless`·`pod`·`api`뿐이다. 집 PC 종류를 더하고 모델의 `backends` 맨 앞에 둔다 |
| `media-kit` `gpu/dispatcher.py`·`gpu/tooljob.py` | 백엔드는 넣을 때 하나로 정해진다. `expired`(맡을 PC 없음)·실패면 다음 백엔드(RunPod)로 넘기는 길이 필요하다. 집 PC는 비용 0으로 적는다 |
| `image-gen`·`shorts-factory`의 `backends.py` | 집 PC로 보내는 렌더러(`ServerlessBackend`와 같은 자리) |

지금 쓰는 모델은 SDXL 기본 모델이 **아니다**. 구조가 같은(SDXL 계열) 다른 모델이라 파일 크기가 같고 8GB에서 돌 것으로 본다(추정 — 재지 않음).

| 쓰는 곳 | 모델 파일 | 크기 | SDXL 계열 |
|---|---|---|---|
| sfw 실사(`image-gen` photo, `shorts-factory` sfw) | `RealVisXL_V5.0_fp16.safetensors`(Hugging Face `SG161222/RealVisXL_V5.0`) | 6,938,065,488바이트 | 예 |
| sfw 일러스트(`image-gen` illust) | `DreamShaperXL_Turbo_v2_1.safetensors`(`Lykon/dreamshaper-xl-v2-turbo`) | 6,939,220,250바이트 | 예 |
| sfw 아이콘·글자·포스터(`image-gen` ideogram·moss) | Ideogram 4 · MOSS-Image | Ideogram 파일 합 약 29.5GB | 아니오 — RunPod에 남긴다 |
| nsfw(`shorts-factory`) | `lustifySDXLNSFW_endgame.safetensors`(`xxxpo13/LUSTIFY_SDXL`) | 6,938,043,264바이트 | 예. 캐릭터 얼굴 고정은 LoRA·추가 노드가 더 필요하다 |

그래서 SDXL 기본 모델만 깐 PC에 지금 경로를 이으면 그림체가 달라진다. 같은 그림을 원하면 위 모델을 더 깔고(하나에 약 7GB), `comfy_sdxl`에 모델 이름 고르기를 더한다(앱 배포 필요).
