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
| `shorts-factory` | `sfw`, `nsfw` | `image`(nsfw만) | `video`, `shorts`, `character` |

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

- `thumb`: 긴 변 384px JPEG(품질 80). `preview`: 긴 변 1280px JPEG. `original`: 원본 png(2단계부터 mp4도).
- 썸네일은 worker가 장을 만들 때 함께 만든다. 없으면 `file`이 그 자리에서 만들고 돌려준다(옛 기록 14건).
- 저장 위치: 세트 폴더 안 `.thumbs/`·`.preview/`. 원본 옆이라 세트를 지우면 같이 지워진다.
- 반드시 `data_root` 아래 경로만 돌려준다. Moonlet은 실제 경로(realpath)가 `data_root` 밖이면 거절한다.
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
