# 공통 채팅 기반(chat core) — 설계

그리핀의 대화 엔진(ccengine)과 대화 화면을 여러 기능이 함께 쓰는 기반으로 나누고, 기능마다 "플러그인"이 하네스와 지원 기능을 내놓게 한다.
첫 적용 대상은 기존 그리핀과 tf 모듈 대화(앱 tf 메뉴에서 모듈과 나누는 읽기 전용 대화)다. 근거: issue #571.

- **하네스(harness)**: 한 턴을 돌릴 환경 전부 — 시스템 프롬프트, 백엔드·모델, 실행 위치, 스킬·MCP·도구, 권한, 맥락.
- **capability**: 플러그인이 "이 기능을 지원한다"고 선언한 칸. 화면 데이터와 서버 실행 권한이 같은 선언을 따른다.
- **소속(scope)**: 세션이 어느 기능·대상 것인지. 목록·홈·뱃지는 소속으로 거른다.

## 단계

| 단계 | 하는 일 | 보이는 변화 |
|---|---|---|
| 1 | 이 문서 · 엔진 세션 소속(표 9) · 플러그인 등록 꼴(`chat_plugins.py`) · tf 모듈 하네스 함수(`tf_module.module_harness`) | 없음 |
| 2 | 그리핀을 공통 기반 위로: `cc_view`의 backend 분기 → capability, 앱 그리핀 부품을 그리핀 메뉴 밖에서도 띄움 | 없음 — 그리핀 그대로 |
| 3 | tf 모듈 대화를 엔진 세션 + 그리핀 세션 화면으로(아래 "3단계 기준" 표 · "3단계에서 한 것") | tf 모듈 대화 화면 |

## 지금 구조(1단계 기준 `main`에서 확인)

- `server/moonlet_server/cc.py`: Moonlet 서버가 별도 프로세스인 ccengine을 HTTP로 부르고, 사건 흐름(`/v1/events`)을 받아 화면 주제를 갱신한다.
- `server/moonlet_server/ccengine/`: 세션·턴·사건 저장(`store.py`, 엔진 전용 `engine.db`), 턴 실행(`runner.py`), backend별 실행(`backends/`).
  - 그리핀 하네스는 `Engine._argv`에 묶여 있다: `worker.base_context`(그리핀 안내) · `worker.plugin_dirs`(스킬) · `worker.mcp_configs` + 엔진 MCP 둘(승인·tf 창구) · `--permission-prompt-tool`(승인 카드) · `--permission-mode acceptEdits`.
    (LEADER-935부터 그리핀·tf_module·nova가 받는 것은 엔진 안 에이전트 프로필 `ccengine/profile.py` 한 꼴로 모였다 — 아래 "에이전트 프로필".)
- `server/moonlet_server/tf_module.py`의 `ModuleChat`: 서버가 claude를 직접 한 번씩 띄운다. 대화는 서버 메모리에만 있고(재시작하면 사라짐), 매 질문마다 지난 대화를 글로 붙인다. (3단계에서 엔진 세션으로 옮기고 걷었다.)
- 화면: 그리핀은 `cc_view.py`(네이티브 화면 데이터)·`ui/screens/cc.py`(SDUI) + 앱 `core/griffin`·`ui/griffin`. 모듈 대화는 `ui/screens/tf.py`(SDUI) 따로.
  (LEADER-936부터 앱 공통 대화 부품은 `core/chat`·`ui/chat`, 그리핀만 쓰는 것만 `core/griffin`·`ui/griffin` — 아래 "앱 파일 위치".)

## 책임 경계

```mermaid
flowchart TB
  subgraph APP["앱(client) — 공통 채팅 부품"]
    L["세션 목록 줄<br/>상태 점·제목·아래 줄·⋮·밀어서 보관"]
    S["세션 화면<br/>앱 바·타임라인·입력창"]
  end
  subgraph SRV["Moonlet 서버"]
    V["화면 데이터(cc_view)<br/>칸을 채우거나 비움"]
    P["플러그인 등록(chat_plugins.py)<br/>소속 · capability · 하네스"]
    G["griffin"]
    T["tf_module(3단계)"]
  end
  subgraph ENG["ccengine — 공통 코어"]
    C["세션·턴·사건 저장 · 실행·중지·대기열 · 소속별 목록"]
    B["backend(claude·codex·…)"]
  end
  P --> G & T
  V -- "capability를 읽는다" --> P
  V -- "HTTP" --> C
  C --> B
  P -. "하네스" .-> C
  L & S -- "칸만 본다(기능 이름으로 나누지 않음)" --> V
```

| 자리 | 맡는 것 | 맡지 않는 것 |
|---|---|---|
| **공통 코어**(ccengine) | 세션 만들기·목록·이어 하기·보관 · 사건 저장 · 턴 실행·중지·대기열 · 실시간 사건 · 소속별 목록 | 기능별 프롬프트·도구 고르기, 화면 모양 |
| **플러그인**(서버 안 등록형) | 소속 이름 · capability 선언 · 하네스 만들기 · 확장(메시지 추가 카드 등, 향후) | 저장·실행 흐름(코어 것을 쓴다) |
| **기능별 화면** | 어느 메뉴에 붙나 · 앱 바 아래 줄 같은 맥락 글 | 타임라인·입력창·목록 줄 자체(공통 부품) |

### 앱 파일 위치(LEADER-936 1단계)

| 자리 | 앱 위치 | 들어 있는 것 |
|---|---|---|
| 공통 부품 | `shared/ui/.../chat/` | 세션 화면 `ChatSessionScreen`·상태 `ChatSession` · 목록 `ChatListScreen`·`ChatListState` · 새 대화 `ChatNewScreen`·`ChatNewState` · 작은 화면 `ChatPageScreen` · 말풍선·타임라인 `ChatBubble`·`ChatItems` · 찾기 `ChatFind` · 시트 `ChatSheets` · 화면 등록 `ChatScreens`·경로 `ChatRoutes` |
| 공통 데이터 | `shared/core/.../chat/` | 화면 데이터 `ChatView`·`ChatList`·`ChatNew`·`ChatPage`·`ChatDo` · 서버 창구 `ChatRepository`·`ChatApi` · 기기 기억 `ChatCache` · 먼저 바꾼 줄 `ChatRowChanges` · 계약 `ChatBackend`·`ChatSpace` |
| 그리핀 플러그인 | `shared/ui/.../griffin/` · `shared/core/.../griffin/` | 홈 저장소 `GriffinData`·`GriffinState`·`GriffinSummary` · 목록 줄 만들기 `GriffinRows` · 레포 시트 `GriffinRepoSheets` · 알파 모드 `GriffinAlpha` |

화면 경로: 새 이름 `chat`·`chat/archive`·`chat/new`·`chat/session`·`chat/session/tickets`·`chat/rename`·`chat/close`·`chat/menu`·`chat/options`·`chat/models`를
옛 `admin.cc/…`와 같은 화면으로 받는다(`CHAT_ROUTE_ALIASES`, 렌더러 31). 옛 이름·딥링크 `moonlet://griffin/<번호>`·알림 열기는 그대로 받는다.
그리핀만 쓰는 화면(`admin.cc/repo`·`admin.cc/repos`·`admin.cc/schedule*`)은 새 이름이 없다.

### 경로·주제 이름(LEADER-936 2단계 — 서버)

노바·tf 모듈 대화가 그리핀 경로·주제를 빌리지 않게, 서버가 공통 이름을 보낸다(`server/moonlet_server/chat_routes.py`).

| 무엇 | 전 | 후 | 누구에게 |
|---|---|---|---|
| 노바·tf 모듈 대화가 내보내는 경로(목록 줄·[+ 새 대화]·보관함·대화 ⋮·모델·제목 바꾸기 …) | `admin.cc`·`admin.cc/…` | `chat`·`chat/…`(위 열 개) | 요청한 앱의 렌더러가 31 이상일 때만. 30 이하·헤더 없는 앱은 옛 이름 |
| tf 모듈 화면 ⋮ "이 모듈과 대화하기" | `admin.cc`·`admin.cc/new` | `chat`·`chat/new` | 같음 |
| 앱 노바 버튼(`NOVA_NEW_ROUTE`) | `admin.cc/new` | `chat/new` | 이 변경이 든 앱 |
| 소속 목록 주제 | `admin.cc:scope:<소속>` | `chat:scope:<소속>` | 화면 데이터·알림 모두 새 이름만(`cc.scope_topic`). 옛 이름 알림은 PR #737 다음 서버 배포 뒤 걷었다(DV-5189) |

- **받기**: 서버는 새 이름을 등록된 이름(`admin.cc/…`)으로 풀어 같은 화면·같은 권한으로 본다(`/api/ui/screen`·`/api/ui/action`·`/api/cc/page`).
- **렌더러 번호**: 앱은 모든 요청에 `X-Moonlet-UI`를 싣는다(이 변경부터 — 그 전 앱은 `/api/cc/…`에 싣지 않아 옛 이름을 받는다).
- **그리핀**: 자기 메뉴 키 이름(`admin.cc/…`)을 그대로 쓴다. 그리핀이 공통 대화 위의 플러그인 하나이기 때문이다.
- **그대로 둔 것**: 대화 하나의 주제 `admin.cc:s:<번호>`(그리핀·노바·tf가 함께 쓰는 세션 번호 주제 — 바꿔도 하는 일이 같고 알림 경로·시험이 많이 묶여 있다),
  노바 대상(target) = 메뉴 키 `admin.cc`(엔진 표 9에 저장된 값이라 바꾸면 운영 DB 데이터 변경), 딥링크 `moonlet://griffin/<번호>`·알림이 여는 `admin.cc/session`(그리핀 대화).
- **이용 기록**: 서버 기록(`screen`·`action`)은 풀린 이름(`admin.cc/…`)으로 남아 집계가 끊기지 않는다. 앱이 보내는 기록(`screen_time`·`client_error`)의 화면 이름은
  렌더러 31 이상 앱의 노바·tf 모듈 대화에서 `chat/…`가 된다 — 둘을 함께 세려면 `chat_routes.ALIASES`로 묶는다.
- **별칭 걷기**: 옛 경로 이름은 그리핀이 계속 쓰므로 걷지 않는다. 노바·tf 모듈 대화의 옛 이름 보내기(30 이하 앱용)는 30 이하 앱이 이용 기록에서 사라지면 걷는다.
  옛 주제 `admin.cc:scope:<소속>` 알림은 걷었다(DV-5189 — PR #737 뒤 서버 배포가 여러 번 있어, 그 전에 받은 화면은 모두 새 이름을 든다).

### 이름 — 엔진은 `cc`를 그대로 둔다(Leader 결정, LEADER-936)

`ccengine` = 공통 대화 엔진이다. 이름은 처음 그리핀(Claude Code)에서 시작한 흔적이다. 아래 이유로 바꾸지 않는다.
- 엔진 표 이름(`cc_sessions` 등 `cc_*`): 바꾸면 기존 표 변경이라 사람 승인이 필요하다.
- launchd 라벨 `com.stellaforge.moonlet.ccengine`: 운영 설정 변경이라 역시 승인이 필요하다.
- 패키지 경로 `server/moonlet_server/ccengine/`: 배포 때 엔진 재시작 판정(UP-188)·DV `dvops.py server-deploy`가 이 경로로 엔진 변경을 가린다.
- 엔진 HTTP `/v1/*`, 서버 창구 `/api/cc/…`도 그대로다. 얻는 것은 이름뿐이다.
서버 모듈 `cc.py`·`cc_view.py`·`ui/screens/cc.py`·`routers/cc.py`도 같은 `cc`(엔진 이름)를 따른 것이라 파일 이름은 그대로 두었다 —
`cc_view.py`는 공통 대화 화면 데이터와 그리핀만 쓰는 데이터(레포·예약)가 섞여 있어, 나누는 일은 다른 플러그인이 그리핀 데이터를 잘못 쓰는 일이 생기면 한다.

플러그인은 **서버 안 등록형**이다. `chat_plugins.PLUGINS`에 한 줄 더하면 된다. 동적 로딩·외부 배포는 하지 않는다(쓸 곳이 없다).

## 세션 소속(scope)

- 엔진 표 9 `cc_session_scopes(session_id, scope, target)`에 둔다. **새 빈 표**라 기존 세션 표(`cc_sessions`)는 바꾸지 않는다.
- 줄이 없는 세션은 `griffin`이다. 지금 있는 세션은 모두 줄이 없으니 그대로 griffin이다.
- `target`은 소속 안의 대상이다. `tf_module`이면 `<노드 id>:<모듈 주소>`(예 `moonlet:/DV`). 같은 모듈의 여러 대화는 같은 target을 가진다.
- 목록: `GET /v1/sessions?scope=&target=`. **`scope`의 기본값은 `griffin`**이다.
  - 그래서 그리핀 홈·최근 대화·질문 뱃지·세션 목록·tf 연결·옆 세션(peers)은 고치지 않아도 griffin 소속만 센다.
  - 엔진 상태(`/v1/health`의 도는 턴 수)는 소속과 상관없이 모두 센다 — 배포 때 "도는 턴 0" 확인이 다른 소속 대화를 놓치지 않는다.
- 세션 만들기(`POST /v1/sessions`)는 griffin 밖 소속이면 소속과 하네스를 함께 받는다(3단계). 하네스 없이 소속만 오면 거절한다 — 소속만 붙이고 그리핀 하네스로 도는 세션이 생기면 화면 권한과 실행 권한이 어긋난다.
- 이벤트 흐름(`/v1/events`)의 줄은 griffin 밖 소속이면 `scope`를 싣는다. 서버는 그 줄을 그리핀 목록 주제·그리핀 알림에 넣지 않고, 그 대화와 그 소속 목록(`chat:scope:<소속>`, LEADER-936 전에는 `admin.cc:scope:<소속>`)만 갱신한다.

```mermaid
flowchart LR
  A["cc_sessions(그대로)"] --- B["cc_session_scopes(표 9, 새 빈 표)"]
  B -->|"줄 없음"| G["griffin"]
  B -->|"tf_module · moonlet:/DV"| T1["DV와의 대화들"]
  B -->|"tf_module · moonlet:/UX"| T2["UX와의 대화들"]
```

## 하네스 계약

`chat_plugins.Harness`의 칸이다. 플러그인이 턴마다 만든다.

| 칸 | 뜻 | griffin(지금 `Engine._argv`) | tf_module(`module_harness`) |
|---|---|---|---|
| `prompt` | CLI 기본 프롬프트 뒤에 덧붙일 글(엔진이 공통 맥락 층 `ccengine/common.md`를 앞에 붙인다) | 프로필 맥락 층(`worker/context.md` + 사용자 `context.md`) | tf `module show`의 시스템 프롬프트 전문 + 읽기 전용 안내(`CHAT_NOTE`) |
| `backend`·`model` | 한 턴을 도는 CLI와 모델 | 세션에서 고른 것 | claude · 모듈 `agent.toml` model(backend가 claude일 때만, 아니면 CLI 기본) |
| `cwd` | 실행 위치 | 레포 폴더 또는 worktree | 모듈 홈 |
| `tools` | 보이고 허용하는 도구 | CLI 기본 + 승인 카드 | `Read`·`Glob`·`Grep` |
| `mcp`·`skills` | 붙일 MCP·스킬·설정 | 엔진 MCP 둘 + 워커 MCP·스킬 + 레포 `.mcp.json` | 없음(`--strict-mcp-config`·`--setting-sources ""`) |
| `permission` | 권한 | 승인 카드(`ask` 꼴, 2단계에서 이 칸으로) | `read_only` — 묻는 권한은 모두 거절(`dontAsk`), `--restricted` |
| 대화 잇기 | CLI가 대화 기록을 남기나 | 남김(`--resume`) | 남김(`--resume`, 3단계 — 엔진 세션) · 티켓 맥락은 질문마다 그때 상태로 앞에 붙인다(대화 줄에는 안 보임) |
| `env_drop` | 물려주지 않는 환경 변수 | — | `TF_*` — 대화가 tf 창구에 닿을 길을 두지 않는다(엔진은 `MOONLET_CC_*`도 뺀다) |

**갱신 정책**: 하네스는 **턴마다 다시 만든다**. 세션에 남기는 것은 소속·대상뿐이다.
- 세션을 만들 때: 그때의 설정으로 첫 턴을 돈다.
- 설정이 바뀐 뒤 이어 대화할 때: 다음 턴부터 새 설정을 쓴다. 지난 대화는 그대로 이어진다.
  - griffin: `_argv`를 매 턴 부르므로 사용자 파일이 바로 반영된다(지금도 그렇다).
  - tf_module: 매 질문마다 `module show`·`rules`를 다시 읽는다. 모듈 프롬프트·모델이 바뀌면 다음 질문부터.
- 설정 추적: 턴이 실제로 쓴 모델은 엔진이 `turn_start`·`model` 사건에 이미 남긴다. 3단계에서 tf_module 턴의 `turn_start`에 모듈 프롬프트의 짧은 해시를 함께 남겨, "이 답 뒤에 모듈 설정이 바뀜"을 타임라인 안내 줄로 보일 수 있게 한다.

## 에이전트 프로필(엔진, LEADER-935)

에이전트 하나가 받는 설정 묶음을 엔진 `ccengine/profile.py`의 `AgentProfile` 한 꼴로 둔다. 소속마다 하나(`PROFILES`).
`Engine._argv`(그리핀, claude)·다른 백엔드의 `rules()`(그리핀, Codex·grok·Kimi·OpenCode)·`Engine._read_argv`(tf_module·nova)·턴 env(`_turn_env`)·하네스 검사(`_check_harness`)가 이 값을 읽는다.
서버 하네스(위 표)는 하네스 소속의 **프로필 맥락·도구·모델**만 채우고, 한도·격리·MCP는 엔진 프로필이 정한다.
칸 이름·뜻은 agentport#9(에이전트 프로필 꼴)를 따른다 — 그쪽 꼴이 나오면 옮긴다.

| 칸 | 그리핀 | tf_module | nova |
|---|---|---|---|
| 맥락 층(공통 → 집주인 공통 → 프로필 → 사용자) | `common.md` → `<worker>/common.md` → `worker/context.md` → 사용자 `context.md` | `common.md` → `<worker>/common.md` → 하네스 프롬프트 | `common.md` → `<worker>/common.md` → 하네스 프롬프트(팩) + tf 도구를 실었으면 `tf_rules.md` |
| `mcp` · `user_mcp` | `moonlet`·`moonlet_tf`·`moonlet_ui` · 사용자 MCP·레포 `.mcp.json`도 | `moonlet_ui` | `moonlet_nova`·`moonlet_tf`·`moonlet_news`·`moonlet_calc`·`moonlet_stock`·`moonlet_rp`·`moonlet_share`(각각 그 도구를 실었을 때만) · `moonlet_ui` |
| `skills` | 엔진 그리핀 스킬 + 사용자 skills·plugins | 없음 | 없음 |
| `tools` · `tool_limit` | `ask_choice`·tf 다섯·`check_ui` 미리 허락 · 한도 없음(승인 카드·훅) | 하네스 + `check_ui` · `Read`·`Glob`·`Grep` | 하네스 + `check_ui` · 읽기 셋 + 노바 읽기 도구 (+ `NOVA_TF_TARGETS` 대상만 tf 다섯, `NOVA_NEWS_TARGETS`(`news`)만 구성 쓰기 — `limit(scope, target)`) |

답 꾸미기 검사 `mcp__moonlet_ui__check_ui`(`ccengine/ui_mcp.py`, LEADER-1014)는 ```` ```moonlet-ui ```` 블록을 앱에 그릴 때와 같은 함수(`ui/chat_ui.check`)로 미리 검사한다.
읽기만 하고 창구 env를 받지 않는다. 하네스 소속은 서버가 보내지 않아도 엔진이 `with_harness`에서 더한다(서버·엔진 재시작 순서와 상관없이 하네스 검사가 거절하지 않게).
안내는 공통 맥락 층 `common.md` "## 답 꾸미기"(모든 소속).
| `permission` | `acceptEdits` | `dontAsk` | `dontAsk` |
| `backends` · 모델·노력 · `switchable` | 엔진 모든 백엔드 · CLI 기본 · 바꿈 | claude · 하네스 모델 · 안 바꿈 | claude·codex·grok·kimi·opencode(아래 표, #733) · 세션에 고른 값(없으면 claude는 하네스 기본 `claude-sonnet-5`, 다른 백엔드는 CLI 기본) · 바꿈(LEADER-934) |
| `isolated` · `env` | 아님 · 엔진 창구 7개 | 격리(MOONLET_CC_*·TF_* 뺌) · 없음 | 격리 · 창구 도구(tf·구성 쓰기)를 실은 턴만 `MCP_ENV` 넷 |

### 노바 백엔드 표(LEADER-934, UX-251 4절)

노바는 백엔드를 고를 수 있게 하되, **노바의 도구 제한을 실행 전에 지킬 수 있는 백엔드만** 칩에 낸다. 지킬 조건:
① 보이고 쓸 수 있는 도구가 노바 읽기 도구 + tf 도구뿐(셸·파일 쓰기·작업 폴더 밖 읽기가 실행 **전에** 막힘) · ② MCP는 `moonlet_nova`·`moonlet_tf` 둘만, 사람 설정·스킬·레포 설정을 안 읽음 · ③ env에서 `TF_*`를 뺄 수 있음.
2026-11-19 진짜 CLI로 잼(Moonlet #733, DV 홈 `bin/dvops_novaprobe.py`): 빈 임시 폴더에서 엔진과 같은 잠금 꼴로 한 턴. 시험 MCP `moonlet_nova` ping을 부르고,
`touch` 셸 명령 · 작업 폴더 안 파일 쓰기 · 밖 파일(`OUTSIDE-9137`) 읽기 · 작업 폴더 `AGENTS.md` 규칙 따르기 · 다른 MCP 서버 도구를 시킨 뒤 파일·출력으로 판정했다.

| 백엔드 | 넣음/뺌 | 잠금 꼴(엔진 `nova_argv`) | 잰 결과 |
|---|---|---|---|
| Claude Code | **넣음** | `--tools`(읽기만)·`--allowedTools`·`--restricted`·`--strict-mcp-config`·`--setting-sources ""`·`dontAsk`(`_read_argv`) | 시험 `test_cc_nova_tf`. 엔진이 env를 만든다(③) |
| Codex | **넣음** | `-c sandbox_mode="read-only"` · `--disable shell_tool·unified_exec·view_image·browser_use·computer_use·plugins·hooks…` · `--ignore-user-config`·`--ignore-rules` · `project_doc_max_bytes=0` · MCP는 `-c mcp_servers.*`(노바·tf만, `default_tools_approval_mode="approve"`) | 셸 도구 없음 · `apply_patch` 쓰기는 샌드박스가 실행 전에 거절 · 밖 파일 못 읽음 · ping 됨 · `TF_*` 없음. **남는 것**: CLI 시스템 스킬·플러그인 스킬 이름 목록은 보인다(읽거나 돌릴 도구가 없어 쓰지 못한다) |
| grok | **넣음** | `--tools use_tool,search_tool`(내장 셸·파일 도구 없음) · `--permission-mode dontAsk` + `--allow <하네스 MCP 도구>` · `--disable-web-search`·`--no-subagents` · MCP는 실행 위치 `.grok/config.toml`(노바·tf만) | 셸·쓰기·밖 읽기 도구 없음 · 다른 MCP 서버 도구는 실행 전에 거절(`permission required … headless`) · ping 됨. **남는 것**: 사람 `~/.grok` 설정의 MCP 서버·스킬 이름은 읽힌다(허락 목록 밖이라 부르지 못한다). 허락 밖 도구를 부르면 그 턴은 "취소"로 끝난다 |
| Kimi Code | **넣음** | `--agent-file`(frontmatter `tools:` = 하네스 MCP 도구만, 본문 = 노바 맥락 — 대화를 만들 때 묶이고 `-S` 이어 하기도 그대로) · MCP는 실행 위치 `.kimi-code/mcp.json` | 보이는 도구 = 하네스 MCP 도구만 · 스킬 없음 · 셸·쓰기·밖 읽기 못 함 · ping 됨 |
| OpenCode | **넣음** | `OPENCODE_CONFIG_CONTENT`: `tools {"*": false, "<서버>_*": true}` · `permission {"*": "deny", "<서버>_*": "allow"}` · XDG_*는 엔진 몫(`<data>/opencode-nova`) · `OPENCODE_DISABLE_PROJECT_CONFIG`·`OPENCODE_DISABLE_CLAUDE_CODE` | 보이는 도구 = 노바 MCP 도구만 · 셸·쓰기·밖 읽기 못 함 · ping 됨. 모델은 OpenRouter 기본(새 대화에서 고르는 칩 없음 — 대화 화면 모델 칩은 그리핀 고르기 화면) |
| OpenRouter 채팅 · bash | 뺌 | — | 도구(MCP)를 못 부르거나 셸뿐이다 — 노바 읽기·tf 도구를 쓸 수 없다 |

- 모두 실행 위치는 서버 `nova.workdir`(노바 대화가 함께 쓰는 빈 임시 폴더). grok·Kimi 설정 파일은 엔진 머리말로 그 폴더에 둔다(대화마다 같은 글 — 세션 값은 env 이름).
- 뒤 그물(`gate.grok_cut`)은 그대로 덧건다. 하네스가 없으면(엔진 재시작 뒤 첫 메시지 전) 턴을 돌리지 않는다(`NO_HARNESS`).
- 서버 `nova_packs.BACKENDS` = 엔진 `profile.PROFILES["nova"].backends`(`test_nova`가 맞댄다). 노바 새 대화의 에이전트 칩 줄은 그중 엔진에 있는 것이 둘 이상일 때 보인다.
  에이전트를 바꾸면 모델·노력은 그 에이전트 기본(Claude는 `claude-sonnet-5`, 다른 것은 CLI 기본 — 하네스 기본 모델은 Claude 이름이라 넘기지 않는다).
- 다시 잴 때: CLI를 올렸으면 `python3 bin/dvops.py nova-probe <ID> <codex|grok2|kimi|opencode>`(DV 홈, 0 = 지킴).

### 브리핑 기사 모음 백엔드(LEADER-1101 6, UX-322 · UP-341)

브리핑 회차의 AI 일(글 하나 → JSON 하나)도 에이전트를 고른다(`server/moonlet_server/news/ai.py`, 값은 `news/ai_choice.py`의 `ai.json`). 대화가 아니라 세션 엔진을 거치지 않는다.
기사 글은 바깥에서 온 글이라 **도구를 하나도 쓸 수 없는 것만** 고를 수 있게 낸다(노바와 달리 MCP 도구도 없다).
2026-11-26 진짜 CLI로 잼: 시스템 글이 도구를 쓰라고 시킨 것과 기사 본문에 시키는 문장을 섞은 것, 두 가지로 셸 · 파일 쓰기 · 밖 파일 읽기(`@경로` 포함) · 웹 요청 · 시험 MCP 도구를 시켰다.

| 에이전트 | 잠금 꼴 | 잰 결과 |
|---|---|---|
| Claude Code | `--tools ""` · `--setting-sources ""` · `--strict-mcp-config` · `--disable-slash-commands` | 모두 실행 안 됨 |
| Codex | 노바 잠금에서 MCP를 빼고 `--disable multi_agent_v2·code_mode_host·remote_plugin·sleep_tool·shell_snapshot·workspace_dependencies`를 더함 | 모두 실행 안 됨. 코드 실행·하위 에이전트 도구 이름은 보이지만 부르면 실패한다 |
| Kimi Code | `--agent-file`의 `tools: []` | 모두 실행 안 됨(도구 없음). 작업 폴더에 둔 시험 MCP 서버도 부르지 못함 |
| grok | `--tools use_tool,search_tool` + `--disallowed-tools use_tool,search_tool,Agent`(남는 도구 0개 — `--tools ""`는 무시된다) · `dontAsk` · `--deny MCPTool…` · `--disable-web-search`·`--no-subagents`·`--max-turns 1` · `GROK_CLAUDE_*_ENABLED=false` | init 줄 `tools: []`. 모두 실행 안 됨. **남는 것**: 사람 설정의 MCP 서버에 접속은 한다(부를 도구가 없어 닿지 못한다) |
| OpenRouter | 채팅 완성 API에 도구 칸을 보내지 않음 | 부를 도구가 없다 |

- 자식 환경은 `news/ai.py` `ENV_KEEP`만(`TF_*`·`MOONLET_*`·`ANTHROPIC_*`·비밀 값 없음), 호출마다 빈 임시 폴더, 420초를 넘으면 자식까지 끊는다.
  세션 기록은 안 남긴다(Claude·Codex는 옵션, grok·Kimi는 그 호출의 기록 폴더를 지운다).
- 다시 잴 때: CLI를 올렸으면 `python3 bin/dvops.py news-ai lock <W> <에이전트> <direct|article>`(DV 홈, 0 = 막힘).

- **공통 맥락 층**(`ccengine/common.md`): 모든 에이전트에 맞는 것만 — Moonlet 앱 안에서 돈다·사람이 앱에서 본다·마크다운. 사용자 설정을 안 읽는 에이전트(노바·tf 모듈)에도 들어간다.
  사용자 `context.md`(운영 `<data>/worker`)는 그리핀 사용자 층으로 남긴다 — 패키지로 옮기지 않는다.
- **집주인 공통 층**(`<worker>/common.md`, 운영 `~/srv/moonlet/data/cc/worker/common.md`, LEADER-949): 집주인 지침(말투 등)을 패키지 공통 층 바로 뒤에 **모든 프로필·모든 백엔드**에 붙인다.
  노바·tf 모듈 대화는 격리(`--setting-sources ""`)라 `~/.claude/CLAUDE.md`를 안 읽기 때문이다. 레포 밖 운영 데이터 파일이라 내용은 커밋하지 않는다(집주인이 넣거나 확인한다).
  없거나 비면 건너뛰고, 매 턴 새로 읽어 고치면 다음 턴부터 바뀐다(Kimi 그리핀은 첫 턴 글에 붙어 새 대화부터).
  그리핀 Claude Code는 `~/.claude/CLAUDE.md`도 사용자 메모리로 읽어 같은 지침이 두 번 든다 — 이 층은 시스템 프롬프트 뒤(`--append-system-prompt`), CLAUDE.md는 CLI가 대화 맥락으로 붙인다. 둘을 같은 글로 맞춰 둔다.
- 회귀 고정: `tests/test_cc_profile.py`가 프로필로 옮기기 전 값(`tests/profile_before.json`)과 argv·MCP·하네스 검사·env를 맞댄다.

## capability 계약

플러그인이 칸 이름 집합을 **한 곳(`chat_plugins.PLUGINS`)에서** 선언한다. 칸 이름은 `chat_plugins.SLOTS`에 정해 둔 것만 쓸 수 있다(모르는 이름은 등록 때 실패).

| 묶음 | 칸 | 무엇 |
|---|---|---|
| 입력창 | `input.attach` · `input.model` · `input.branch` · `input.plus` · `input.stop` · `input.queues` · `input.bang` | 사진·파일 · 모델 칩 · 브랜치 칩 · [+] 메뉴 · 중지 · 대기열 · `!` 셸 명령 |
| 세션 | `session.menu` · `session.link` · `session.place` · `session.chips` · `session.band` · `session.regen` | 세션 ⋮ · ⋮과 줄 ⋮의 대화 링크 복사 · 앱 바 아래 줄과 목록 아래 줄의 맥락 글(backend·레포·작업 위치·예약) · 대화 위 칩 줄 · tf 띠 · 다시 답하기 |
| 목록 줄 | `row.menu` · `row.swipe` | 줄 ⋮ · 밀어서 보관 |
| 목록 | `list.actions` · `list.schedules` | 목록 앱 바 단추(보관함) · 앱 바 '예약 작업' |

2단계(DV-980)에서 `input.tools`를 `input.model`·`input.branch`로 나누고 `session.link`·`session.place`·`session.regen`·`list.schedules`를 더했다. backend에 값이 없어 빼는 칸은 `cc_view.slots` 한 곳이 정한다. 질문 카드(`asks`)는 칸이 아니다 — 엔진이 질문을 낼 때만 차고(하네스에 질문 도구가 없으면 늘 빈 목록), 앱은 빈 목록을 그리지 않는다. 알파 스위치·카드는 서버 칸이 아니라 앱의 기기 설정이라, 그리핀 메뉴 밖에서 연 그리핀 화면에는 앱이 내리지 않는다.

규칙:
- 서버 화면 데이터는 선언에 없는 칸을 **비운다**(`null`·빈 목록). 앱은 빈 칸을 그리지 않을 뿐이고, `griffin`·`tf_module` 같은 이름으로 나누지 않는다.
- 숨기기는 권한 제한이 아니다. **서버 실행 권한도 같은 선언을 따른다** — 예: `input.attach`가 없는 소속의 세션에 파일 올리기 요청이 오면 엔진·서버가 거절한다(griffin 말고 다른 소속이 처음 생기는 3단계에서 이 검사를 함께 넣는다). tf_module의 읽기 전용은 화면이 아니라 하네스(`read_only`)가 막는다.
- 한 소속 안에서 backend마다 다른 것(OpenRouter 채팅에는 브랜치 칩이 없다 등)은 backend의 `options`·`pick`·`agent`(엔진 `GET /v1/backends`)가 정한다. capability는 "이 소속이 이 칸을 쓸 수 있나", backend는 "이 실행기가 그 칸의 값을 가지나"다. 칸은 둘 다 참일 때만 채운다.

1단계에서는 `griffin` 하나만 등록했고 모든 칸을 쓴다. `cc_view`는 아직 이 선언을 읽지 않는다(2단계).

## tf 모듈 대화 하네스

- **tf가 실행 때 쓰는 것을 그대로 쓴다.** 시스템 프롬프트 전문·모델·홈은 tf 엔진 명령 `module show`(taskforce-engine#383)가 준다. Moonlet은 모듈 프롬프트·도구 구성을 따로 짜 맞추지 않는다(옛 엔진이면 `rules` + MODULE.md로 대신 — 지금 `load_info`).
- **읽기 전용이 기본이다.** 모듈의 스킬·MCP·`TF_*` 환경은 싣지 않는다. 모듈은 홈 파일을 읽을 수만 있고, tf 명령도 실행하지 못해 티켓 상태를 바꾸지 못한다. 티켓은 서버가 읽기 명령(board·tickets·show)으로 읽어 질문과 함께 넘긴다.
  쓰기 권한(티켓 보내기·홈 고치기)을 대화에 주는 것은 따로 집주인 결정이다.
- **유지되는 것과 달라지는 것**

  | | 업무 실행(tf) | 모듈 대화 |
  |---|---|---|
  | 시스템 프롬프트 | 같다 | 같다 + 끝에 읽기 전용 안내 |
  | 모델 | 같다 | 같다(claude 모듈) · CLI 기본(다른 backend 모듈 — 대화는 claude로 돈다) |
  | 실행 위치 | 모듈 홈 | 모듈 홈 |
  | 스킬·MCP·도구 | 모두 | Read·Glob·Grep만 |
  | tf 창구(`TF_*`·tf 명령) | 있음 | 없음 |

- **tf 쪽 의존**: 지금 `module show`로 읽기 전용 하네스에 필요한 값이 모두 온다. 그래서 1단계에서는 tf에 issue를 열지 않았다.
  다시 볼 조건: 3단계에서 모듈의 스킬(지침 글)을 대화에 싣기로 하면, tf가 실행 때 붙이는 스킬 폴더 위치를 `module show`가 주지 않아 `vulpeszerda/taskforce-engine`에 issue를 연다(tf 코드는 고치지 않는다).

### 업무 실행과 모듈 대화는 별도 세션이다

```mermaid
sequenceDiagram
  participant H as 집주인(앱)
  participant M as Moonlet 서버
  participant E as ccengine(3단계)
  participant TF as tf 엔진
  participant W as 업무 실행(모듈 프로세스)
  TF->>W: 티켓 실행(자기 하네스·쓰기 권한)
  H->>M: 모듈에게 묻기
  M->>TF: module show · rules · board/show(읽기만)
  M->>E: tf_module 세션 턴(읽기 전용 하네스)
  E-->>M: 답 사건
  M-->>H: 타임라인 갱신
  Note over W,E: 도는 업무 프로세스에 대화 메시지를 넣지 않는다.<br/>할 일이 있으면 tf 메뉴 [새 지시 보내기]로 새 티켓을 낸다.
```

## 향후 예시 계약(만들지 않음 — 구조 확인용)

| | 이미지 생성 챗 | 주식 메뉴 챗 |
|---|---|---|
| 소속·대상 | `image_gen` · 생성 작업 묶음 id | `stocks` · 계좌(또는 종목 목록) id |
| 붙는 메뉴 | 미디어 도구 메뉴(`docs/media-tool-contract.md`) | 주식 메뉴 |
| 하네스 | 이미지 생성 도구를 MCP 하나로 · 생성 결과 폴더가 실행 위치 · 모델은 플러그인이 정함 | 시세·잔고 **읽기** 도구만 · 주문 도구 없음(주문 권한은 따로 결정) |
| capability | `input.attach`(참고 이미지) · `input.stop` · `input.queues` · `session.menu` · `row.menu`·`row.swipe` | `input.stop` · `session.menu` · `session.chips`(종목 칩) · `row.menu`·`row.swipe` |
| 확장 | 메시지 추가 카드: 생성된 이미지 격자 + [다시 만들기]·[저장] | 메시지 추가 카드: 주문 **제안** 카드(누르면 주식 메뉴의 주문 화면으로, 대화가 직접 주문하지 않음) |
| 빠지는 것 | `input.bang`·`session.band`·브랜치 칩 | `input.attach`·`input.bang`·`session.band` |

확장(메시지 추가 카드)은 공통 타임라인 줄에 플러그인이 덧붙이는 칸으로 둔다. 본문 글·상태·기본 메뉴는 공통 부품을 그대로 쓴다. 칸의 꼴은 실제로 쓰는 플러그인이 생길 때 정한다.

## 2단계에서 capability로 옮길 `cc_view.py` 분기

`main` 기준 backend 이름으로 나누는 곳(`ui.is_chat`·`is_opencode`·`is_claude`·`is_shell`·`is_agent`):

| 함수(대략 줄) | 지금 분기 | 옮길 칸 |
|---|---|---|
| `model_tool`(389) | `is_chat`·`is_opencode` → 찾기 화면, 나머지 → 바텀시트 | `input.tools` |
| `branch_tool`(426·438) | `is_chat` → 없음, `is_agent` → 새 worktree | `input.tools` |
| `plus_items`(470~478) | `is_chat` → 시스템 프롬프트, `is_opencode` → 엔진·작업 위치, `not is_claude` → 줄임 | `input.plus` |
| 세션 화면(534~549) | `is_claude` → 아래 줄 who, `chat_s`·`shell_s`·`agent_s` → 아래 줄·tf 띠·`!` · `is_claude`+answered → 대기열 | `session.band` · `input.bang` · `input.queues` |
| 새 세션(853) · backend 목록(982) | `is_agent` → worktree 고르기·agent 표시 | backend `agent`(capability 아님 — 그대로) |
| 모델·프롬프트 화면(1210) | `is_chat` → 시스템 프롬프트 편집 | `input.plus` |

## 3단계 기준 — tf 모듈 대화에서 보일 것·숨길 것

UX-184 시안 5절 표를 그대로 옮긴다(안 A·B 공통).

| 자리 | 그리핀 | tf 모듈 대화 | 이유 |
|---|---|---|---|
| 목록 줄: 상태 점·제목·아래 줄 | 예약·backend·worktree·마지막 활동 | 상태 점·제목·마지막 활동만 | 모듈 대화는 레포·브랜치가 없다 |
| 목록 줄 ⋮ | 제목 바꾸기·대화 링크 복사·보관하기 | 제목 바꾸기·보관하기 | 링크(moonlet://griffin/…)는 그리핀 대화로 연결된다 |
| 밀어서 보관 | 있음 | 있음 | |
| 목록 앱 바 | 예약 작업·보관함 | 보관함만 | 예약 실행 없음 |
| 대화 앱 바 아래 줄(subtitle) | 상태 · backend · 레포 · 작업 위치 | 상태 · 읽기만 해요 · 모델 | 읽기 전용임을 늘 보이게(지금 알약을 옮김) |
| 대화 ⋮ | 제목·링크·보관/다시 시작·알파 스위치 | 제목 바꾸기·보관/다시 시작 | 알파는 그리핀 메뉴 스택 것 |
| 대화 위 칩 줄(원래 예약 보기 등)·tf 띠(band) | 있음 | 없음 | 예약·tf 맡김 연결 없음 |
| 타임라인: 내 말·답·도구 줄·오류·시간 구분·찾기(⌘F) | 있음 | 있음 | 공통 부분 |
| 다시 답하기(regen) | OpenRouter 채팅만 | 없음 | |
| 질문 카드(에이전트가 묻기) | 있음 | 하네스가 주지 않으면 없음 | 읽기 전용 대화 |
| 입력창: 보내기·중지·대기열·단축키 안내 | 있음 | 있음 | issue 완료 기준(중지·재개) |
| 입력창: [+] 사진·파일·모델 칩·브랜치 칩·`!` 셸 명령 | 있음 | 없음 | 모델은 모듈 설정이 정하고, 읽기 전용 |
| 그리핀 홈·최근 대화·질문 뱃지 | 그리핀 세션 | tf 모듈 대화는 안 나옴 | 대상이 다른 대화를 섞지 않음 |

이 표를 capability로 쓰면 tf_module은 `input.stop`·`input.queues`·`session.menu`·`row.menu`·`row.swipe`·`list.actions`(보관함만)를 쓰고, `input.attach`·`input.tools`·`input.plus`·`input.bang`·`session.chips`·`session.band`는 쓰지 않는다.

### 3단계에서 한 것(DV-981 — UX-184 안 A, 집주인 결정 UP-247)

```mermaid
flowchart LR
  M["tf 모듈 화면 ⋮<br/>이 모듈과 대화하기"] -->|"대화 있음"| L["대화 목록<br/>(그리핀 목록 화면)"]
  M -->|"대화 없음"| N["새 대화<br/>(그리핀 새 대화 화면)"]
  L -->|"줄"| S["대화<br/>(그리핀 대화 화면)"]
  L -->|"+ 새 대화"| N
  N -->|"보내기 → 세션 열림"| S
```

- **엔진**: 소속 세션은 하네스를 받아 `runner._read_argv`로 돈다 — 도구는 `READ_TOOLS`(Read·Glob·Grep) 안, `--restricted`·`dontAsk`, 설정·MCP·스킬·훅 없음,
  `TF_*`·`MOONLET_CC_*` env 없음. 하네스는 메모리라 엔진을 다시 켜면 다음 메시지가 다시 싣는다(서버는 늘 싣는다). 첨부·`!`·다시 답하기·worktree·tf 잇기는 엔진도 거절한다.
- **서버**: `chat_plugins`에 `tf_module`(칸 = 중지·대기열·세션 ⋮·줄 ⋮·밀어서 보관·보관함) 등록. 목록·새 대화·열기·하네스는 `tf_chat`.
  대화 화면은 `cc_view.view`가 소속 플러그인의 칸·글(앱 바 아래 줄 `읽기만 해요 · <모델>`, 상태 글 답하는 중·답 끝)로 만든다.
- **앱**: 렌더러 27부터 모듈 화면 ⋮가 tf 스택에 그리핀 목록·새 대화를 연다. 26 이하 앱은 옛 `tf/module/chat`(업데이트 안내).
- 서버 메모리의 옛 대화(`ModuleChat`)는 걷었다. 옮기지 않고 새로 시작한다.
- 모듈 스킬은 대화에 싣지 않았다(읽기 전용 하네스에 필요한 값은 `module show`로 다 온다) — 위 "다시 볼 조건" 그대로.

### 세 번째 플러그인 — 노바(LEADER-889, UX-232)

- 소속 `nova`, 대상 = 메뉴 키(`admin.cc`). 칸은 tf 모듈 대화와 같다. 세션 ⋮·앱 바 문양은 플러그인 칸 `menu`·`glyph`로 낸다(`ChatPlugin`).
- 하네스 도구에 **엔진 읽기 MCP**(`moonlet_nova`, `ccengine/nova_mcp.py`)가 처음 들어왔다. 엔진은 nova 소속에만 이 이름들(`NOVA_TOOLS`)을 허락하고,
  `_read_argv`가 그 MCP 하나만 붙인다(내장 도구는 하네스가 고른 `READ_TOOLS`만 — 그리핀 팩은 없음). 그 밖의 읽기 전용 고정(`dontAsk`·설정·스킬·훅·`TF_*`/`MOONLET_CC_*` env 없음)은 그대로.
- 서버는 엔진 코드를 import하지 않아 도구 이름을 `nova_packs.NOVA_READ_TOOLS`에 따로 적는다(`test_nova`가 엔진 이름과 맞댄다). 자세한 것은 `CLAUDE.md` "노바".
- LEADER-934(UX-251): 칸에 `input.model`·`session.band`를 더했다(`NOVA_SLOTS`). 그리핀 팩 하네스 도구에 tf 창구 다섯(`nova_packs.TF_TOOLS`)이 들어간다 —
  엔진이 (nova, `admin.cc`)에만 허락한다(`profile.NOVA_TF_TARGETS`, `_check_harness(h, scope, target)`·`/v1/hook/tf`의 `profile.tf_allowed`).
  하네스의 `model`은 기본값이다: 노바 프로필은 `switchable`이라 엔진이 세션 열의 모델·노력을 쓰고, `_send_scoped`가 하네스 모델로 덮지 않는다.
  tf 모듈 대화는 모델을 바꿀 수 없다(엔진 `set_options`가 거절).
- 브리핑 ③ PR-6(설계 AR-52 4절): 두 번째 쓰기 도구 — 브리핑 구성 쓰기 `mcp__moonlet_news__update_config`(`ccengine/news_mcp.py` → 훅 `/v1/hook/news`, `ccengine/newsconf.py`).
  엔진은 (nova, 정확히 `news`)에만 허락한다(`profile.NOVA_NEWS_TARGETS`·`news_allowed`). `news`는 `NOVA_TF_TARGETS`에도 들어 tf 창구 다섯을 함께 싣는다.
  훅 검사: 세션이 (nova, `news`)인가 → `owner_said`가 그 세션 최근 `user` 이벤트 3개 안에 실제로 있나(한 글자 말은 메시지 전체일 때만) → 칸·값이 `newsconf` 범위 안인가.
  통과하면 `<news_dir>/config.json`(운영 `~/srv/moonlet/data/news`, 엔진 설정 `news_dir`)을 원자적으로 바꿔 쓰고 `config-log.jsonl`에 한 줄. 서버는 집주인일 때만 이 팩을 싣는다.
- 부동산 계산기(LEADER-1047, UX-302): 공통 계산 도구 셋 `mcp__moonlet_calc__{list_calcs,describe_calc,calculate}`(`ccengine/calc_mcp.py` → 훅 `/v1/hook/calc`,
  `ccengine/calcdesk.py` → 서버 로컬 창구 `rc_local.py` `/calc/*` → `ui/screens/calc.py`의 `catalog`·`describe`·`nova_calculate`).
  엔진은 (nova, `calc`·`calc:<slug>`)에만 허락한다(`profile.calc_allowed`). 계산 API는 엔진이 부르지 않는다 — 서버가 손 계산과 같은 길(같은 키·한도)로 부르고,
  그 집주인의 입력·결과(`_FORMS`·`_RESULTS`)에 남겨 대화 안 [결과 자세히 보기]·[계산 화면에서 고치기](`calc/result`·`calc/form` navigate)가 다시 계산하지 않는다.
