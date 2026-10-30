# 미디어 도구 CLI 계약 `moonlet-media/1`

Moonlet 서버가 image-gen·shorts-factory 같은 생성 도구 CLI를 부를 때 기대하는 명령과 JSON 형식이다.
CLI 쪽은 이 문서를 보고 구현하고, Moonlet 쪽은 이 문서대로만 부른다(CLI를 import하지 않는다).
두 CLI 레포가 이 글을 기준으로 본다(설계 AR-18, 집주인 승인 UP-100). Moonlet 쪽 구현은 `server/moonlet_server/tools.py`,
가짜 도구는 `server/tests/fake_media_tool.py`.
Moonlet은 모든 명령 끝에 `--json`을 붙이고, 옵션 값은 `--이름=값` 한 덩어리로 넘긴다(예 `file --variant=thumb <set> <image> --json`, `watch --json --since=12`).

## 0. 두 도구, 하나의 계약 (추천)

- **image-gen과 shorts-factory는 따로 두고, 둘 다 이 계약을 구현한다.** 다른 것은 도구 이름(`tool`)과 받는 트랙·종류뿐이다.
- 하나로 묶지 않는 이유:
  - 두 도구는 일부러 나눠 둔 것이다. Pod 상태 파일·로컬 터널 포트(8189/8188)·유휴 감시가 서로 다르다(image-gen README).
  - nsfw는 "외부 서비스를 거치지 않는 백엔드만"이라는 규칙이 shorts-factory `guard.py`에 있다. 묶으면 sfw 도구에 nsfw 경로가 섞인다.
  - 묶으려면 두 레포를 함께 고쳐야 한다. 계약만 맞추면 각자 따로 구현·배포할 수 있다.
- Moonlet은 `capabilities`의 `tracks`·`kinds`를 보고 어느 도구로 보낼지 정한다. 도구가 늘어도 Moonlet 코드는 그대로다.

| 도구 | tracks | kinds (1단계) | kinds (2·3단계) |
|---|---|---|---|
| `image-gen` | `sfw`, `nsfw`(비공개 기록만) | `image` | — |
| `shorts-factory` | `sfw`, `nsfw` | `image`(nsfw만) | `video`(두 트랙, 2단계 — 4절), `shorts`, `character` |

- **트랙(track)** 은 "어느 메뉴의 기록인가"다. Moonlet이 메뉴 키로 정해 넘긴다(사람이 정한 대로 둘뿐).
  - `sfw`: 가족 메뉴 `미디어 스튜디오`에서 만든 것.
  - `nsfw`: 비공개 메뉴 `미디어 스튜디오 (비공개)`에서 만든 것. 집주인만 본다.
- image-gen이 `nsfw` 트랙을 받는 것은 **"비공개 기록으로 둔다"는 뜻뿐**이다. 그림은 image-gen의 sfw 안전장치(guard·안전 네거티브)를 그대로 거친다.
  화보 레시피(audience=owner)와 기존 기록 14건이 여기에 든다. 노골적인 그림은 지금처럼 shorts-factory만 만든다.
- CLI는 받은 트랙이 자기 `tracks`에 없으면 거절한다(종료 코드 2). Moonlet도 보내기 전에 확인한다 — 두 겹으로 막는다.

## 1. 공통 규칙

- 모든 명령은 `--json`을 받는다. `--json`이면 stdout에 **JSON 하나**(watch는 한 줄에 하나씩)만 쓴다. 사람용 글은 stderr로.
- 요청 본문이 긴 명령(`translate`·`submit`)은 **stdin으로 JSON**을 받는다(`-`). 프롬프트가 명령줄 인자로 새지 않게 한다.
- 시각은 ISO 8601, 시간대 포함(`2026-10-30T21:04:05+09:00`).
- ID 형식(Moonlet이 정규식으로 검사한다):
  - 세트 `set`: 결과 폴더 이름 그대로. `^[0-9A-Za-z가-힣._-]{1,128}$` (예 `20261020-162506-lingerie-editorial`)
  - 장 `image`: 파일 이름에서 확장자를 뺀 것. `^[0-9A-Za-z_-]{1,64}$` (예 `p1_s230159353`)
  - 작업 `job`: `^j_[0-9A-Za-z]{6,32}$`
- 요청한 사람은 `requested_by`로 받는다. 값은 Moonlet이 주는 불투명 문자열(`moonlet:7`)이고 CLI는 meta에 적어 두기만 한다.
  Claude 세션처럼 Moonlet 밖에서 만든 것은 `requested_by`가 없다.
- 계약 버전: `capabilities.contract`가 `moonlet-media/1`이 아니면 Moonlet은 그 도구를 쓰지 않는다(메뉴에 "도구 준비 중").

### 오류 형식·종료 코드

실패하면 stdout은 비우고 **stderr 마지막 줄에 JSON 한 줄**을 쓴다(Moonlet `tf.py`의 `_error_text`가 이미 이 모양을 읽는다).

```json
{"error": "Pod이 켜져 있지 않아요", "code": "pod_off", "detail": {"state": "off"}}
```

`error`는 가족에게 그대로 보여 줄 한국어 한 문장이다. 프롬프트 원문·경로·키를 넣지 않는다.

| 종료 코드 | code 예 | 뜻 | Moonlet 화면 |
|---|---|---|---|
| 0 | — | 성공 | — |
| 1 | `internal` | 알 수 없는 실패 | "도구가 실패했어요" + error |
| 2 | `bad_request`, `track_not_allowed` | 잘못된 인자·트랙 | error 그대로 |
| 3 | `guard_blocked` | 금칙어 검사(guard)에 걸림 | error 그대로, 걸린 장면 번호 강조 |
| 4 | `not_found`, `file_missing` | 없는 작업·세트·장(파일을 지운 장 포함) | "삭제됨" |
| 5 | `busy`, `pod_busy`, `already_done` | 지금 상태로는 못 함 | error 그대로 |
| 6 | `limit` | 한도 초과(장면당 8장, 요청당 32장) | error 그대로 |

## 2. 명령

### 2.1 `capabilities --json` — 입력 폼을 그릴 재료

Moonlet이 1분마다, 그리고 폼을 그릴 때(캐시) 부른다. 빨라야 한다(1초 안). Pod을 켜지 않는다.

```json
{
  "contract": "moonlet-media/1",
  "tool": "image-gen",
  "version": "0.4.0",
  "tracks": ["sfw", "nsfw"],
  "kinds": ["image"],
  "data_root": "/Users/stella/Pictures/image-gen",
  "models": [
    {"name": "photo", "title": "실사", "note": "RealVisXL V5 — 인물·풍경·제품 사진", "steps": 30, "cfg": 5.0,
     "seconds_per_image": 12, "size_multiple": 8, "tracks": ["sfw", "nsfw"]},
    {"name": "moss-fast", "title": "MOSS 빠름", "note": "장당 약 8초, 글자 정확도 낮음", "steps": 8, "cfg": 1.0,
     "seconds_per_image": 8, "size_multiple": 16, "tracks": ["sfw", "nsfw"]}
  ],
  "sizes": [{"name": "portrait", "width": 832, "height": 1216}, {"name": "square", "width": 1024, "height": 1024}],
  "limits": {"per_scene": 8, "per_request": 32, "scenes": 8, "prompt_chars": 1000},
  "advanced": {"steps": [1, 60], "cfg": [0.0, 15.0], "seed": [1, 2147483647]},
  "recipes": [
    {"name": "portrait", "title": "인물 사진", "description": "…", "audience": "family",
     "model": "photo", "size": "portrait", "n": 4, "scenes": ["…"], "variants": []},
    {"name": "glamour", "title": "글래머 화보", "description": "…", "audience": "owner",
     "model": "moss-fast", "size": "portrait", "n": 3, "scenes": ["…"], "variants": ["korean"]}
  ],
  "translate": true,
  "hide_check": true
}
```

- `recipes[].audience`: `family`(가족 메뉴에 보임) 또는 `owner`(비공개 메뉴에만). **값이 없으면 `owner`로 본다** — 빠뜨려도 가족에게 새지 않게.
  레시피 JSON 파일에 `"audience"` 키를 더하면 된다. 지금 레시피 6개 중 glamour·lingerie·lingerie-pose·pilates는 `owner`.
- `models[].tracks`: 그 트랙에서 쓸 수 있는 모델. nsfw 모델은 shorts-factory에서 `["nsfw"]`만.
- 비공개 메뉴의 이미지 생성 폼은 두 도구의 모델·레시피를 합쳐 보여 준다(모델마다 도구 이름 표시). Moonlet은 고른 모델·레시피가 속한 도구로 `submit`한다.
- `scenes`에는 프롬프트 본문을 준다. 가족 메뉴는 audience=family 레시피만 받으므로 owner 레시피 본문은 가족에게 가지 않는다.

### 2.2 `translate --json -` — 한국어 → 영어, 그리고 미리 검사

```json
// stdin
{"track": "sfw", "texts": ["비 오는 밤 노란 우비를 입은 웰시코기", "a corgi on a beach"]}
// stdout
{"items": [
  {"source": "비 오는 밤 노란 우비를 입은 웰시코기", "english": "a corgi in a yellow raincoat on a rainy night", "translated": true,
   "guard": {"ok": true}},
  {"source": "a corgi on a beach", "english": "a corgi on a beach", "translated": false, "guard": {"ok": true}}
]}
```

- 영어로 쓴 장면은 그대로 돌려준다(`translated: false`).
- 옮긴 뒤 guard를 미리 돌려 결과를 장면마다 준다: `{"ok": false, "reason": "노골적인 표현이 있어요"}`. 이때도 종료 코드는 0이다(확인 화면에서 보여 주려고).
- 옮기는 방법(로컬 `claude -p` 등)은 CLI가 정한다. 30초 안에 끝내야 한다(Moonlet 제한 60초).

### 2.3 `submit --json [--dry-run] -` — 생성 요청 → job id

```json
// stdin
{
  "track": "sfw",
  "kind": "image",
  "requested_by": "moonlet:7",
  "mode": "new",                 // new | more | redo | scene_more | variant | resize
  "set": null,                    // more·scene_more: 쌓을 세트. 나머지는 null(새 세트)
  "source": null,                 // variant·resize: {"set": "...", "image": "p2_s1234"}
  "title": "비 오는 밤 코기",       // 세트 이름(없으면 첫 장면에서)
  "recipe": null, "variant": null,
  "model": "photo",
  "size": "portrait",             // 이름 또는 "1024x1536"
  "scenes": [{"prompt": "a corgi in a yellow raincoat on a rainy night", "n": 4}],
  "negative": "", "seed": null, "steps": null, "cfg": null
}
// stdout (dry-run이 아니면 job·set이 생긴다)
{"job": "j_8f3k2m", "set": "20261030-210405-비-오는-밤-코기", "position": 2,
 "estimate": {"images": 4, "seconds": 290, "pod_boot_seconds": 240, "pod_state": "off"}}
```

- `--dry-run`: 아무것도 만들지 않고 검사(guard·한도·모델/크기 조합)와 `estimate`만 준다. `job`·`set`은 null. Moonlet은 확인 화면에서 이것을 쓴다.
- **모드별 뜻**(사람이 정한 화면 기능 3절):

| mode | 화면 버튼 | 세트 | seed |
|---|---|---|---|
| `new` | 제출 · [설정 복사해 새로 만들기] | 새 세트 | 무작위(또는 `seed`) |
| `more` | [이어서 더 뽑기] | 같은 세트에 쌓음 | 그 세트의 마지막 seed + 1부터 |
| `redo` | [전부 다시] | 새 세트(설정 복사) | 새 무작위 |
| `scene_more` | [이 장면만 더] | 같은 세트, `scenes`에 그 장면 하나 | 그 장면의 마지막 seed + 1부터 |
| `variant` | [이 seed로 변형] | 새 세트 | `source` 장의 seed 고정, 프롬프트만 바뀜 |
| `resize` | [크기 바꿔 다시] | 새 세트 | `source` 장의 seed 고정, 크기만 바뀜 |

- 레시피를 주면 레시피 값이 기본값이고, 요청에 준 값이 우선한다(지금 `image-gen gen --recipe`와 같다).
- 생성은 **CLI 쪽 worker**가 한다. `submit`은 대기열에 넣고 바로 돌아온다(2초 안). Claude 세션의 `gen`도 같은 대기열을 쓰게 바꾼다 — 그래야 앱과 Claude 세션이 같은 Pod을 두고 부딪히지 않는다.
- 트랙이 `nsfw`인 요청은 shorts-factory만 받는다. 산출물은 `~/Movies/shorts-factory/nsfw/` 아래에만 쓴다.

### 2.4 `jobs --json [--status active|recent] [--limit 20]` · `show --json <job>` · `cancel --json <job>`

```json
// show / jobs[].
{
  "job": "j_8f3k2m", "set": "20261030-210405-비-오는-밤-코기", "track": "sfw", "kind": "image",
  "status": "running",             // queued | running | done | failed | canceled
  "position": 0,                   // queued일 때 앞에 몇 개
  "progress": {"done": 1, "total": 4},
  "requested_by": "moonlet:7",
  "created_at": "2026-10-30T21:04:05+09:00", "started_at": "...", "finished_at": null,
  "error": null                    // failed면 {"error": "...", "code": "..."}
}
```

- `cancel`: 대기 중이면 빼고, 도는 중이면 지금 장까지만 하고 멈춘다. 이미 나온 장은 세트에 남는다. 끝난 작업이면 종료 코드 5(`already_done`).

### 2.5 `sets --json [--since <ISO>] [--limit 200]` · `set --json <set>` — 기록

```json
// set
{
  "set": "20261020-162506-lingerie-editorial",
  "track": null,                  // 옛 meta.json에는 없다 → null (Moonlet이 비공개로 들인다)
  "kind": "image",
  "title": "lingerie-editorial",
  "created_at": "2026-10-20T16:25:06+09:00",   // 옛 meta.json에는 없다 → 폴더 이름 앞 15자로
  "recipe": null, "variant": null, "model": "moss-fast",
  "size": [832, 1216], "steps": 8, "cfg": 1.0, "negative": "…",
  "requested_by": null,
  "legacy": false,                // meta.json이 없는 폴더(moss-harness-check)는 true, 프롬프트 없이 png만
  "jobs": ["j_8f3k2m"],
  "scenes": [{"index": 1, "prompt": "black and white lingerie campaign photo …"}],
  "images": [
    {"image": "p1_s230159353", "scene": 1, "seed": 230159353, "width": 832, "height": 1216,
     "state": "ok",               // ok | missing(meta에는 있는데 파일이 없음) | trashed(delete로 지움)
     "hidden": null,              // 노출 판별에 걸리면 {"by": "nudenet", "label": "exposed", "score": 0.91, "at": "..."}
     "created_at": "..."}
  ]
}
```

- **옛 형식 그대로 읽어야 한다.** 지금 `~/Pictures/image-gen`의 meta.json에는 `track`·`created_at`·`recipe`·`requested_by`·장별 `hidden`이 없다.
  CLI는 없는 값을 위 규칙대로 채워 돌려주고, meta.json을 다시 쓰지 않아도 된다.
- `state: missing`: meta.json에는 있는데 png가 없는 장(사람이 지운 장). Moonlet은 "삭제됨"으로 그린다.
- `sets`는 같은 모양에서 `images`를 빼고 `count`(ok 장 수)·`cover`(숨기지 않은 첫 장)만 준다.

### 2.6 `file --json <set> <image|sheet> [--variant thumb|preview|original]`

```json
{"path": "/Users/stella/Pictures/image-gen/<set>/.thumbs/p1_s230159353.jpg", "mime": "image/jpeg", "size": 31254}
```

- `thumb`: 긴 변 384px JPEG(품질 80). `preview`: 긴 변 1280px JPEG. `original`: 원본 png(영상 세트는 mp4 — 4.5절).
- 썸네일은 worker가 장을 만들 때 함께 만든다. 없으면 `file`이 그 자리에서 만들고 돌려준다(옛 기록 14건).
- 저장 위치: 세트 폴더 안 `.thumbs/`·`.preview/`. 원본 옆이라 세트를 지우면 같이 지워진다.
- 반드시 `data_roots`(없으면 `data_root`) 아래 경로만 돌려준다. Moonlet은 실제 경로(realpath)가 그 어디에도 들지 않으면 거절한다.
- 파일이 없으면 종료 코드 4(`file_missing`).

### 2.7 `delete --json <set> [<image>]`

- 지우는 대신 `data_root/.trash/<시각>/`로 옮기고 meta의 그 장을 `trashed`로 표시한다. 30일 뒤 CLI가 비운다(실수 되돌리기).

### 2.8 `pod --json status|up|down`

```json
{"state": "starting",            // off | starting | ready | stopping | error
 "since": "2026-10-30T21:04:10+09:00",
 "gpu": "RTX 4090", "cost_per_hour": 0.69, "currency": "USD",
 "session_cost": 0.12,           // 이번에 켜진 뒤 쓴 돈(추정)
 "boot_seconds": 240,            // 켜는 데 걸리는 시간(약 4분)
 "idle_off_minutes": 30, "idle_minutes": 4,
 "busy": true}                   // 대기열에 작업이 있다
```

- `up`·`down`은 기다리지 않고 바로 돌아온다. 바뀌는 과정은 `watch`의 `pod.state`로 흘린다.
- `down`은 대기열에 작업이 있으면 거절한다(종료 코드 5, `pod_busy`). Claude 세션이 돌리는 작업을 가족 화면에서 끊지 않게.
  강제로 끄기(`--force`)는 CLI에만 두고 Moonlet은 쓰지 않는다.
- 두 도구는 Pod이 따로다. 가족 메뉴는 image-gen Pod, 비공개 메뉴는 화면에 쓰는 도구의 Pod을 보여 준다.

### 2.9 `watch --json --since <seq>` — 진행 사건(JSONL)

끊지 않고 계속 흘린다. 한 줄에 사건 하나. Moonlet은 도구마다 하나씩 띄워 둔다.

```json
{"seq": 0,   "type": "hello", "latest": 1520, "oldest": 980, "contract": "moonlet-media/1"}
{"seq": 1521, "at": "…", "type": "job.queued",   "job": "j_8f3k2m", "set": "…", "track": "sfw", "requested_by": "moonlet:7", "position": 2}
{"seq": 1522, "at": "…", "type": "job.started",  "job": "j_8f3k2m", "set": "…", "track": "sfw"}
{"seq": 1523, "at": "…", "type": "job.progress", "job": "j_8f3k2m", "set": "…", "track": "sfw", "progress": {"done": 1, "total": 4}}
{"seq": 1524, "at": "…", "type": "image.added",  "job": "j_8f3k2m", "set": "…", "track": "sfw", "image": "p1_s1234", "scene": 1}
{"seq": 1525, "at": "…", "type": "image.hidden", "set": "…", "track": "sfw", "image": "p1_s1234", "hidden": {"label": "exposed", "score": 0.91}}
{"seq": 1526, "at": "…", "type": "job.done",     "job": "j_8f3k2m", "set": "…", "track": "sfw", "progress": {"done": 4, "total": 4}}
{"seq": 1527, "at": "…", "type": "job.failed",   "job": "…", "set": "…", "track": "sfw", "error": {"error": "Pod 연결이 끊겼어요", "code": "pod_lost"}}
{"seq": 1528, "at": "…", "type": "job.canceled", "job": "…", "set": "…", "track": "sfw"}
{"seq": 1529, "at": "…", "type": "set.created",  "set": "…", "track": null, "requested_by": null}
{"seq": 1530, "at": "…", "type": "set.changed",  "set": "…", "track": "sfw"}
{"seq": 1531, "at": "…", "type": "pod.state",    "pod": {"state": "ready", "cost_per_hour": 0.69, "busy": true}}
```

- `seq`는 도구 안에서 1씩 늘어나는 정수. 사건은 `data_root/.events.jsonl`에 남겨 **최소 7일** 보관한다.
- 첫 줄은 항상 `hello`. `--since`가 `oldest`보다 오래됐으면 이어 줄 수 없으니 `hello` 뒤에 `{"type": "reset"}`을 보낸다 → Moonlet은 `sets`·`jobs`로 전부 다시 맞춘다.
- 사건에 **프롬프트·경로·썸네일을 넣지 않는다.** id·상태·숫자만. (Moonlet 서버 로그·웹소켓으로 흘러도 내용이 새지 않게.)
- `image.hidden`: 노출 판별 모델은 CLI가 장을 만든 직후 돌린다. Moonlet은 이 사건(그리고 `set`의 `hidden`)을 그대로 따른다.
- Claude 세션이 만든 것도 같은 사건으로 흐른다(`requested_by: null`).

## 3. CLI 쪽 준비물 요약 (CLI 레포에서 할 일)

1. 위 명령 12개(`capabilities`·`translate`·`submit`·`jobs`·`show`·`cancel`·`sets`·`set`·`file`·`delete`·`pod`·`watch`)와 `--json`.
2. 대기열 worker(launchd로 상시 실행) — `submit`·Claude 세션의 `gen`이 같은 대기열을 쓴다.
3. meta.json에 `track`·`created_at`·`recipe`·`variant`·`requested_by`·`jobs`·장별 `hidden`·`width`/`height`를 더해 쓴다(옛 파일은 읽기만).
4. 레시피에 `audience`.
5. 썸네일·미리보기 JPEG, 노출 판별, 사건 로그.
6. 가짜 백엔드(`--backend dummy`)로 위 흐름이 GPU 없이 돌게 — Moonlet 통합 확인에 쓴다.

## 4. 2단계 추가분 — 이미지 → 영상(i2v)

고른 장(이미지 한 장)을 첫 프레임으로 두고 움직임을 붙여 5초 안팎의 영상을 만든다(i2v, image-to-video). 설계 AR-20, 집주인 승인 UP-111.
계약 버전은 그대로 `moonlet-media/1`이다. 필드와 kind를 더할 뿐이라, 1단계 Moonlet·1단계 CLI와 서로 그대로 돈다(4.8절).
예시 값은 shorts-factory의 Wan 2.2 i2v 워크플로(480×832·16fps, 한 번에 약 5초 = 81프레임)를 따랐다.

### 4.1 어느 도구가 영상을 맡나

| 도구 | tracks | kinds | 영상 모델 |
|---|---|---|---|
| `image-gen` | `sfw`, `nsfw` | `image` | 없음 — 바꿀 것 없음 |
| `shorts-factory` | `sfw`, `nsfw` (← `sfw` 추가) | `image`, `video` (← `video` 추가) | `wan22-i2v` (두 트랙) |

- **영상은 두 트랙 모두 shorts-factory가 맡는다.** shorts-factory가 `sfw` 트랙을 받는 것은 **영상만**이다.
  sfw 이미지 모델은 내놓지 않는다(`models[].tracks`는 지금처럼 `["nsfw"]`). 그래서 가족 메뉴 이미지 폼에 shorts-factory가 나오지 않는다.
- 원본 장은 다른 도구(image-gen)의 기록일 수 있다. Moonlet이 원본 파일 경로를 확인해 넘기고(4.3), 영상 도구는 그 파일을 자기 세트 폴더에 복사한다.
- Moonlet은 도구 이름으로 고르지 않는다. "그 트랙의 영상 모델(`video_models`)을 내놓은 도구"로 보낸다.

### 4.2 `capabilities` 추가분

```json
{
  "contract": "moonlet-media/1",
  "tool": "shorts-factory",
  "tracks": ["sfw", "nsfw"],
  "kinds": ["image", "video"],
  "data_root": "/Users/stella/Movies/shorts-factory/nsfw/_images",
  "data_roots": [
    "/Users/stella/Movies/shorts-factory/nsfw/_images",
    "/Users/stella/Movies/shorts-factory/sfw/_videos",
    "/Users/stella/Movies/shorts-factory/nsfw/_videos"
  ],
  "models": ["…1단계 그대로(이미지 모델만)…"],
  "video_models": [
    {"name": "wan22-i2v", "title": "Wan 2.2 영상", "note": "고른 장을 첫 장면으로 짧게 움직여요(소리 없음)",
     "input": "image", "tracks": ["sfw", "nsfw"], "fps": 16, "seconds": [2, 3, 5], "default_seconds": 5,
     "sizes": [{"name": "portrait", "width": 480, "height": 832},
               {"name": "landscape", "width": 832, "height": 480},
               {"name": "square", "width": 640, "height": 640}],
     "seconds_per_clip": 70, "audio": false}
  ],
  "video_limits": {"per_request": 4, "prompt_chars": 500}
}
```

| 필드 | 뜻 |
|---|---|
| `kinds`에 `video` | 영상 생성을 받는다. 없으면 Moonlet은 `video_models`가 있어도 쓰지 않는다 |
| `video_models[]` | 영상 모델. 이미지 `models[]`와 **따로** 둔다 — `models[]`에 넣으면 1단계 Moonlet의 이미지 폼에 영상 모델이 뜬다 |
| `video_models[].input` | `image`(i2v)만. 글로만 만드는 t2v는 이번에 없다(생기면 값만 더한다) |
| `fps` | 그 모델이 내는 초당 프레임. Moonlet은 보여 주기만 한다 |
| `seconds` · `default_seconds` | 고를 수 있는 길이(초). 프레임 수(Wan은 4n+1)는 CLI가 맞춘다 |
| `sizes` | 나올 수 있는 크기. **원본 장의 가로세로 비율에 가장 가까운 것을 CLI가 고른다**. Moonlet은 크기 칸을 두지 않는다 |
| `seconds_per_clip` | 예상 시간 계산용(4090 기준 약 70초) |
| `data_roots` | 이 도구가 파일을 둘 수 있는 폴더 전부. 없으면 `[data_root]`로 본다. `data_root`(사건 로그 자리)는 그대로 둔다 |
| `video_limits` | 요청당 영상 후보 수 최대 4개, 움직임 설명 500자 |

### 4.3 `submit` — `kind: "video"`

```json
// stdin
{
  "track": "sfw",
  "kind": "video",
  "requested_by": "moonlet:7",
  "mode": "i2v",                 // i2v(새 세트) | more(같은 세트에 후보 더) | redo(같은 원본·설명으로 새 세트)
  "set": null,                    // more만: 쌓을 영상 세트
  "source": {                     // i2v만. more·redo는 세트에 복사해 둔 원본을 쓴다(null)
    "tool": "image-gen",
    "set": "20261030-210405-비-오는-밤-코기",
    "image": "p1_s230159353",
    "path": "/Users/stella/Pictures/image-gen/20261030-210405-비-오는-밤-코기/p1_s230159353.png"
  },
  "title": "비 오는 밤 코기 — 영상",
  "model": "wan22-i2v",
  "seconds": 5,
  "scenes": [{"prompt": "the corgi shakes off the rain, camera slowly pushes in", "n": 2}],
  "negative": "",
  "seed": null
}
// stdout
{"job": "j_9q2w7e", "set": "20261030-213010-비-오는-밤-코기-영상", "position": 0,
 "estimate": {"images": 2, "seconds": 140, "pod_boot_seconds": 300, "pod_state": "off"}}
```

- `scenes`는 늘 **하나**다(움직임 설명 하나 × 후보 `n`개). 이미지와 같은 모양이라 guard·진행률·`set` 읽기를 그대로 쓴다.
- `source.path`: Moonlet이 원본 도구의 `file --variant=original`로 받아 그 도구의 `data_roots` 안인지 확인한 경로다. stdin으로만 오고 명령줄·사건에는 실리지 않는다.
  - CLI는 이 파일을 새 세트 폴더에 `source.<확장자>`로 **복사**한다. 원본 세트가 나중에 지워져도 영상 세트는 혼자 선다(`more`·`redo`가 이 복사본을 쓴다).
  - CLI는 이 파일이 실제로 있고 png/jpeg인지 본다. 아니면 종료 코드 4(`file_missing`).
- `seconds`가 모델 `seconds`에 없으면 종료 코드 2. `n` 합이 `video_limits.per_request`를 넘으면 종료 코드 6(`limit`).
- `estimate.images`는 **나올 결과 개수**(여기서는 영상 수)다. 이름은 1단계와 맞춰 그대로 둔다.
- `estimate.pod_boot_seconds`: Pod에 영상 모델(Wan)이 아직 없으면 그것을 받는 시간까지 넣는다.
- `mode`가 `scene_more`·`variant`·`resize`이고 `kind: "video"`면 종료 코드 2.
- guard: 움직임 설명도 트랙별 guard를 거친다(`translate`도 그대로 쓴다). 걸리면 종료 코드 3.
- 트랙 `sfw` 영상의 산출물은 `sfw/_videos/` 아래, `nsfw`는 `nsfw/_videos/` 아래에만 쓴다.

### 4.4 `jobs` · `show` · `cancel` · `sets` · `set`

- 작업에 `kind: "video"`가 실린다. `progress`: `{"done": 끝난 영상 수, "total": 영상 수, "percent": 0~100}`.
  `percent`(선택)는 지금 만드는 영상 안의 진행이다 — 영상 하나가 1분 넘게 걸려 `done`만으로는 멈춘 것처럼 보이기 때문이다.
- 영상 세트:

```json
{
  "set": "20261030-213010-비-오는-밤-코기-영상", "track": "sfw", "kind": "video",
  "title": "비 오는 밤 코기 — 영상", "created_at": "2026-10-30T21:30:10+09:00",
  "model": "wan22-i2v", "size": [480, 832], "fps": 16, "seconds": 5, "negative": "",
  "requested_by": "moonlet:7", "legacy": false,
  "source": {"tool": "image-gen", "set": "20261030-210405-비-오는-밤-코기", "image": "p1_s230159353"},
  "jobs": ["j_9q2w7e"],
  "scenes": [{"index": 1, "prompt": "the corgi shakes off the rain, camera slowly pushes in"}],
  "images": [
    {"image": "v1_s88123", "scene": 1, "seed": 88123, "width": 480, "height": 832,
     "seconds": 5.06, "frames": 81, "state": "ok", "hidden": null, "created_at": "…"}
  ]
}
```

- 영상 하나하나도 `images[]`의 한 칸이다(이름을 그대로 둔다 — Moonlet의 장 수·표지·숨김·삭제 처리를 그대로 쓴다). id 형식도 장 id와 같다.
- `source`: 처음 고른 원본 장(경로 없이 도구·세트·장 id만). 원본 세트를 Moonlet이 모르면 무시한다.
- `sets` 요약은 1단계처럼 `images` 대신 `count`·`cover`, 그리고 `kind`.

### 4.5 `file` — 영상의 세 가지 파일

| `--variant` | 영상 세트에서 주는 것 | 저장 위치(세트 폴더 안) |
|---|---|---|
| `thumb` | 포스터 프레임 JPEG, 긴 변 384px | `.thumbs/<id>.jpg` |
| `preview` | 포스터 프레임 JPEG, 긴 변 1280px(영상 크기보다 키우지 않음) | `.preview/<id>.jpg` |
| `original` | 영상 mp4 | `<id>.mp4` |

- **포스터 프레임**: 재생 전에 보여 줄 한 장. 첫 프레임은 원본 장과 같아서 **1초 지점(영상이 1초보다 짧으면 가운데)** 프레임을 쓴다.
- mp4 형식: H.264(`yuv420p`), 소리 없음, **`-movflags +faststart`**(재생에 필요한 목차를 파일 앞에 둔다 — 앞부분만 받고 바로 재생하고, 건너뛰기는 Range 요청으로 그 부분만 받는다).
- 응답의 `mime`은 `video/mp4`. Moonlet 파일 링크는 확장자 `.mp4`를 `video/mp4`로 내준다. `sheet`는 영상 세트에 없다(종료 코드 4).
- 경로는 반드시 `data_roots` 안. 썸네일·포스터는 worker가 영상을 만들 때 함께 만든다.

### 4.6 숨김(노출 판별) — 영상에도

- CLI는 영상마다 프레임 몇 장(예: 0.5초 간격)에 노출 판별을 돌려, 하나라도 걸리면 그 영상의 `hidden`을 적고 `image.hidden` 사건을 낸다.
- **sfw 트랙은 반드시** 돌린다. 원본 장이 안전해도 움직이면서 노출이 생길 수 있다. nsfw는 지금처럼 CLI가 정한다.

### 4.7 `watch` 사건 — `kind` 필드만 더한다

```json
{"seq": 1601, "type": "job.queued",   "job": "j_9q2w7e", "set": "…", "track": "sfw", "kind": "video", "requested_by": "moonlet:7", "position": 0}
{"seq": 1602, "type": "job.progress", "job": "j_9q2w7e", "set": "…", "track": "sfw", "kind": "video", "progress": {"done": 0, "total": 2, "percent": 40}}
{"seq": 1603, "type": "image.added",  "job": "j_9q2w7e", "set": "…", "track": "sfw", "kind": "video", "image": "v1_s88123", "scene": 1}
{"seq": 1605, "type": "job.done",     "job": "j_9q2w7e", "set": "…", "track": "sfw", "kind": "video", "progress": {"done": 2, "total": 2}}
{"seq": 1606, "type": "set.created",  "set": "…", "track": "sfw", "kind": "video", "requested_by": "moonlet:7"}
```

- 새 사건 type은 없다. `job.*`·`image.*`·`set.*`에 `kind`(`image`|`video`, 없으면 image)를 더한다.
- `job.progress`는 `percent`가 바뀔 때 **10% 단위로만** 낸다(1분짜리 영상에 사건이 수백 줄 쌓이지 않게).
- 프롬프트·경로를 넣지 않는 규칙은 그대로다. `translate`·`pod`도 바뀌지 않는다
  (영상 작업이 들어오면 worker가 Pod에 Wan이 있는지 보고 없으면 받는다 — 그 시간은 `estimate.pod_boot_seconds`에).

### 4.8 호환 점검

| 짝 | 결과 |
|---|---|
| 1단계 Moonlet + 2단계 CLI | 영상 모델은 `video_models`라 이미지 폼에 안 뜬다. 앱 밖 영상 세트는 비공개 기록에 "이미지 N장"으로 보이고 파일은 `data_root` 밖이라 "파일이 없어요"(새지 않음) |
| 2단계 Moonlet + 1단계 CLI | `video_models`가 없으니 "영상 생성"은 "준비 중", [영상으로 만들기] 단추는 안 보인다 |
| 2단계 Moonlet + 2단계 CLI | 영상 생성이 열린다 |

### 4.9 CLI 쪽 준비물 요약

1. shorts-factory `tracks`에 `sfw`, `kinds`에 `video`. sfw 이미지 모델은 내놓지 않는다.
2. `video_models`·`video_limits`·`data_roots`를 `capabilities`에.
3. `submit kind=video`(mode `i2v`·`more`·`redo`): 원본 복사 → Wan i2v → mp4(H.264, faststart) → 포스터 JPEG 둘 → 노출 판별.
4. `set`·`sets`·`jobs`·`show`·사건에 `kind`, 영상 칸의 `seconds`·`frames`, 세트의 `source`·`fps`·`seconds`.
5. 가짜 백엔드(`--backend dummy`)가 작은 mp4(예: 단색 1초)와 포스터를 만들어 GPU 없이 위 흐름이 돈다.

## 5. 3단계 추가분 — 쇼츠 제작 프로젝트와 캐릭터 (설계 AR-23)

CLI(`shorts-factory`·`media-kit`) 쪽이 구현할 명세다. 위 1단계(1~3절)와 2단계 추가분(4절)에 **더하는 것만** 적었다.
계약 버전은 그대로 `moonlet-media/1`이다. kind·필드·명령 하나(`shorts-update`)를 더할 뿐이라, 2단계 Moonlet과 3단계 CLI도 서로 돈다(5.6절).

- **쇼츠**: 대본 → 씬 → 내레이션 → 키프레임 → 클립 → 편집을 거쳐 세로 영상 한 편(`final.mp4`)을 만드는 제작 프로젝트. 지금 `shorts new/plan/tts/keyframe/gen/edit`이 하는 일이다(`docs/runbook.md`).
- **캐릭터**: 여러 장면에서 같은 얼굴을 쓰려고 등록해 둔 참고 이미지 묶음. 참고 이미지(FaceID)로 바로 쓰고, LoRA(얼굴을 고정하는 추가 학습 파일)를 학습하면 더 잘 고정된다. 지금 `characters.py`·`scripts/train_lora.sh`.

### 5.0 핵심 결정 — 쇼츠·캐릭터도 "세트"로 낸다

| 무엇 | 세트 `kind` | 세트 이름(`set`) | 폴더 |
|---|---|---|---|
| 쇼츠 프로젝트 | `shorts` | 프로젝트 폴더 이름 그대로 (앱에서 만든 것은 `20261031-101500-<제목>`) | `<DATA>/<track>/<set>/` — **지금 `shorts new`와 같은 자리** |
| 캐릭터 | `character` | `char.<캐릭터 이름>` (예 `char.mina`) | `<DATA>/nsfw/_characters/<이름>/` — 지금 자리 그대로 |

- 1·2단계 명령(`sets`·`set`·`file`·`delete`·`watch`·`submit`·`jobs`·`show`·`cancel`)을 그대로 쓴다. 새 명령은 씬 고치기 `shorts-update` 하나뿐이다.
- 쇼츠의 키프레임·클립·초안·완성 영상, 캐릭터의 참고 이미지는 모두 그 세트의 `images[]` 한 칸이다. 그래서 Moonlet의 서명 링크·숨김·지우기·기록 맞추기를 그대로 쓴다.
- 앱에서 만든 프로젝트도 지금 `shorts` 명령이 아는 폴더에 둔다. 집주인이 Claude 세션에서 `shorts keyframe <set> --only 3`처럼 이어서 고쳐도 같은 프로젝트다.
- 한 도구 안에서 세트 이름이 겹치면 안 된다. 쇼츠 프로젝트 이름은 `_`로 시작하지 않고(트랙 폴더의 `_images`·`_videos`·`_characters`와 겹치지 않게), `char.`로 시작하는 이름은 캐릭터만 쓴다.

### 5.1 `capabilities` 추가분

```json
{
  "contract": "moonlet-media/1",
  "tool": "shorts-factory",
  "tracks": ["sfw", "nsfw"],
  "kinds": ["image", "video", "shorts", "character"],
  "data_roots": [
    "/Users/stella/Movies/shorts-factory/nsfw/_images",
    "/Users/stella/Movies/shorts-factory/sfw/_videos",
    "/Users/stella/Movies/shorts-factory/nsfw/_videos",
    "/Users/stella/Movies/shorts-factory/sfw",
    "/Users/stella/Movies/shorts-factory/nsfw"
  ],
  "characters": [
    {"name": "mina", "title": "미나", "lora": true, "lora_state": "ready", "tracks": ["nsfw"]}
  ],
  "shorts": {
    "tracks": ["sfw", "nsfw"],
    "seconds": [15, 30, 60],
    "default_seconds": 30,
    "scenes_max": 15,
    "scene_seconds_max": 5,
    "script_chars": 2000,
    "styles": [
      {"name": "illust", "title": "일러스트", "note": "선명한 디지털 그림", "audience": "family", "tracks": ["sfw", "nsfw"]},
      {"name": "photo", "title": "실사", "note": "사진처럼", "audience": "family", "tracks": ["sfw"]},
      {"name": "lustify", "title": "실사(비공개)", "note": "캐릭터 고정 가능", "audience": "owner", "tracks": ["nsfw"]}
    ],
    "default_style": {"sfw": "illust", "nsfw": "lustify"},
    "voices": [{"name": "Yuna", "title": "유나"}],
    "rates": [{"name": "slow", "title": "느리게"}, {"name": "normal", "title": "보통"}, {"name": "fast", "title": "빠르게"}],
    "default_rate": "normal",
    "seconds_per_keyframe": 10,
    "seconds_per_clip": 70
  },
  "character_limits": {"refs_min": 1, "refs_max": 20, "train_refs_min": 8}
}
```

| 필드 | 뜻 |
|---|---|
| `kinds`에 `shorts` | 아래 쇼츠 명세를 구현했다. 없으면 Moonlet은 "쇼츠 제작"을 "준비 중"으로 둔다 |
| `kinds`에 `character` | 캐릭터 세트(만들기·학습·지우기)를 구현했다. 없으면 "캐릭터"는 "준비 중" |
| `data_roots`에 `<DATA>/sfw`·`<DATA>/nsfw` | 쇼츠 프로젝트 폴더가 트랙 폴더 바로 아래 있어서다. 캐릭터 폴더(`nsfw/_characters`)도 여기 든다 |
| `characters[].tracks` | 그 캐릭터를 쓸 수 있는 트랙. **없으면 `["nsfw"]`로 본다.** Moonlet은 `nsfw`가 든 캐릭터만, 비공개 메뉴에서만 보여 준다. 지금 낸 `{name, lora}`는 그대로 두고 `title`·`lora_state`·`tracks`만 더한다 |
| `characters[].lora_state` | `none`(참고 이미지만) · `training` · `ready` · `failed`. `lora`(bool)는 `ready`와 같다 — 옛 값이라 남긴다 |
| `shorts.styles[].audience` | 레시피와 같은 규칙: `family`면 가족 메뉴에도, `owner`면 비공개 메뉴에만. **없으면 `owner`** |
| `shorts.styles[].tracks` | 그 화풍이 키프레임을 그릴 수 있는 트랙. nsfw 모델을 쓰는 화풍은 `["nsfw"]`만 |
| `seconds_per_keyframe` · `seconds_per_clip` | 예상 시간 계산용(4090 기준 키프레임 약 10초, 클립 약 70초) |
| `character_limits` | 참고 이미지 수. LoRA 학습은 8장 이상(적으면 얼굴이 잘 안 묶인다) |

### 5.2 쇼츠

#### 5.2.1 단계와 `submit` 모드

쇼츠의 오래 걸리는 일은 모두 `submit --json [--dry-run] -`(kind `shorts`)로 대기열에 넣는다. 한 단계 = 한 작업(job)이다.

| `mode` | 단계 | 하는 일 | Pod | 걸리는 시간(예) |
|---|---|---|---|---|
| `new` | 대본 → 씬 | 새 프로젝트를 만들고 대본을 씬으로 나눈다(`plan` — 로컬 `claude -p`) | 안 씀 | 1분 안 |
| `plan` | 대본 → 씬(다시) | 고친 대본으로 씬을 **새로** 나눈다. 지금 씬·키프레임·클립을 버린다(`.trash`) | 안 씀 | 1분 안 |
| `narration` | 내레이션 | 씬마다 내레이션 음성(TTS)을 만들고 씬 길이를 맞춘 뒤, 들어 볼 **초안 영상**(`draft`)을 만든다 | 안 씀 | 1분 안 |
| `keyframes` | 키프레임 | 씬마다 첫 장면 그림 1장 | 씀 | 씬당 약 10초 |
| `clips` | 클립 | 씬마다 키프레임을 움직여 클립 1개(Wan i2v, 2단계와 같은 모델) | 씀 | 씬당 약 70초 |
| `edit` | 편집 | 클립 + 내레이션 + 자막 → `final.mp4`(1080×1920, 30fps) | 안 씀 | 1분 안 |

```json
// stdin — 새 프로젝트
{
  "track": "sfw",
  "kind": "shorts",
  "requested_by": "moonlet:7",
  "mode": "new",
  "set": null,
  "title": "비 오는 밤 골목 카페",
  "script": "비 오는 밤, 골목 끝 작은 카페에 노란 우비를 입은 코기가 들어온다. …",
  "seconds": 30,
  "style": "illust",
  "cast": []
}
// stdin — 단계 실행
{"track": "sfw", "kind": "shorts", "requested_by": "moonlet:7", "mode": "keyframes", "set": "20261031-101500-비-오는-밤-골목-카페", "only": null}
{"track": "sfw", "kind": "shorts", "requested_by": "moonlet:7", "mode": "clips", "set": "…", "only": [3]}
{"track": "sfw", "kind": "shorts", "requested_by": "moonlet:7", "mode": "narration", "set": "…", "rate": "normal"}
// stdout
{"job": "j_4k2m9q", "set": "20261031-101500-비-오는-밤-골목-카페", "position": 0,
 "estimate": {"images": 6, "seconds": 60, "pod_boot_seconds": 300, "pod_state": "off"}}
```

- `script`: 한국어 그대로. 대본이 짧은 주제 한 줄이어도 된다(그러면 `plan`이 대본을 지어 씬마다 `narration`에 넣는다). `script_chars`를 넘으면 종료 코드 6.
- `seconds`: 목표 길이. `plan`은 씬을 `scene_seconds_max`(5초) 이하로, `scenes_max` 이하로 나눈다.
- 앱에서 만든 프로젝트의 씬은 모두 `kind: "ai"`다(카드 장면은 만들지 않는다).
- `style`: `shorts.styles`의 이름. 그 트랙에서 쓸 수 없으면 종료 코드 2. 프로젝트에 적어 두고 키프레임 단계가 쓴다.
- `cast`: 출연 캐릭터 이름들. **트랙이 `nsfw`일 때만** 받는다. `sfw`에서 비어 있지 않으면 종료 코드 2(`track_not_allowed`). 1단계 이미지 요청의 `character`도 같은 규칙이다(지금 `tool.py` `extend_plan`은 트랙과 상관없이 nsfw 캐릭터를 찾는다 — 고칠 것).
- `only`: 그 단계를 이 씬들만(씬 `id` 목록). `null`이면 "아직 없거나 낡은(stale) 씬 전부". 이미 있는 것을 다시 만들면 앞 파일은 `.trash`로 옮긴다.
- `rate`: `narration`만. `shorts.rates`의 이름(목소리는 지금 `Yuna` 하나).
- `estimate.images`: 그 단계가 만들 결과 수(키프레임 장 수·클립 수). `new`·`plan`·`narration`·`edit`는 1.
- 단계 순서는 CLI가 지킨다. 앞 단계가 안 됐으면 종료 코드 5(`not_ready`)와 이유 한 문장:
  - `keyframes`: 씬이 있어야 한다.
  - `clips`: 그 씬의 키프레임이 있고 낡지 않아야 한다.
  - `edit`: 모든 씬에 낡지 않은 클립이 있어야 한다. **sfw에서는 숨긴(노출 판별에 걸린) 키프레임·클립이 하나라도 있으면 거절**(`hidden_parts`) — 가족에게 보일 완성 영상에 숨긴 장면이 들어가지 않게.
  - 내레이션은 필수가 아니다. 모든 씬의 `narration`이 비어 있으면 소리 없는 쇼츠가 된다.
- 한 프로젝트에 대기·실행 중인 작업이 있으면 다른 단계 `submit`·`shorts-update`는 종료 코드 5(`busy`). 같은 폴더를 두 작업이 동시에 고치지 않게.
- guard(금칙어 검사): `script`·씬의 `narration`·`caption`·그림·움직임 설명 모두 트랙별 규칙. 걸리면 종료 코드 3과 `detail.scenes`(씬 id).
- 트랙 `sfw` 프로젝트는 `<DATA>/sfw/` 아래, `nsfw`는 `<DATA>/nsfw/` 아래에만 쓴다. sfw 프로젝트는 nsfw 모델·캐릭터를 쓰지 않는다.

#### 5.2.2 `shorts-update --json -` — 씬 고치기 (새 명령)

사람이 씬 내용을 고칠 때 부른다. 대기열을 거치지 않고 바로 저장한다(번역 때문에 30초 안, Moonlet 제한 60초).

```json
// stdin
{
  "track": "sfw",
  "set": "20261031-101500-비-오는-밤-골목-카페",
  "requested_by": "moonlet:7",
  "title": "비 오는 밤 골목 카페",
  "scenes": [
    {"id": 2, "narration": "코기는 창가 자리에 앉는다.", "caption": "창가 자리",
     "picture": "창가 자리에 앉은 노란 우비 코기, 창밖에 비", "motion": "빗방울이 창을 타고 흐르고 카메라가 천천히 다가간다"},
    {"id": 4, "delete": true},
    {"id": null, "after": 5, "narration": "…", "picture": "…", "motion": "…"}
  ]
}
// stdout — `set`과 같은 모양 + checks
{
  "set": "…", "kind": "shorts", "…": "…(5.2.3 모양 전부)",
  "checks": [
    {"id": 2, "field": "picture", "english": "a corgi in a yellow raincoat sitting by the window, rain outside", "translated": true, "guard": {"ok": true}},
    {"id": 2, "field": "motion", "english": "raindrops run down the window, camera slowly pushes in", "translated": true, "guard": {"ok": true}}
  ]
}
```

- 준 칸만 바꾼다. `picture`(그림 설명)·`motion`(움직임 설명)은 한국어로 써도 된다 — CLI가 `translate`와 같은 방법으로 영어로 옮겨 `keyframe_prompt`·`prompt`에 넣고, 원문은 `picture`·`motion`에 남긴다.
- guard에 하나라도 걸리면 **아무것도 저장하지 않고** 종료 코드 3(`detail.scenes`에 씬 id). 다 저장하거나 하나도 안 하거나다.
- 새 씬은 `id: null`과 `after`(그 씬 뒤, 0이면 맨 앞). CLI가 새 `id`를 준다. `id`는 다시 쓰지 않는다(파일 이름에 쓰여서).
- 씬 순서 바꾸기는 이번에 없다.
- 고치면 뒤 단계가 낡는다(`stale`) — CLI가 표시한다:

| 바꾼 칸 | 낡는 것 |
|---|---|
| `narration` | 그 씬의 내레이션·초안·완성 영상 |
| `caption` | 완성 영상 |
| `picture` | 그 씬의 키프레임·클립·완성 영상 |
| `motion` | 그 씬의 클립·완성 영상 |
| 씬 추가·삭제 | 내레이션(길이)·초안·완성 영상 |

- `legacy: true`인 프로젝트(5.2.4)는 고치지 않는다(종료 코드 5, `legacy`).

#### 5.2.3 `set --json <set>` — 쇼츠 프로젝트

```json
{
  "set": "20261031-101500-비-오는-밤-골목-카페",
  "track": "sfw",
  "kind": "shorts",
  "title": "비 오는 밤 골목 카페",
  "created_at": "2026-10-31T10:15:00+09:00",
  "requested_by": "moonlet:7",
  "legacy": false,
  "model": "illust",
  "style": "illust",
  "seconds": 30,
  "rate": "normal",
  "cast": [],
  "script": "비 오는 밤, 골목 끝 작은 카페에 …",
  "jobs": ["j_4k2m9q"],
  "count": 6,
  "cover": "final",
  "steps": {
    "scenes":    {"state": "done"},
    "narration": {"state": "stale", "scenes": [2]},
    "keyframes": {"state": "done"},
    "clips":     {"state": "todo", "scenes": [1, 2, 3, 5, 6, 7]},
    "edit":      {"state": "todo"}
  },
  "total_seconds": 29.4,
  "scenes": [
    {"id": 1, "index": 1, "kind": "ai",
     "narration": "비 오는 밤, 골목 끝 작은 카페.", "caption": "",
     "picture": "비 오는 밤 골목 끝 작은 카페", "keyframe_prompt": "a tiny cafe at the end of an alley on a rainy night",
     "motion": "", "prompt": "rain falls, warm light flickers in the window", "camera": "slow push in",
     "duration": 4.2, "keyframe": "k1", "clip": null, "stale": [], "warnings": [], "characters": []}
  ],
  "images": [
    {"image": "k1", "role": "keyframe", "scene": 1, "width": 768, "height": 1344, "state": "ok", "hidden": null, "created_at": "…"},
    {"image": "c1", "role": "clip", "scene": 1, "width": 480, "height": 832, "seconds": 5.06, "state": "ok", "hidden": null, "created_at": "…"},
    {"image": "draft", "role": "draft", "scene": null, "width": 1080, "height": 1920, "seconds": 29.4, "state": "ok", "hidden": null, "created_at": "…"},
    {"image": "final", "role": "final", "scene": null, "width": 1080, "height": 1920, "seconds": 29.4, "state": "ok", "hidden": null, "created_at": "…"}
  ]
}
```

- `steps.*.state`: `todo`(안 함) · `running` · `done` · `stale`(앞을 고쳐 다시 해야 함) · `blocked`(앞 단계가 안 됨). `scenes`는 그 상태인 씬 id(씬별 단계만).
- `scenes[]`는 **재생 순서**. `index`는 화면 표시용 순번, `id`는 바뀌지 않는 번호.
- `scenes[].keyframe`·`clip`: 그 씬의 지금 파일 id(`images[]`에 있음). 없으면 null.
- `scenes[].warnings`: 사람에게 보일 한국어 한 문장들. 예: "내레이션이 5초보다 길어 그림이 멈춰 보일 수 있어요 — 씬을 나눠 주세요".
- `images[].role`: `keyframe`·`clip`·`draft`(내레이션 단계의 들어 보기용)·`final`. id는 `k<씬 id>`·`c<씬 id>`·`draft`·`final` — 1단계 장 id 형식(`^[0-9A-Za-z_-]{1,64}$`) 안이다.
- `count` = 씬 수, `cover` = `final`이 있으면 `final`, 없으면 숨기지 않은 첫 키프레임. **쇼츠·캐릭터 세트는 `count`·`cover`를 `set`에도 꼭 싣는다**(Moonlet은 이 kind에서 `images[]`로 세지 않는다).
- `model`: 화풍 이름(기록 목록 표시용).
- 내레이션 음성 파일은 `images[]`에 싣지 않는다 — 앱에 소리 노드가 없어 초안 영상으로 듣는다.
- `sets` 요약은 1단계처럼 `scenes`·`images`·`script`를 빼고 `count`·`cover`·`steps`를 준다.

#### 5.2.4 앱 밖에서 만든 프로젝트(옛 프로젝트 포함)

- `sets`에 함께 낸다(`kind: "shorts"`). `requested_by`가 없으니 Moonlet은 1단계 규칙대로 **집주인·비공개로** 들인다.
- 앱 필드(`style`·`picture` 등)가 없거나 카드 장면(`kind: "card"`)이 있는 프로젝트는 `legacy: true`. Moonlet은 보기만 한다(완성 영상·씬 목록). 카드 장면의 그림은 `images[]`에 없다(카드는 편집 때 그린다).
- `final.mp4`만 있고 `keyframes/`·`clips/`가 일부 없어도 된다 — 있는 것만 `images[]`에.

#### 5.2.5 `file` — 쇼츠

| `role` | `thumb`·`preview` | `original` |
|---|---|---|
| `keyframe` | JPEG(긴 변 384 / 1280) | png |
| `clip`·`draft`·`final` | 1초 지점 포스터 JPEG(2단계와 같다) | mp4(H.264 `yuv420p`, `-movflags +faststart`). `draft`·`final`은 AAC 소리 포함 |

- 저장 위치: 프로젝트 폴더 안 `.thumbs/`·`.preview/`. 원본은 지금 자리(`keyframes/scene_01.png`, `clips/scene_01.mp4`, `build/draft.mp4`, `final.mp4`).

#### 5.2.6 숨김(노출 판별)

- **sfw 프로젝트는 반드시** 키프레임·클립(프레임 몇 장)·완성 영상에 노출 판별을 돌리고, 걸리면 그 칸의 `hidden`과 `image.hidden` 사건을 낸다(4.6과 같다).
- 숨긴 키프레임이 있는 씬은 `steps.clips`에서 `blocked`. 사람은 그림 설명을 고쳐 키프레임을 다시 만든다.

#### 5.2.7 `delete` — 쇼츠

- `delete <set>`: 프로젝트 통째로 `.trash`. `delete <set> <image>`는 쇼츠에서는 받지 않는다(종료 코드 2) — 씬 지우기는 `shorts-update`의 `delete`.

### 5.3 캐릭터

#### 5.3.1 `submit` — `kind: "character"`

| `mode` | 하는 일 | 대기열 | Pod |
|---|---|---|---|
| `new` | 참고 이미지를 복사해 캐릭터를 등록한다. 바로 쓸 수 있다(FaceID) | **안 거침** — 바로 끝나고 `job: null` | 안 씀 |
| `train` | LoRA 학습(`train_lora.sh`가 하는 일) | 거침 | 씀 |

```json
// new
{
  "track": "nsfw",
  "kind": "character",
  "requested_by": "moonlet:1",
  "mode": "new",
  "name": "mina",
  "title": "미나",
  "description": "20대 후반 여성, 긴 생머리 검은 머리, 갈색 눈",
  "refs": [
    {"tool": "shorts-factory", "set": "20261031-090000-미나-정면", "image": "p1_s1234",
     "path": "/Users/stella/Movies/shorts-factory/nsfw/_images/20261031-090000-미나-정면/p1_s1234.png"}
  ]
}
// stdout
{"job": null, "set": "char.mina", "position": null, "estimate": null}

// train
{"track": "nsfw", "kind": "character", "requested_by": "moonlet:1", "mode": "train", "set": "char.mina"}
// stdout
{"job": "j_7t3r1x", "set": "char.mina", "position": 0,
 "estimate": {"images": 1, "seconds": 900, "pod_boot_seconds": 300, "pod_state": "off"}}
```

- **트랙은 `nsfw`만.** `sfw`면 종료 코드 2(`track_not_allowed`).
- `name`: `^[a-z0-9][a-z0-9_-]{1,31}$`(LoRA 파일 이름 `char_<name>`에 쓰여 영문 소문자). 이미 있으면 종료 코드 5(`exists`). `title`은 화면 표시용(한국어 가능).
- `description`: 한국어 가능 — CLI가 영어로 옮겨 `character.json`의 `description`에 넣는다. guard를 거친다(걸리면 종료 코드 3).
- `refs[].path`: 2단계 `source.path`와 같다. Moonlet이 원본 도구 `file --variant=original`로 받아 그 도구 `data_roots` 안인지 확인한 경로다. CLI는 png/jpeg인지 보고 `ref_01.png` …로 **복사**한다. `refs_min`~`refs_max`를 벗어나면 종료 코드 6.
- `train`: 참고 이미지가 `train_refs_min`(8)장 미만이면 종료 코드 6. 캡션은 CLI가 정한다(지금 스크립트처럼 트리거 단어 중심). 학습 중이면 `lora_state: training`, 끝나면 `ready`. 다시 학습하면 앞 LoRA를 `.trash`로.
- 캐릭터를 쓰는 작업이 대기·실행 중이면 `train`·`delete`는 종료 코드 5(`busy`).

#### 5.3.2 `set --json char.<name>` — 캐릭터

```json
{
  "set": "char.mina",
  "track": "nsfw",
  "kind": "character",
  "title": "미나",
  "created_at": "2026-10-31T09:30:00+09:00",
  "requested_by": "moonlet:1",
  "legacy": false,
  "model": null,
  "count": 12,
  "cover": "r1",
  "character": {
    "name": "mina",
    "description": "adult woman in her late 20s, long straight black hair, brown eyes",
    "trigger": "mina woman",
    "lora_state": "ready",
    "lora_at": "2026-10-31T10:02:00+09:00"
  },
  "jobs": ["j_7t3r1x"],
  "scenes": [],
  "images": [
    {"image": "r1", "role": "ref", "width": 832, "height": 1216, "state": "ok", "hidden": null, "created_at": "…",
     "from": {"tool": "shorts-factory", "set": "20261031-090000-미나-정면", "image": "p1_s1234"}}
  ]
}
```

- 참고 이미지 id는 `r<번호>`. `file`은 1단계 장과 같다(thumb·preview JPEG, original png).
- `track`은 늘 `nsfw`. 지금 `sfw/_characters`에 캐릭터가 있어도 **`sets`에 내지 않는다**(가족 메뉴 캐릭터는 이번 범위 밖).
- Claude 세션의 `shorts char add`로 만든 캐릭터도 `sets`에 낸다(`requested_by` 없음, `from` 없음). `lora.safetensors`가 있으면 `lora_state: ready`.
- `delete char.<name>`: 캐릭터 폴더를 `.trash`로(30일). Pod의 `char_<name>.safetensors`도 지운다(Pod이 꺼져 있으면 다음 기동 때 올리지 않으면 된다). `delete char.<name> <r id>`는 받지 않는다(종료 코드 2).
- Moonlet은 캐릭터 세트를 누가 만들었든(`requested_by`·`track`이 무엇이든) **집주인·비공개(nsfw)로** 들인다.

### 5.4 `jobs`·`show`·`watch` 사건 추가분

- 작업·사건에 `kind`(`shorts`·`character`)와 **`step`**(= 그 작업의 `mode`)을 더한다. `show`에도 `step`을 싣는다(Moonlet은 알림 문구를 `step`으로 고른다).

```json
{"seq": 2101, "type": "job.queued",   "job": "j_4k2m9q", "set": "…", "track": "sfw", "kind": "shorts", "step": "keyframes", "requested_by": "moonlet:7", "position": 0}
{"seq": 2102, "type": "job.progress", "job": "j_4k2m9q", "set": "…", "track": "sfw", "kind": "shorts", "step": "keyframes", "progress": {"done": 2, "total": 6}}
{"seq": 2103, "type": "image.added",  "job": "j_4k2m9q", "set": "…", "track": "sfw", "kind": "shorts", "image": "k3", "scene": 3, "role": "keyframe"}
{"seq": 2104, "type": "image.hidden", "set": "…", "track": "sfw", "kind": "shorts", "image": "k3", "hidden": {"label": "exposed", "score": 0.83}}
{"seq": 2105, "type": "job.done",     "job": "j_4k2m9q", "set": "…", "track": "sfw", "kind": "shorts", "step": "keyframes", "progress": {"done": 6, "total": 6}}
{"seq": 2106, "type": "set.changed",  "set": "…", "track": "sfw", "kind": "shorts"}
{"seq": 2201, "type": "job.progress", "job": "j_7t3r1x", "set": "char.mina", "track": "nsfw", "kind": "character", "step": "train", "progress": {"done": 0, "total": 1, "percent": 40}}
{"seq": 2202, "type": "set.created",  "set": "char.mina", "track": "nsfw", "kind": "character", "requested_by": "moonlet:1"}
```

- 새 사건 type은 없다.
- `shorts-update`로 고치면 `set.changed`를 낸다.
- `clips`·`train`은 2단계처럼 `percent`(10% 단위)를 싣는다.
- 프롬프트·대본·내레이션·캐릭터 묘사·경로는 사건에 넣지 않는다(1단계 규칙). 캐릭터 이름은 세트 이름(`char.mina`)이라 들어간다 — 사건은 맥 안과 Moonlet 서버 안에서만 돈다.

### 5.5 CLI 쪽 준비물 요약

1. `kinds`에 `shorts`·`character`, `capabilities.shorts`·`character_limits`, `characters[]`에 `title`·`lora_state`·`tracks`, `data_roots`에 트랙 폴더.
2. `submit kind=shorts`(mode `new`·`plan`·`narration`·`keyframes`·`clips`·`edit`) — 지금 `plan`·`tts`·`keyframe`·`gen`·`edit` 함수를 worker 작업으로 감싼다. 단계 순서·`busy`·sfw `hidden_parts` 검사.
3. 새 명령 `shorts-update --json -`(번역·guard·낡음 표시, 전부 아니면 전무).
4. `sets`·`set`에 쇼츠 프로젝트(5.2.3 모양, `steps`·`count`·`cover`)와 캐릭터(5.3.2 모양, nsfw만).
5. `submit kind=character`(mode `new` 바로 끝, `train` 대기열), `delete char.<name>`.
6. 1단계 이미지 요청·쇼츠 `cast`의 캐릭터는 **nsfw 트랙에서만**(지금 `extend_plan` 고치기).
7. sfw 프로젝트의 노출 판별(키프레임·클립·완성), 사건 `kind`·`step`.
8. 가짜 백엔드(`--backend dummy`)로 쇼츠 6단계와 캐릭터 `new`·`train`이 GPU 없이 돈다(작은 png·mp4, 학습은 빈 파일).

### 5.6 호환 점검

| 짝 | 결과 |
|---|---|
| 2단계 Moonlet + 3단계 CLI | 앱 밖에서 만든 쇼츠·캐릭터 세트가 비공개 기록에 "이미지 N장"처럼 보이고, 열면 어색하게 그려진다(가족 메뉴로 새는 일은 없다 — 앱 밖 세트는 비공개로 들어간다) → **Moonlet 3단계 PR-A를 먼저 머지하면 생기지 않는다**(화면이 모르는 kind는 기록에서 빼고 열지 않는다) |
| 3단계 Moonlet + 2단계 CLI | `kinds`에 `shorts`·`character`가 없으니 홈의 "쇼츠 제작"·"캐릭터"는 "준비 중" 그대로 |
| 3단계 Moonlet + 3단계 CLI | 쇼츠 제작(두 메뉴)과 캐릭터(비공개 메뉴)가 열린다 |
