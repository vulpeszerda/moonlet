# Moonlet — 작업 가이드

집주인(teksu.lee@gmail.com)과 가족만 쓰는 개인 앱. Google 로그인 + 집주인 초대로만 들어오고, 역할(권한)에 따라 메뉴가 갈린다.
우주 테마: 집 = 행성, 가족 = 주위를 도는 작은 달(moonlet). 사용자 대상 문구는 한국어.

## 구조

```
server/                 Python 3.12 · FastAPI · SQLAlchemy 2 · SQLite (uv 관리)
client/                 Kotlin Multiplatform Gradle 루트
  shared/core/          모델 · Ktor API · 세션 · 실시간(웹소켓) · 메시지/중복제거 · 업데이트 상태  (UI 없음)
  shared/ui/            Compose Multiplatform 화면 · 테마 · MoonletApp(core) 진입 컴포저블
  apps/android|desktop|web   플랫폼 진입점(얇게). iOS는 apps/ios(XcodeGen project.yml, 프레임워크 MoonletKit)
scripts/release-android.sh   Android 릴리스 빌드·게시·알림
scripts/release-desktop.sh   데스크톱(Windows MSI·macOS DMG) 릴리스 빌드·게시·알림
.github/workflows/      windows-desktop.yml(Windows MSI 빌드)
ops/                    launchd plist 사본 · vpn-node/(해외 VPN 노드 설치 스크립트·에이전트·검증용 Dockerfile)
.secrets/               (git 제외) OAuth secret, FCM 서비스 계정 키, 릴리스 서명 키
dist/                   (git 제외) 수동 배포용 APK 사본
```

## 핵심 설계 (바꿀 때 지킬 것)

- **플랫폼 경계는 `PlatformServices` 하나** (`shared/core/.../MoonletCore.kt`). 각 앱은 API 주소, `GoogleSignInProvider`,
  `DedupStore`, `PushTokenSource`, `AppInstaller`, `SessionStore`만 채워 `MoonletCore`를 만들고 `MoonletApp(core)`를 띄운다.
  공통 코드에 플랫폼 분기(`if android`)를 넣지 말고 이 인터페이스로 주입한다.
- **`MoonletCore`는 프로세스당 하나**(Android는 `MoonletApplication`, iOS는 `sharedCore`). 생성 시 세션 복원을 스스로 시작하고,
  로그인 상태를 따라 기기 등록 · 웹소켓 상시 연결 · 받은편지함 · 업데이트 확인을 관리한다. UI는 상태만 관찰.
- **권한 = 메뉴**: 서버 `catalog.py`의 기능 키 하나가 메뉴 하나. 클라이언트는 `/api/me`의 메뉴만 그리고, 전용 화면이 없는
  키(홈 포함)는 **서버 정의 화면(SDUI)** `ServerScreen`으로 그린다(아래 절). 서버는 API마다 권한을 다시 검사한다.
  네이티브 전용 화면이 꼭 필요할 때만(VPN 터널처럼 플랫폼 기능) `Shell.kt`의 `Destination`에 키를 연결한다.
  메뉴마다 `icon`(아이콘 이름, 경로째 내려감)과 `pin`(폰 하단 막대 순서)이 있다. 폰 막대 = `pin` 순 메뉴(최대 4개) + 맨 끝 '전체'(`home`).
  막대 구성·새 메뉴는 서버 catalog만 고치면 된다.
- **역할**: `captain`(전체 권한, 수정 불가, 새 기능 키 자동 부여) · `crew` · `visitor` + 앱에서 만든 사용자 역할.
  집주인(`MOONLET_OWNER_EMAIL`)은 항상 captain이고 강등·비활성화·삭제 불가. captain 부여는 captain만.
- **초대**: 이메일 허용 목록. 목록에 없는 Google 계정은 로그인 거부. OAuth 동의 화면은 "운영" 게시 상태라 누구나
  동의 화면까지는 오지만 서버가 막는다.

## 서버 정의 화면 (SDUI) — 앱 배포 없이 UI 바꾸기

- 목표: 화면 구성·동작을 서버 코드로 정해 **서버만 재시작하면** 모든 플랫폼(Android·iOS·데스크톱·웹) 화면이 바뀐다.
  서버가 JSON 노드 트리를 주고 앱(`shared/ui/.../sdui/`)이 Compose로 그린다. Redwood/Treehouse(코드 내려받기)는 Cash App이
  개발을 멈췄고 Wasm 웹·빌드 복잡도 문제가 있어 쓰지 않는다.
- 서버: `ui/nodes.py`(노드·명령 빌더, 형식 설명) · `ui/registry.py`(`@ui_screen(route)`, `@ui_action(route, name)`, `UiContext`,
  `UiError`) · `ui/screens/*.py`(화면 모듈, `screens/__init__.py`에 등록) · `ui/icons.py`(아이콘 SVG 경로, 앱 배포 없이 추가) ·
  `ui/store.py`(범용 `Record` 테이블: collection + JSON — 기능마다 테이블·마이그레이션 없이 저장) · `routers/ui.py`.
- API: `POST /api/ui/screen {route, params}` → 화면 `{route, params, title, body:[노드], actions:[노드], topics}`,
  `POST /api/ui/action {route, params, action, args, form}` → `{effects:[명령]}`. route = `<메뉴 키>[/하위]`, 권한은 메뉴 키로 검사.
  화면을 안 만든 메뉴는 자리표시 화면. 앱은 렌더러 버전을 `X-Moonlet-UI` 헤더로 보낸다(`ctx.client_version`).
- 노드: column·row(wrap)·box·card·text·icon·image·button·icon_button·text_field·switch·checkbox·chips·list_item·divider·spacer·
  progress·badge·image_picker(렌더러 2)·status·count·avatar·section·empty_state(렌더러 3). 공통 속성 padding/width/height/weight/aspect/bg/radius/border/click.
  색·간격·모서리·아이콘 크기는 토큰 이름(`docs/design-system.md`)으로 쓴다. 렌더러는 숫자·#hex도 읽지만 Moonlet 화면은 쓰지 않는다.
  렌더러 3을 모르는 앱에는 `ui/compat.py`가 응답 직전에 새 노드·이름을 옛 노드·값으로 낮춘다(화면마다 버전 분기를 두지 않는다).
  화면 칸 `composer`(맨 아래 고정 입력창)·`stick_bottom`(렌더러 8)도 7 이하 앱에는 compat이 본문 맨 위 카드로 낮춘다.
  `start_top`(stick_bottom 화면을 맨 위부터 열고, 글을 보내거나 맨 아래까지 내리면 따라가기 시작 — tf 티켓 상세, LEADER-596)은 모르는 앱이 무시한다.
  `composer.attach`·`image_picker accept="any"`(렌더러 9, 일반 파일)는 8 이하 앱에 compat이 첨부 칸을 뺀다.
  명령: call(서버 액션, confirm 가능)·navigate·back·reload·toast·open_url·open_menu·copy(렌더러 5, 글을 클립보드에)·render(액션 결과 전용)·
  stock_key(렌더러 38, AR-57 — Android가 지문 뒤의 Keystore 열쇠로 주식 주문 하나에 서명. `stock…` 화면의 액션 결과로 왔을 때만 실행,
  `core/approval/Approvals.kt`. 서명할 글의 고정 예시 `client/shared/core/src/jvmTest/resources/stock-approval-v1.json`을 앱·서버 시험이 함께 쓴다.
  서버는 `ui/screens/stock.py`가 명령을 만들고 `stock/approvers.py`(등록·서명 검사)·`stock/attest.py`(칩 증명)가 확인한다. 검사를 끄는 설정은 두지 않는다).
- 액션 반환: `None` → 같은 화면을 다시 그려 render(폼 초기화), 화면 dict → render, 리스트 → 명령 그대로.
  `ctx.invalidate(topic…)` → 웹소켓 `{"type":"ui","topics"}` 브로드캐스트 → 그 topic을 보고 있는 기기가 다시 불러온다
  (화면 기본 topic = 메뉴 키). 웹소켓 재연결 시 앱이 열린 화면을 전부 다시 불러온다(놓친 알림 보정).
- 앱: 메뉴마다 화면 스택(`ServerScreenViewModel`, 뒤로 가기는 `NavigationBackHandler` + 왼쪽 위 화살표). 입력 노드의
  id/value가 폼 상태이고 call 때 form으로 올라간다. 실시간 갱신으로 다시 그릴 때 사용자가 쓰던 text_field 값은 유지.
  **모르는 노드 타입은 `fallback` 노드를 그리거나 건너뛰고, 모르는 명령·속성은 무시**한다 — 서버가 새 기능을 먼저 써도 구버전
  앱이 깨지지 않는다. 렌더러에 노드/명령을 추가할 땐 `UI_RENDERER_VERSION`을 올리고 서버 `NODE_TYPES`에도 추가한다.
- 화면 예: `home`('전체' 화면 — 내 이름 줄(앱 '나' 화면) → 오늘 한 줄 → 묶음별 모든 메뉴 → 가족 줄, 폰 하단 막대 끝 '전체' 칸이 연다), `checklist`(가족 공용 체크리스트, 실시간 동기화, 하위 `checklist/item`).
  `tests/test_ui.py`가 등록된 모든 화면이 아는 노드 타입만 쓰는지 검사한다.

## 디자인 시스템

- 화면은 `docs/design-system.md` 목록의 컴포넌트를 재사용·확장한다. 화면 코드에 색 값(#hex)·크기 숫자(dp)를 직접 쓰지 않는다.
- 새 컴포넌트는 먼저 디자인 시스템에 추가한다: 목록(`docs/design-system.md`) → 토큰(`theme/`) → 컴포넌트(`components/`) → SDUI 노드(`UiNode.kt`·`nodes.py`·`compat.py`).
- SDUI 노드는 컴포넌트와 1:1이고, 속성은 토큰 이름·변형만 받는다. `server/tests/test_ui_design_tokens.py`가 지킨다.
- 목록은 `nodes.list_group`(카드 없는 전폭 목록)으로 만들고, 여백은 앱 `Inset` 토큰 한 곳에서 온다 — 화면마다 여백을 덧대지 않는다.
  카드에 목록을 담는 것은 묶음 바탕(`bg_grouped`, UP-166) 화면과 바텀시트뿐(`docs/design-system.md` "화면 여백 · 목록", LEADER-585).
- 화면 위 고정 영역은 top app bar 하나뿐이다. 화면 제목과 기능 버튼(새로고침 등)은 top app bar에 넣고, 그 아래에 고정된 제목·버튼 줄을 따로 두지 않는다.
  화면은 `ScreenScaffold`(title·onRefresh·actions)로 만들면 폰에서는 `MoonletTopBar`로 올라간다(넓은 화면은 상단 바가 없어 본문 머리 한 줄). SDUI 화면의 `title`·`actions`도 같은 길이다.

## 통신 채널 (웹소켓 + FCM)

- 서버 `Messenger.send`: 기기별로 웹소켓 연결 시 `/ws`로 보내고 `ws_ack_timeout_seconds`(3초) 안에 ack 없으면 FCM
  data-only로 폴백. 연결도 토큰도 없으면 pending → 다음 웹소켓 연결 시 재전송(7일). 기록: `deliveries.channel/status`.
- `/ws` 프로토콜: 첫 프레임 `{"type":"auth","token","device_id","platform"}` → `ready`. `ping/pong`, `msg`/`ack`,
  `ui`(SDUI 갱신 알림, ack 없음).
  토큰을 URL에 싣지 않는다(브라우저 WebSocket은 헤더 불가). 실패 시 close 4401.
- 연결 상태는 서버 메모리(`ConnectionHub`)에 있으므로 **uvicorn 단일 워커 전제**.
- 클라이언트 `RealtimeClient`: 로그인 동안 상시 연결, 지수 백오프(≤30s), 20s 핑/45s 무응답 재연결, 포그라운드 시 즉시 재연결.
- 중복 제거: `MessageCenter`가 유일한 입구. `MessageDeduplicator`가 최근 512개 ID를 `RingBuffer`로 기억하고 디스크에
  원자적 저장(Android `files/messaging/dedup.ring`, iOS·데스크톱 Application Support, 웹 localStorage).
  FCM으로 받은 건 `POST /api/messages/ack`로 ack.
- 메시지 `kind="app_update"`를 받으면 업데이트 확인을 트리거한다.

## 해외 경유 VPN (WireGuard)

- 구조: 기기 ─WireGuard UDP→ 해외 VPS 노드 ─NAT→ 인터넷. Moonlet 서버는 패킷을 만지지 않고 키·주소·권한만 관리한다.
  권한 키 `vpn`(Captain 자동, 다른 역할은 Roles에서 켠다).
- 서버(`vpn.py`, `routers/vpn.py`): 기기가 `PUT /api/vpn/peer`로 공개키 등록 → 주소(10.66.x.y/32 + fd66:6d6f:6f6e::/128)와
  노드 목록을 받는다. 주소는 기기당 하나라 위치를 바꿔도 재등록이 없다. 노드 에이전트는 노드 토큰(해시만 저장)으로
  `POST /agent/hello`(노드 공개키·접속 주소), `GET /agent/peers`(5초 폴링)를 부른다. 활성 계정 + `vpn` 권한인 기기만
  peer 목록에 들어가므로 권한 회수·비활성화·로그아웃 시 5초 안에 노드에서 빠진다. 노드는 30초 안에 폴링했으면 온라인.
- 노드(`ops/vpn-node`): `install.sh`(Ubuntu/Debian, root, 입력값 검사·토큰은 입력/파일) → `wg-quick@wg0`(주소·NAT·기기 간 차단·
  터널→노드 자신(INPUT)·내부망/IMDS(FORWARD) 차단·MSS 클램프, #833) +
  `moonlet-vpn-agent`(stdlib만, https만·systemd 샌드박스, 실제 `wg show`와 비교해 차이만 반영). 노드에는 WireGuard UDP 포트 외 인바운드가 필요 없다.
  규칙 순서·짝(PostUp↔PostDown)은 `server/tests/test_vpn_node_scripts.py`가 지킨다.
  주소 대역은 `vpn.py`의 SUBNET과 `render-wg-conf.sh`를 같이 바꿔야 한다.
- 클라이언트: core `VpnManager`(위치 선택 저장, 연결 시마다 peer 재등록, 핸드셰이크 3분 끊기면 재확인 → 403이면 터널 내림,
  권한 빠지면 내림, 로그아웃 시 내림) + 플랫폼 `VpnTunnel`(`PlatformServices.vpnTunnel`, 없으면 화면이 "Android만 지원" 안내).
- Android: `vpn/WireGuardVpnTunnel`(wireguard `tunnel` 라이브러리 GoBackend, AllowedIPs 0.0.0.0/0·::/0 단일 peer라 터널 밖
  누출 차단, **Moonlet 앱 자신은 터널 제외**, 개인키는 `noBackupFilesDir`) + `vpn/VpnForegroundService`(터널이 떠 있는 동안
  포그라운드 서비스, 타입 `systemExempted` → 거부되면 `specialUse`, 알림에 위치·사용량·연결 끊기). 시스템 VPN 동의는
  `MainActivity`의 launcher로 받고, '항상 켜기 VPN'으로 깨워지면 마지막 설정(`last-config.json`)으로 재연결.
- iOS는 NetworkExtension(Packet Tunnel) + WireGuardKit이 필요해 Apple Developer 계정 이후로 미룸.

## Claude Code 재로그인 (`admin.claude`)

- 맥의 Claude Code CLI 인증이 만료됐을 때 앱에서 다시 로그인한다. 메뉴 키 `admin.claude`(관리 메뉴 "Claude")는 역할 권한이 아니라
  `catalog.OWNER_FEATURES` — **집주인 계정에만** 붙고 API도 `require_owner`로 막는다(Captain으로 올려도, Roles에서도 못 준다).
- 서버 `claude_login.py`: `claude auth login --claudeai`를 PTY로 띄워 수동 승인 URL(`code=true`)을 받고 → 앱이 그 URL을 열어
  승인 → 화면에 나온 `코드#state`를 앱이 보내면 같은 프로세스의 "Paste code" 프롬프트에 넣는다. PKCE 값이 그 프로세스에만
  있으므로 로그인은 동시에 하나, 10분(`MOONLET_CLAUDE_LOGIN_TTL_SECONDS`) 지나면 정리. 맥 화면에 브라우저가 뜨지 않게
  빈 `open`을 PATH 앞에 둔다. 부모가 PTY 슬레이브를 쥐고 있어야 종료 직전 출력(성공/실패 문구)이 남는다(macOS).
- 성공 후 `claude auth status`가 로그아웃이면 `~/.claude/.credentials.json`의 `claudeAiOauth`를 키체인
  `Claude Code-credentials`에 옮긴다(2026-10 실제 사례: CLI가 파일에만 쓰고 키체인의 낡은 값이 우선 읽힘). 비밀값은
  `security -i` stdin으로 넘겨 ps에 안 보이게 한다. 이미 떠 있던 claude 프로세스는 재시작해야 새 인증을 읽을 수 있다.
- API: `GET /api/claude/status` · `POST /api/claude/login`(URL) · `POST /api/claude/login/code` · `DELETE /api/claude/login`.
  테스트는 실제 CLI처럼 동작하는 가짜 `claude`(`tests/test_claude.py`)와 `MOONLET_CLAUDE_BIN`/`MOONLET_CLAUDE_CONFIG_DIR`로 한다.

## 원격 조종 (`admin.remote`, 설계 AR-16)

- 맥미니의 AI(Claude Code)가 Windows PC의 Moonlet 데스크톱 앱을 통해 화면을 찍고 마우스·키보드를 움직인다.
  통로는 기존 웹소켓 `/ws`(`rc_state`·`rc_result` 기기→서버, `rc`·`rc_off` 서버→기기, 형식은 `rc.py` 머리말).
- **조종 API는 공개 포트에 없다.** `MOONLET_RC_LOCAL_PORT`(기본 0 = 꺼짐)를 주면 서버가 같은 프로세스 안에서
  `127.0.0.1:<포트>`에 작은 앱(`rc_local.py`: `GET /rc/devices`·`POST /rc/devices/{기기}/do`·`GET /rc/log`)을 따로 연다.
  Cloudflare Tunnel은 8790만 가리키므로 밖에서 닿지 않는다. 인증은 `MOONLET_RC_TOKEN_FILE`(없으면 서버가 0600으로 만든다)의 값을
  `Authorization: Bearer`로. 시그널 처리기를 건드리지 않는 `uvicorn.Server` 하위 클래스라 launchd 재시작은 바깥 서버가 받는다.
- 조종 가능 = 연결 중 · 집주인 계정 기기 · `desktop` · 기기의 마지막 `rc_state`가 허용이고 기한 안. 아니면 바로 409(줄 세우지 않음).
  한 기기에 한 명령씩(잠금), 결과가 안 오면 504/502 "결과를 모름"(다시 보내지 않음). 허용은 **기기에서만** 켠다 — 서버·AI는 끄기만(`rc_off`).
- 명령: `shot` `move` `click` `scroll` `type` `key`(rc_version 1) + `drag` `info` `windows` `focus` `copy`(2, 앱이 `rc_state.ops`로 알림 —
  모르는 앱에는 보내지 않고 409 `needs_update`). `batch`는 서버가 풀어 단계마다 보내고 기록한다(기기는 모름, 실패하면 거기서 멈춤).
  창 목록·앞으로·유휴 시간·보안 화면·소리 키는 데스크톱 `WindowsNative`(JNA user32). `powershell`(사람 결정 UP-94, UP-68을 뒤집음)은 데스크톱 `ShellRunner`가 `powershell.exe -NoProfile -NonInteractive -EncodedCommand`로 돌린다(제한 시간·출력 상한, 명령 원문·종료 코드 기록).
- 모든 명령은 `Record` `rc_log`(최근 5000건)에 남는다. `type` 글자는 앞 200자, `secret`이면 글자 수만. 서버 로그 파일에는 args를 안 쓴다.
- 관리 화면 `admin.remote`(SDUI, `ui/screens/remote.py`): `catalog.OWNER_FEATURES`라 집주인에게만 — 기기·허용 상태, 최근 기록 50건, [모두 끊기].
- AI 쪽 창구는 CLI `scripts/moonlet-rc`와 스킬 `ops/claude-skills/moonlet-remote`. 시험: `tests/test_rc.py`(로컬 앱을 같은 이벤트 루프에서 부른다).
- 같은 로컬 창구의 `/screen/*`는 그리핀 화면 보기(`screen.py`, LEADER-1029): 집주인 기기가 웹소켓으로 올린 화면 사진(메모리 10분)·화면 정보를
  세션 엔진(`ccengine/screen.py`, 훅 `/v1/hook/screen`)이 받아 그리핀 스킬 `moonlet-screen`에 파일로 준다. 프레임 형식은 `screen.py` 머리말. 시험: `tests/test_screen.py`·`tests/test_ccengine_screen.py`.
- 파일 명령 `fs_roots` `fs_list` `fs_stat` `fs_preview` `fs_mkdir` `fs_rename` `fs_trash` `fs_send` `fs_recv`(rc_version 4, 집주인 지시 LEADER-965 — AR-16의 보류를 뒤집음)는
  파일 탐색기(`files`)만 쓴다(`rc.call`). AI 로컬 창구(8792)에는 열지 않는다. 파일 내용은 웹소켓에 싣지 않는다(`/api/files/xfer`). macOS 데스크톱은 파일 명령만.

## 범용 작업 — 데스크톱 PC를 계산 작업자로 (집주인 지시 LEADER-1480, 설계 `docs/compute-jobs.md`)

- 서버 `compute.py`(`app.state.compute`): 작업 줄(표 `compute_jobs`) → 맡을 수 있는 집주인 Windows PC에 `job_offer` → 임대(60초, `job_progress`로 연장) → 결과. 끊기거나 임대가 끝나면 회수해 다른 PC로.
  프레임은 rc와 따로(`job_*`, 형식은 `compute.py` 머리말). 파일은 `routers/compute.py`의 GET 입력·PUT 결과(헤더 `X-Job-Token`, 그 임대에만 맞음).
- kind는 화이트리스트(`ffmpeg` preset 넷 · `whisper` 음성→글 · `comfy_sdxl` 그림). 명령줄·ComfyUI 작업 흐름은 앱의 `FfmpegPresets`·`WhisperArgs`·`ComfyArgs`가 만든다 — 서버는 이름·숫자만. 그림 프롬프트는 params(표에 남음)가 아니라 입력 파일로.
- nsfw(`sfw=False`)도 맡긴다 — 임시 폴더에서 돌리고 바로 지움(집주인 결정 UP-449 A). `job_hello`의 `wipes`가 true인 앱에만 주고, 새 kind도 파일·이름을 작업 폴더 밖에 남기지 않아야 한다(설계 7절).
- 앱 `core/compute/ComputeWorker`(스위치 기본 꺼짐, 5분 입력 없고 게임·영상도 아닐 때만 맡고 사람이 돌아오면 바로 돌려줌) + 데스크톱 `DesktopComputeHost`(도구는 설치하지 않고 `%LOCALAPPDATA%\MoonletTools`·PATH에서 찾음 — 앱 폴더는 업데이트가 비운다).
- 시험: `tests/test_compute.py`(가짜 기기) · `ComputeWorkerTest` · `DesktopComputeHostTest`(진짜 ffmpeg가 있으면 실제 preset).

## 파일 탐색기 (`files`, 설계 AR-51)

- 맥미니(`target=server`, `files_local.py`)와 데스크톱 기기(`target=<기기 id>`, `files_remote.py` → rc `fs_*`)를
  같은 `/api/files/{target}/…`로 보인다(`routers/files.py`). 집주인만(`OWNER_FEATURES`). 기기는 원격 조종 허용 스위치가 켜져 있어야 한다.
  실패는 `{"error": 코드, "detail": "한국어 한 줄"}`(`files.ERRORS`) — 화면이 detail을 그대로 쓴다. 메뉴는 네이티브 화면을 아는 앱(렌더러 32, `FILES_RENDERER`)에만.
- 큰 파일은 8MB 조각 `PUT /api/files/xfer/{id}?offset=`로 서버 `files-tmp/`(releases_dir 옆)에 모은 뒤 넘긴다. 받기는 10분 서명 링크 `/api/files/dl`(Range).
  상태는 메모리만 — 재시작하면 도중 전송은 실패. 한도: 파일 10GB, 임시 합계 20GB, 빈 공간 10GB 유지.
- 지우기는 휴지통만(맥미니 `/usr/bin/trash`, 기기 `moveToTrash`). 휴지통이 없는 곳은 `no_trash`로 거절 — 영구 삭제 길은 없다.
  `~/srv/moonlet/` 안은 쓰기 작업을 막는다(`protected`).
- 모든 작업은 Record `files_log`(최근 10000건, `admin.remote` 화면 '파일 기록'). 서버 로그 파일에는 경로를 쓰지 않는다(접근 로그의 쿼리도 뺀다).

## 소설 (`novel`, 집주인 지시 LEADER-1507)

- 이 맥의 소설 폴더(`MOONLET_NOVEL_DIR`, 기본 `~/Documents/소설`)를 읽기만 한다. 폴더 하나 = 작품, 바로 아래 `NNN화 <제목>.txt` = 화(`novel/store.py`).
  화면을 열 때마다 파일 이름만 다시 읽어 새 화·고친 화가 앱 배포 없이 보인다. **파일이 아니라 작품을 연다** — 화 경계는 읽는 사람에게 드러나지 않게 한다.
- 집주인만(`OWNER_FEATURES`). 목록·화 목록은 SDUI(`ui/screens/novel.py`), 본문·자리·책갈피는 `routers/novel.py`(`OwnerUser`), 읽기는 앱 화면
  `novel/read`(`ui/novel/`, 렌더러 46 `NOVEL_RENDERER`) — 글 모양·쪽 나누기·보기 설정은 서재 글 뷰어(`TextReader`)와 같은 부품.
- **비공개**: 작품은 폴더 이름의 해시로만 부르고, 제목·본문을 로그·오류 글·이용 기록·시험·커밋에 쓰지 않는다. 시험은 지어낸 글(`tests/novel_fixtures.py`)만 쓴다.
- 읽던 자리는 서버 표 `novel_reading`("몇 화의 어디" + 글 조각). 고쳐진 글에서 다시 찾는 셈은 앱 `core/novel/Novel.kt` `findPlace` 하나다.
  앱은 사람이 자리를 옮긴 뒤에만 저장한다(열어만 둔 기기가 다른 기기의 자리를 덮지 않게).
- 시험: `tests/test_novel.py` · `FindPlaceTest` · `NovelReaderTest`.

## 그리핀 — Claude Code 세션 (`admin.cc`, 설계 AR-30)

- 집주인이 앱에서 이 맥의 Claude Code 세션을 연다(Ikran을 거치지 않음, 사람 지시 LEADER-441). 메뉴 키 `admin.cc`("그리핀", 집주인 결정 UP-189)는
  `catalog.OWNER_FEATURES` — 집주인에게만, 관리 묶음, `pin` 없음.
- **세션 엔진은 운영 서버와 다른 프로세스**다: `server/moonlet_server/ccengine/`(launchd `com.stellaforge.moonlet.ccengine`,
  `server/run-ccengine.sh`, 127.0.0.1:8793). 서버가 하루 여러 번 재시작돼도 실행 중인 턴이 끊기지 않게 하려는 것.
  엔진은 Moonlet 서버 모듈을 import하지 않고, 서버도 `ccengine`을 import하지 않는다(`test_cc.py`가 지킴) — 엔진 재시작이 필요한지는
  `ccengine/`·`run-ccengine.sh`·`pyproject.toml`·`uv.lock`이 바뀌었나로만 판단한다.
- 미리보기(LEADER-1472, 설계 AR-69): 같은 엔진 프로세스가 관문 `127.0.0.1:8794`(`ccengine/preview.py`)도 띄운다. 그리핀 세션이 MCP
  `moonlet_preview`로 개발 서버 포트를 등록하면 `pv-<id>.stella-forge.com`으로 연다. 관문은 서버가 `/v1/previews/{id}/ticket`으로 받아 간
  60초 한 번 쓰는 표만 믿는다(권한 확인은 서버 몫). 목록은 엔진 메모리에만 — 엔진을 다시 켜면 미리보기는 모두 닫힌다.
- 엔진: 한 턴 = `claude -p --output-format stream-json …` 자식 하나(`--name moonlet-<id>` → 다음부터 `--resume moonlet-<id>`).
  자식 env에서 `CLAUDE_*`·`ANTHROPIC_*`를 지운다. 세션당 한 턴, 도는 중 메시지는 모아 다음 턴 하나로. 동시 3턴. 자기 DB
  `~/srv/moonlet/data/cc/engine.db`(운영 DB와 따로). 토큰 두 개: 서버 토큰(`~/srv/moonlet/secrets/cc-engine.token`, 엔진이 만든다) ·
  훅 토큰(켤 때마다 새로, 자식 env로만 — 세션 안의 Claude가 자기 질문에 답하지 못하게).
- 도구 승인은 Ikran auto 모드와 같다: PreToolUse 훅(`ccengine/hook.py`)이 다 허용하고, 첫 레포 안 쓰기만 worktree/main을 묻는다
  (worktree는 `~/srv/moonlet/worktrees/<레포>/<id>`, 브랜치 `moonlet/<id>`, 고르면 그 쓰기를 거절하고 worktree를 cwd로 같은 메시지를
  다시 돌린다. 10분 무응답이면 main). `~/srv/moonlet/secrets`를 건드리는 입력은 거절.
  Claude Code가 스스로 사람에게 묻는 도구(`.claude/**` 같은 보호 경로)는 승인 MCP(`permission_mcp.py`의 `approve` → 엔진 `/v1/hook/permission`)가
  앱에 [허용]/[거부]/[항상] 카드를 띄운다. 10분 무응답·엔진에 못 닿음이면 거부(fail-closed). [항상]은 그 세션 안에서만 같은 도구 + 같은 경로
  (`always_rules`). 같은 MCP 서버의 `ask_choice`는 선택지 카드(버튼 + 직접 쓰기) — 스펙이 틀리면(선택지 0개·10개 초과·200자 초과) 묻지 않고
  도구 오류로 돌려준다. model·effort는 `PATCH /v1/sessions/{id}`로 다음 턴부터(화면 `admin.cc/options`).
  엔진이 재시작되면 돌던 세션은 `interrupted` — 자동으로 다시 돌리지 않고, 다음 메시지의 첫 턴 한 번만 안내를 붙인다.
- tf 창구(AR-32, `ccengine/tflink.py`): 따로 둔 MCP 서버 `moonlet_tf`(`tf_mcp.py`)의 send·show·inbox·answer → 엔진 `/v1/hook/tf`가
  `nodes.toml`의 루트 노드 CLI를 `ticket <동작> --via="그리핀 세션 N" -- <path> …`으로 부른다 — 노드는 도구 인자 `instance`·번호 접두어(`tftf.LEADER-1`) →
  세션 레포를 품은 인스턴스(tftf 레포 세션 → `tftf:/`) → 기본 `moonlet:/` 순서로 고른다(집주인 지시 LEADER-688). send·answer는 카드 없이 그리핀이 바로 낸다(집주인 지시 LEADER-769 — "tf 티켓 등록과 답변 채택은 너가 할 수 있어야 해").
  집주인 확인(LEADER-753)은 대화에서 받는다: 두 도구 모두 `owner_said`(집주인이 확인·결정한 말, 원문)가 없으면 거절하고, 있으면 티켓 스레드에 note로 남긴다.
  send는 보낸 것을 `tf_ticket` 줄로 대화에 보인다. answer는 `choice`(선택지 라벨, inbox의 choices 중 하나)·`note`를 서버 tf 메뉴 답하기와 같은
  `ticket apply`(stdin "결정 보드 답변" 한 줄)로 내고, `choice` 없이 부르면 결정 카드(`tf_ask` 이벤트)만 띄운다. 보낸 지시 ID(= tf trace 뿌리)는 새 표 `cc_tf_links`에 남는다(`GET /v1/tf/links`).
  서버 tf watch가 `POST /v1/sessions/{id}/tf`로 소식을 넘기면 `tf_notice` 줄 + 깨우기(2분 모으기·직전 깨우기 뒤 10분·세션당 하루 6·전체 20·
  한 번에 하나, 끝난 세션은 알림만, 넘으면 `tf_unwoken`). 셸로 `taskforce ticket|human … send|apply|answer`는 moonlet tf(폴더·그 레포의 worktree·명령에 그 경로)를 겨눌 때만 훅이 거절한다(`gate.tf_targets` — 다른 인스턴스는 그 레포의 창구를 그대로 쓴다).
  서버 쪽(`tf.py` TfWatcher): 루트 노드마다 `@up`·`@up:AU` 새 티켓은 trace 뿌리로, 끝난 티켓은 자기 번호로 그 노드의 연결 표를 찾아
  넘긴다(같은 뿌리면 가장 최근의 열린 세션). 넘긴 결정은 tf 의견 요청 푸시를 보내지 않고(앱 안 알림 목록엔 남김), `CcWatcher`가
  깨우지 못한 때(`tf_notice` closed·`tf_unwoken`)만 그리핀 푸시를 보낸다. 대화의 `tf_ticket`은 티켓 카드(board 한 번, 5초 기억).
  `tf_ask`는 결정 카드: 버튼이 액션 `tf_answer` → `TfCli.answer`(Claude 턴을 거치지 않음), inbox에서 빠지면 "답함: <show 결과 첫 줄>".
  렌더러 12 앱에는 Claude 글 안 티켓 번호(board에 보이는 접두어 + UP)를 `moonlet://tf/<인스턴스>.<번호>` 링크로(`docs/design-system.md` "앱 안 링크 주소"), tf 티켓 화면에
  '이 지시를 낸 대화'(연결 표), 입력창 줄에 [tf에 맡기기](정해진 메시지 한 통).
  3단계: tf 티켓 화면 [그리핀에서 이어 얘기하기](액션 `griffin_continue` — tf 폴더를 레포로 등록·새 세션 `tf_root`), 그리핀 맨 위
  "답을 기다려요"(그리핀 세션만 — 질문 대기 + 안 읽은 새 답. tf 결정은 TF 탭에서만, LEADER-653), 세션 화면 위 칩 "tf 진행 중 N · 보고 N" → `admin.cc/session/tickets`.
- 서버(`cc.py`): `EngineClient`(화면·액션용 HTTP) + `CcWatcher`(엔진 `GET /v1/events` NDJSON → 주제 `admin.cc`·`admin.cc:s:<id>`를
  1초씩 모아 집주인 기기에만). 서버는 아무것도 저장하지 않는다. 엔진이 없거나 토큰 파일이 없으면 화면은 "세션 엔진이 꺼져 있어요".
  엔진만 재시작되는 사이(LEADER-636)에는 대화 화면이 서버 메모리에 둔 마지막 대화(세션 20개까지)를 같은 key로 다시 그리고 입력창 위에
  "다시 연결하는 중"을 띄운다(지금 턴은 회색 '연결 복구 중', 3초마다 다시 받음). 엔진이 뜨면 돌던 턴은 빨강 '끊김'과 엔진 안내 줄로 갈린다.
  엔진 주소·토큰 경로는 코드 기본값(`cc_engine_url`·`cc_token_file`) — `server.env`를 쓰지 않는다.
- 세션 열기 요청 ID(#590): 앱의 `POST /api/cc/sessions {cid}`는 서버가 `<사용자>:<cid>`로 엔진에 넘기고, 엔진은 그 ID·내용 해시·연 세션을
  표 `cc_commands`에 세션 줄과 한 트랜잭션으로 남긴다(줄이 있으면 세션도 있다). 같은 ID·같은 내용 → 앞 세션(`again: true`, 서버·엔진 재시작·응답 유실에도) ·
  같은 ID·다른 내용 → 409 · 엔진에 못 닿음 → 503(열렸는지 모름 — 같은 cid로 다시 보내도 하나) · `GET /api/cc/commands/{cid}` → `{state: "done", session}`, 404면 연 것 없음.
  보관 7일(`store.COMMAND_TTL`) — 지나면 같은 ID도 새 명령. 첫 메시지 보내기·worktree 만들기는 기록 뒤의 일이라, 그 사이 엔진이 꺼지면
  다시 보내도 같은 빈 세션을 받을 뿐 첫 메시지를 다시 넣지는 않는다(외부 효과까지 한 번을 약속하지 않는다). cid 없는 요청(SDUI)은 매번 연다.
- 화면(`ui/screens/cc.py`, 전부 SDUI)은 3단계(DV-432): `admin.cc` 레포 목록(머리에 Claude 사용량 한 줄 — `claude_quota` 계정 조회 값만,
  레포마다 열린 세션 수·실행 중·질문 대기·마지막 활동) → `admin.cc/repo?r=` 그 레포의 세션 목록(맨 위 [새 세션], 상태·모델·컨텍스트 %·
  worktree, 맨 아래 접힌 보관함) → `admin.cc/session` 대화(채팅 순서: 지난 대화 옛것 위 → 지금 턴 → 질문 카드 → 맨 아래 고정 입력창).
  그 밖에 레포 관리 · 새 세션(`r`, 세션과 같은 입력창) · 보관함 · 세션 보관(worktree 남기기/지우기). 입력창은 화면 칸 `composer`·
  `stick_bottom`(렌더러 8, 키보드·떠 있는 탭 바 위, 데스크톱·웹은 Enter 보내기 / Shift+Enter 줄바꿈). 렌더러 7 이하 앱에는 `compat.py`가
  composer를 본문 맨 위 카드로 낮추고 순서는 새것이 위.
- 네이티브 대화 데이터(집주인 지시 LEADER-704, `cc_view.py`): `GET /api/cc/sessions/{sid}?pages=N`(대화 화면을 노드 없이 데이터로 — 줄·지금 턴·질문·
  대기 글·진행 띠·입력창 칩, 글은 `markdown.doc()` 블록) · `POST /api/cc/sessions/{sid}/op/{name} {args}`(SDUI 대화 화면의 같은 액션 함수를 부른다.
  멈추기·답하기·칩 등은 응답 `state`에 대화 줄 밖의 바뀐 칸(`cc_view.head`)을 실어, 앱이 먼저 바꾼 화면을 맞추고 전체를 다시 받지 않는다 — DV-1080).
  갱신은 SDUI와 같은 웹소켓 `ui` 주제. 바뀐 것만 받기(DV-782): 응답의 `seq`를 `?since=`로 다시 물으면 `delta: true`와 함께
  대화 줄은 since에 걸친 마지막 턴과 tf 카드·시각 줄만 싣고 나머지는 `{"key","same":true}`(앱이 제 줄을 key로 꺼내 쓰고, 없는 key면 전체를 다시 받음).
  나머지 칸(지금 턴 `live`·질문·입력창 …)은 늘 전체다. Claude 답이 써지는 중간 글은 `live.doc` — 엔진이 0.5초마다 알려 그때마다 주제가 온다. 네이티브 화면이 있는 앱은 `admin.cc/session`을 SDUI로 받지 않고 이 데이터로 그리고, 옛 앱은 지금처럼
  SDUI 화면을 받는다(서버는 버전으로 가르지 않는다). 이용 기록은 같은 route에 detail `native`. `tests/test_cc_view.py`가 모든 대화 장면에서
  SDUI 화면의 줄 key·보이는 글이 데이터에 다 있는지 맞댄다 — SDUI 대화 화면을 고치면 데이터도 같이 고친다.
- 앱 대화 부품(LEADER-936): 그리핀·tf 모듈 대화·노바가 함께 쓰는 것은 `shared/ui/.../chat/`·`shared/core/.../chat/`(세션 화면 `ChatSessionScreen`·상태 `ChatSession`,
  목록 `ChatList*`, 새 대화 `ChatNew*`, 작은 화면 `ChatPage*`, 말풍선·타임라인 `ChatBubble`·`ChatItems`, 시트 `ChatSheets`, 화면 등록 `ChatScreens`,
  데이터 `ChatView`·`ChatRepository`(`MoonletCore.chat`)·기기 기억 `ChatCache`). 그리핀만 쓰는 것은 `…/griffin/`: 홈 저장소 `GriffinData`·`GriffinState`,
  목록 줄 만들기 `GriffinRows`, 레포 시트 `GriffinRepoSheets`, 알파 모드 `GriffinAlpha`. 화면 경로는 새 이름 `chat/…`도 옛 `admin.cc/…`와 같은 화면으로 받는다
  (`ChatRoutes.kt` `CHAT_ROUTE_ALIASES`, 렌더러 31 — 레포·예약 화면은 그리핀 것이라 새 이름 없음). 딥링크는 `moonlet://griffin/<번호>` 그대로.
  서버(`chat_routes.py`, LEADER-936 2단계)는 두 이름을 다 받고(등록된 이름 `admin.cc/…`로 풀어 같은 권한·같은 이용 기록 이름), 노바·tf 모듈 대화가
  내보내는 경로는 요청 `X-Moonlet-UI`가 31 이상일 때만 `chat/…`로 바꾼다(앱은 이 헤더를 모든 요청에 싣는다). 그리핀은 `admin.cc/…` 그대로.
  소속 목록 주제는 `chat:scope:<소속>`. 엔진 이름 `cc`는 그대로 — 이유는 `docs/chat-core.md` "이름".
- backend(AR-34 — 한 턴을 누가 도나: claude·openrouter, 엔진 `backends/`)는 엔진 `GET /v1/backends` 표에 있는 것만 화면에 보인다.
  레포 없는 openrouter는 레포 목록 맨 위 한 줄 → `admin.cc/repo?b=openrouter` 대화 목록 → `admin.cc/new?b=` 새 대화(모델 줄) →
  `admin.cc/models`(기본·최근 5개·찾기, 세션이면 PATCH). 답마다 모델 이름, 턴 끝 입력·출력 토큰·$, 부제·옵션에 세션 비용,
  옵션(`admin.cc/options`)에서 모델·시스템 프롬프트. 레포에서 도는 backend가 둘 이상이면 새 세션에 칩. tf 연결은 claude 세션만.
- 렌더러 12 대화 모양은 Claude Android 앱을 따른다(LEADER-470·472): 두 줄 카드 입력창(`composer style="card"` — [+] 바텀시트에 사진·파일
  타일과 `menu`(작업 위치·모델·대화 링크·보관), 모델·노력 칩 `tools` → 모델 바텀시트(명령 `sheet`), 실행 중 빈 입력이면 오른쪽이 `stop`) ·
  내 말은 오른쪽 어두운 말풍선(이름 줄 없음) · 이어진 도구 실행은 접힌 한 줄(`disclosure`) · 30분 넘게 벌어진 내 말 앞 시각 구분선 ·
  끝난 턴 답 아래 복사 · 움직이는 점(`status style="working"`) · 세로 버튼 권한 카드. 세션 메뉴([⋮])도 바텀시트. 11 이하 앱은 예전 모양
  (메뉴·model 화면 `admin.cc/menu`·`admin.cc/options`)을 그대로 받는다.
- 파일(P3, DV-432): 렌더러 12 입력창(`image_picker upload="upload"`)은 고르는 즉시 한 파일씩 액션 `upload`로 보내고, 서버는 엔진
  `POST /v1/uploads`(세션 없이 맡기기, `uploads/_staged/st_…`, 하루 지나면 지움)로 넘겨 결과 명령 `attached`로 id를 돌려준다. 보낼 때는 id만
  실린다 → 한 메시지 20개(한 개 20MB). 11 이하 앱은 한 요청에 base64로 다 싣으므로 4개까지(Cloudflare 요청 한도) — 서버가 하나씩 맡긴다.
  메시지·새 세션의 맡긴 id는 엔진이 그 세션의 `data/cc/uploads/<id>/`로 옮기고 턴 글 끝에 절대 경로를 알린다(그 폴더는 `--add-dir`).
  새 세션은 글 없이 파일만으로도 시작한다(제목은 파일 이름). 올린 파일과
  Claude가 쓴 파일(Write·Edit 등, 이벤트 `tool.path`)에는 [받기] — 10분짜리 서명 링크 `/api/cc/file`(`routers/cc.py`, 집주인만,
  `no-store`)이 엔진 `GET /v1/sessions/{id}/file`(세션 레포·worktree·업로드 폴더 안만, `.git` 제외, 50MB까지)을 흘려 보낸다.
  렌더러 8 이하 앱에는 compat이 attach를 뺀다.
- 예약 작업(DV-544, `ui/screens/cc_schedule.py`): `admin.cc/schedules`(레포별 목록) → `admin.cc/schedule?id=`(다음 실행·[지금 한 번]·[일시정지]·실행 기록)
  → `admin.cc/schedule/edit`(프리셋 칩 + 오전/오후·시·분 칩, 칩마다 액션 `preview`가 다음 실행·30분보다 잦으면 경고를 다시 그림, cron 직접 입력은 마지막 칩).
  들어가는 곳: 그리핀 첫 화면·레포 화면의 '예약 작업' 줄, 새 세션 [+]의 '이 프롬프트를 예약으로', 예약이 연 세션 위 [원래 예약 보기].
  엔진 `GET|POST /v1/schedules`·`GET|PATCH|DELETE /v1/schedules/{id}`·`POST …/run`·`GET /v1/cron/preview` — 스킬 `moonlet-schedule`과 같은 표
  `cc_schedules`에 새 표 `cc_schedule_state`(일시정지)·`cc_schedule_runs`(연 세션)만 더했다. 세션 요약의 `schedule_id`가 연 예약.
  한 번짜리(DV-697, 스킬 `schedule add --in|--at`만): 새 표 `cc_schedule_once`(run_at), cron은 빈 글, 돈 뒤 `last_run`을 조건부로 적어(`claim_once`) 다시 안 돈다. 앱에서는 [고치기]가 없다.
- 푸시(P3): `CcWatcher`가 턴 끝·질문 이벤트를 집주인 안드로이드에 `type=notice`로(누르면 `admin.cc/session`, tag `cc:<id>`).
  스킬 `moonlet-notify`(DV-697, 엔진 `/v1/hook/notify`)는 `notice` 이벤트에 `push`를 실어 같은 길로 보낸다(tag `cc:<id>:notify:<seq>`, 그 턴의 턴 끝 알림은 뺀다).
- 시험: `tests/test_ccengine.py`(엔진을 빈 포트에 진짜 uvicorn으로 띄우고 가짜 claude `tests/fake_claude_cc.py`로) ·
  `tests/test_cc.py`(집주인 전용 · 엔진 꺼짐 · 진짜 엔진과 끝에서 끝까지). conftest가 운영 엔진(8793)에 닿지 않게 막는다.

## 노바 — 메뉴별 AI 도우미 (집주인 지시 LEADER-889, 설계 UX-232)

노바(Nova)는 메뉴마다 붙는 AI 도우미다. 그 메뉴 기능 자체를 말로 묻는다(구글 앱 곳곳의 제미나이 아이콘 같은 느낌). 지금은 그리핀 하나다.
그리핀 팩은 세션을 찾아 읽고, tf(moonlet tf·tftf)에 일을 보내고 소식을 읽는다(LEADER-934, 설계 UX-251 — 그리핀 세션과 같은 tf 능력·같은 확인 규칙).
- **버튼은 메뉴가 직접 넣는다**: 공통 토글·설정이 없다. 메뉴 화면 앱 바 [⋮] 바로 왼쪽에 `NovaButton("<메뉴 키>", onOpen)`(`components/Nova.kt`, 그리핀 홈은 `ChatList.kt`).
  누르면 늘 새 대화(`chat/new?scope=nova&target=<메뉴 키>` — 렌더러 30 이하 앱은 `admin.cc/new?…`). 대화는 **첫 메시지를 보낼 때** 생긴다 — 눌렀다 나가면 빈 대화가 안 쌓인다.
- **화면은 그리핀 것을 그대로** 쓴다(공통 채팅 기반, `docs/chat-core.md`). 칸(`chat_plugins.NOVA_SLOTS`)은 tf 모듈 대화 칸(중지·대기열·세션 ⋮·줄 ⋮·밀어서 보관·보관함)
  + 모델 칩(`input.model`) + tf 진행 띠(`session.band` — 이 대화가 보낸 tf 지시가 있을 때만). 첨부·[+]·브랜치·`!`는 없다.
  앱 바 `[←] [노바 문양] 제목 / <메뉴>`(서버 데이터 `glyph: "nova"`, 모델은 칩이 보여 준다). 대화 [⋮]은 이전 대화(그 메뉴의 노바 대화 목록)·새 대화(`nova_packs.menu`).
- **고르는 것**: 에이전트·모델·노력 — 새 대화 위 에이전트 칩 줄(Claude·Codex·grok·Kimi Code·OpenCode, `nova_packs.BACKENDS` 중 엔진에 있는 것 — 그리핀 새 세션 칩 그대로),
  입력창 아랫줄 모델 칩(그리핀 새 세션 부품, 고른 것은 사람·메뉴마다 서버 draft에 6시간)과 대화 모델 칩(그리핀과 같은 `options`, 다음 턴부터).
  Claude 목록은 그리핀 Claude Code 줄에서 "기본" 줄만 노바 기본 `claude-sonnet-5`로 바꾼 것(`nova_packs.choices`, ultracode 뺌). 다른 에이전트는 그리핀 줄 그대로(고르지 않으면 CLI 기본).
  엔진은 세션 열(`cc_sessions.backend`·`model`·`effort`)의 값으로 돈다 — 메시지마다 싣는 하네스 모델은 Claude를 고르지 않았을 때의 기본값일 뿐이다(`profile.AgentProfile.switchable`).
  다른 에이전트도 노바 도구 제한(셸·쓰기·밖 읽기·다른 MCP 없음)을 **실행 전에** 지키는 잠금 꼴(백엔드마다 `nova_argv`)로만 돈다 — 꼴과 실측은 `docs/chat-core.md` "노바 백엔드 표"(#733).
- **소속**: 엔진 표 9 `cc_session_scopes`에 scope `nova`, target = 메뉴 키(`admin.cc`). `cc_sessions`는 바꾸지 않는다. 엔진 목록 기본이 griffin이라
  그리핀 홈·목록·찾기·뱃지·알림에 안 섞인다. 엔진 동시 실행 한도(`max_running`)는 그리핀·tf 모듈 대화와 나눠 쓰고, `/v1/health`의 도는 턴·업데이트 대기(`agent_updates.turns`)는 노바 턴도 센다.
- **팩**(`server/moonlet_server/nova_packs.py` `PACKS`): 메뉴 하나 = 시스템 프롬프트 + 도구 묶음 + 안내 글. 팩 더하기 = 한 줄. 목록·새 대화·열기·턴마다 하네스는 `nova.py`
  (tf 모듈 대화의 `tf_chat.py`와 같은 꼴). 플러그인 등록은 `chat_plugins.PLUGINS`의 `nova`. 볼 수 있는 사람 = 그 메뉴를 볼 수 있는 사람(그리핀은 집주인만) — 열기·목록·보내기마다 서버가 다시 본다.
- **그리핀 팩 도구**: 엔진 MCP `moonlet_nova`(`ccengine/nova_mcp.py`) — `find_sessions`(제목·레포·대화 글 찾기) · `read_session` · `session_status`(답하는 중·줄 섬·질문 대기·안 본 세션) · `list_schedules`.
  엔진 DB를 SQLite 읽기 전용(`mode=ro`)으로 열고, 대상은 늘 griffin 소속(노바·tf 모듈 대화는 안 나온다).
  + tf 창구 `moonlet_tf` 다섯(send·show·inbox·answer·cancel — 그리핀 세션과 같은 `tf_mcp.py`). 기본은 moonlet tf, tftf는 `instance="tftf"`.
  send·answer는 초안을 대화에 보이고 집주인 확인 말(`owner_said`, 원문)이 있어야 나간다(LEADER-753·769, 확인 카드 없음). 경유는 `--via="노바 대화 N"`,
  파일은 tf 팩 대화에서 올린 업로드 file_id만 붙는다(그 밖 노바·경로·가족 대화는 엔진이 거절, `tflink._nova_files_error`). 보고·결정은 그 노바 대화로 돌아온다(그리핀과 같은 깨우기 — 엔진을 다시 켠 뒤 메시지가 없어 하네스가 없으면 알림만 남긴다).
  tf 규칙 맥락은 `ccengine/tf_rules.md`(tf 도구를 실은 턴에만 프로필 맥락 층에 붙는다).
- **주식 팩**(LEADER-1141, UX-334 — 주식 메뉴의 옛 경계 "노바 팩을 만들지 않는다"(AR-56)를 집주인이 바꿈): 대상 `stock`(홈 앱 바) · `stock:<종목 코드>`(종목 앱 바), 집주인만.
  엔진 MCP `moonlet_stock`(`ccengine/stock_mcp.py` → 훅 `/v1/hook/stock` `stockdesk.py` → 서버 로컬 창구 `rc_local.py` `/stock/*` → `ui/screens/stock_nova.py`):
  find_stock · market_status · quote · orderbook · holdings · orders(읽기, 주식 화면과 같은 `stock/service.py` 함수, 칸을 골라 담아 키·토큰·계좌 번호 없음) + draft_order.
  **draft_order는 초안만**: `Orders.draft(made_on="nova")` → 홈 "확인을 기다리는 주문" 줄("노바가 적음")·답의 `stock/confirm` 링크. 나가는 것은 앱 확인 화면의 지문 단추뿐이고,
  노바 쪽 어디에도 `confirm()`·발송 길이 없다(`tests/test_stock_nova.py`가 글자·동작으로 맞댄다). 맥락(장·보유·기다리는 초안·종목 시세)은 보낼 때만 붙인다(`nova._prompted`).
  LEADER-1354(UX-430)로 더한 것: draft_cancel·draft_modify(미체결 주문 취소·**가격만** 정정 초안 — 같은 확인 화면·지문, 정정 발송은 토스 `/modify` 한 곳),
  realized_pnl(`stock/pnl.realized` — 결제일 기준 연도·선입선출·결제일 환율, 해외 250만원 공제 뒤 22% 추정, 산 기록 없는 매도는 '원가 모름'으로 뺌),
  holdings의 원화 환산(홈 요약 카드와 같은 `krw_total`·`_krw_value`·`pnl.fx_gain` — 환차손익은 남은 덩어리가 보유 수량과 맞을 때만).
  위임장은 미국 종목도(통화는 새 표 `stock_mandate_currencies`, 줄 없으면 KRW — 서명할 글·digest에 USD만 들어가 국내 위임장 서명은 그대로) — 실행기는 그 시장 정규장 30분 칸.
  2차(UX-430): 주문 상세 [가격 정정] → 주문 입력 화면 정정 모드(`stock/order?modify=`, 가격 칸만) · 가격 알림(`stock/alerts.py`, 새 표 `stock_price_alerts` —
  알림만, 자동 매도 없음, 정규장 5분마다 `stock/alert_watch.py`가 보고 만든 사람 기기에만 푸시, 노바 draft_alert·list_alerts는 지문 없이 저장) ·
  일정(`stock/schedule.py` — 국내 휴장 특일정보·미국 휴장 규칙 계산·미국 보유 종목 실적·배당 Nasdaq 공개 API, 화면 `stock/schedule`의 새 노드 `month_calendar`(렌더러 44),
  20:00 KST 하루 전 알림 — 설정 새 표 `stock_schedule_settings`, 노바 schedule(month)).
- **롤플레이 팩**(LEADER-1210, AR-63 P2, UX-366): 대상 `rp:<그리핀 세션 번호>` — 롤플레이마다 전용 노바 대화, 집주인만. 입구는 롤플레이 세션 앱 바 [노바]:
  서버가 레포 git config `ikran.nova = rp`인 레포의 열린 그리핀 세션 화면 데이터에만 `nova: "rp:<번호>"`를 싣고(`cc_view.nova_of`), 앱은 그 값이 있을 때만 [⋮] 왼쪽에 `NovaButton`을 그린다.
  엔진 MCP `moonlet_rp`(`ccengine/rp_mcp.py` → 훅 `/v1/hook/rp` `rpdesk.py`): read_play · write_file · use_scene — 그 세션 레포 `plays/<번호>/`의 play.md·scenes/·prompts/만.
  쓰기는 owner_said(그 노바 대화의 집주인 말 원문)가 있어야 돌고, 고친 파일만 커밋한다. 상황극 대화에는 아무것도 넣지 않는다(다음 턴 `rp turn`이 싣는다).
- **생일·기념일 팩**(LEADER-1344, 결정 UP-397): 대상 `people:u<사람>`(목록 앱 바) · `people:u<사람>:<사람 카드>`(카드 앱 바) — 사람마다 자기 목록이라
  대상에 사용자 번호를 싣는다(기사 토론과 같은 꼴). 메뉴가 켜진 가족도 자기 대상만(`nova_guest` — tf 보내기·읽기만, 파일 보내기 없음).
  엔진 MCP `moonlet_people`(`ccengine/people_mcp.py` → 훅 `/v1/hook/people` `peopledesk.py` → 서버 로컬 창구 `rc_local.py` `/people/*` → `people/store.py`):
  list_people · check_dates(서버 계산 양력 날짜 — 노바는 짓지 않는다) · save_person · delete_person · save_tone · delete_tone. 쓰기는 owner_said가 그 대화 사람 말에 있어야 돈다.
  선물·초안은 노바가 아니라 서버 예약(`people/scheduler.py`, 8:55 D-14 AI 한 번 · 9:00 집주인 Android 알림)과 카드 [지금 만들기]·[다시 쓰기]가 만든다(`people/gifts.py`).
  음력 → 양력은 `people/dates.py`(`korean-lunar-calendar`, 인터넷 없음): 윤달 → 평달, 작은달 30 → 29, 2/29 → 평년 2/28.
- **tf 팩**(집주인 지시 LEADER-1478, UX-484): 대상 `tf`(tf 목록 앱 바) · `tf:<인스턴스>`(`tf/node` 앱 바 — 하위 tf 화면도 그 인스턴스 이름), 집주인만.
  새 지시는 이 대화로만 보낸다(옛 `tf/send` 화면·[새 지시 보내기]는 지웠다). 팩 도구는 tf 창구 다섯 + 파일 보내기뿐. 맥락은 루트 인스턴스 목록과 기본 보낼 곳(`nova._tf_context`).
  노바 중 이 팩만 사진·파일을 올린다: 화면 칸 `input.attach`(`cc_view._extra_slots`)·새 대화 `composer.attach` → 엔진 `profile.nova_attach_allowed`가 이 대상만 받고,
  모델에는 경로 대신 file_id를 알린다(`runner._send_scoped`). 노바는 그 file_id를 tf send·answer의 files로만 넘긴다.
- **파일 보내기**(LEADER-1304): 집주인 노바 팩 모두(`NovaPack.share_tools`, 가족 대화는 뺌)에 엔진 MCP `moonlet_share`의 save_file(name, content).
  `ccengine/share_mcp.py` → 훅 `/v1/hook/share` `Engine.share_file`이 글 내용(HTML·SVG·MD·CSV·JSON·TXT, 2MB까지)을 그 대화 outbox에 쓰고 `file` 줄(📎 [받기])을 낸다 —
  그리핀 moonlet-files와 같은 줄. [받기]는 그릴 때마다 집주인 앞으로 새로 서명한 `/api/cc/file` 링크라 대화를 나중에 열어도 되고, HTML은 inline·sandbox로 열린다.
- **집주인 공통 층**(LEADER-949): 노바는 격리라 `~/.claude/CLAUDE.md`를 안 읽는다. 그래서 집주인 지침(말투 등)은 레포 밖 `<worker>/common.md`
  (운영 `~/srv/moonlet/data/cc/worker/common.md`)에 두고, 엔진이 패키지 `common.md` 바로 뒤에 그리핀·노바·tf 모듈 대화 모든 백엔드에 붙인다(`profile.context`).
  없거나 비면 건너뛰고, 매 턴 새로 읽는다. 내용은 레포에 커밋하지 않는다 — 층 순서·위치는 `docs/chat-core.md` "에이전트 프로필".
  막은 것: 파일 읽기·고치기 · 명령 실행 · 세션 열기·보관 · 예약 등록.
- **권한 경계**(엔진이 판정 — 화면만 숨기지 않는다):
  - `_check_harness(h, scope, target)`: 실을 수 있는 도구 = `READ_TOOLS` + (nova면 `NOVA_TOOLS`) + (**nova이고 target이 `profile.NOVA_TF_TARGETS` = `admin.cc`**일 때만 `TF_TOOLS`). 그 밖 노바 팩·tf 모듈 대화가 tf 도구를 실으면 `bad_harness`.
  - 턴(`_read_argv`): 격리 그대로(`--strict-mcp-config`·`--setting-sources ""`·`--restricted`·`--disable-slash-commands`·`--tools`는 읽기 셋 안·`dontAsk`·훅·스킬 없음).
    MCP는 `moonlet_nova` + (tf 도구를 실었을 때만) `moonlet_tf`. env는 tf 도구를 실은 턴에만 `MCP_ENV` 넷(`MOONLET_CC_URL·HOOK_TOKEN·SESSION·TURN`) — 물려받은 `TF_*`·나머지 `MOONLET_CC_*`는 늘 뺀다.
  - `/v1/hook/tf`(`tflink.tool`): 부른 세션이 griffin이거나 (nova, admin.cc)일 때만(`profile.tf_allowed`). 그 밖 소속은 훅 토큰이 있어도 거절.
  - 같은 꼴로 구성 쓰기 `NEWS_TOOLS`는 (nova, `news`)만, 계산 `CALC_TOOLS`는 (nova, `calc`·`calc:<slug>`)만, 주식 `STOCK_TOOLS`는 (nova, `stock`·`stock:<코드>`)만
    (`profile.news_allowed`·`calc_allowed`·`stock_allowed` — 하네스 검사와 훅이 함께 본다).
- 시험: `tests/test_nova.py`(서버·엔진·읽기 도구) · `tests/test_cc_nova_tf.py`(tf 권한 경계·모델·노력·env) · 앱 `NovaTest`(홈 버튼·문양 색·대비·대화 앱 바·모델 칩·[⋮]).

## 요리 (`cooking`, 집주인 지시 LEADER-1343 · 화면 UX-422 안 A)

- '생활' 묶음 역할 권한 메뉴(Captain 자동, 가족은 '역할' 스위치). 전부 SDUI(`ui/screens/cooking.py`), 데이터·AI는 `cooking.py`.
  레시피는 범용 표 `Record` collection `recipe`(새 표 없음). 장보기는 기존 '할 일'(`checklist`)에 줄을 더한다(memo "장보기 · <레시피>", 알림 없음).
- AI는 브리핑과 같은 `news/ai.ClaudeCli`(집주인 구독, 도구 없음). 사진은 도구 대신 stream-json 입력의 그림 조각(`_PhotoClaude`), 큰 사진·HEIC는 `sips`로 줄인다.
  유튜브는 그리핀 스킬 `yt-transcript` 스크립트(`cooking_yt_script`) + `yt-dlp` 제목·설명. 인분·재료 하나 기준 양은 코드 비례, 재료 둘 이상은 AI 한 번.
- 넣기·냉장고 찾기는 서버 스레드(동시 2) + 화면 `refresh`. 서버를 다시 켜면 돌던 정리는 "눌러서 다시". 바꾼 양(저장 전)·냉장고 결과는 서버 메모리.
  냉장고 사진 썸네일은 서명 링크 `GET /api/cooking/photo`. 옛 qol 레시피북(바질페스토)은 집주인이 처음 요리 화면을 열 때 한 번 넣는다.
- 시험: `tests/test_cooking.py`(가짜 AI `cooking_fixtures.FakeAi`) · 진짜 AI는 `-m live tests/test_cooking_live.py`.

## tf 모니터링 (`tf`)

- 이 맥에서 도는 tf(taskforce, `vulpeszerda/taskforce-engine`) 인스턴스의 모듈 상태·티켓을 보고, 루트 tf의 사람 inbox(`@up`)를
  처리한다. 전부 SDUI 화면(`ui/screens/tf.py`): `tf`(루트 목록) → `tf/node`(요약·inbox·모듈·하위 tf·내 지시) → `tf/module` →
  `tf/ticket`(본문·답하기·취소·진행 스레드·로그) · `tf/log` · `tf/access`(집주인). 새 지시는 `tf`·`tf/node` 앱 바 [노바](tf 노바 팩, 집주인만)로 보낸다.
- **tf를 import하지 않는다**(인스턴스마다 버전이 다를 수 있음). `tf.py`가 노드 목록(`~/.config/taskforce/nodes.toml`, 엔진이
  스스로 등록 — tf #78)에 적힌 그 인스턴스의 `cli`를 subprocess로 불러 JSON을 받는다(tf #79): `ticket board|show -- <path> …`,
  답하기·일괄 확인은 `ticket apply`(보류는 코멘트만, 보고 코멘트는 Leader 피드백으로 가는 tf 규칙을 그대로 탐), 처리 명령엔
  `--via=moonlet --user=<이메일>`. 위치 인자는 항상 `--` 뒤에 둬서 '-'로 시작하는 글이 옵션이 되지 않게 한다. 명령은 "대상 → 동작 → 인스턴스" 순서(`ticket …`·`module show|pause|resume …`,
  taskforce-engine#384 — 옛 `human <path> …`·`tickets`·`pause`는 경고를 찍는 별칭이고 2버전 뒤 없어진다).
- **권한은 역할이 아니라 사람마다**: 메뉴 키 `tf`(`catalog.TF_FEATURE`, 관리 묶음)는 집주인이거나 `tf/access`에서 인스턴스를
  하나라도 받은 사람에게만 붙는다(`views.granted_keys`, 저장은 `Record` collection `tf_access`). 받은 인스턴스와 그 하위 노드만
  보이고, 하위 노드(부모 있음)는 보기만 한다. captain이어도 받은 게 없으면 메뉴가 없다.
- 실시간: `TfWatcher`가 살아 있는 노드마다 `taskforce watch`를 띄워 사건을 `tf` · `tf:<노드>` · `tf:<노드>:<티켓>` 주제 갱신으로
  모아 보낸다(1.5초, 그 인스턴스를 볼 수 있는 사람에게만). 끊기면 마지막 seq부터 이어 받는다.
- 모듈 화면 끝남 탭은 `ticket list`(tf #87)로 20건씩 [더 보기] — 화면 params `pages`만큼 처음부터 다시 받는다. 이 명령이 없는 옛 tf는 board의 최근 5건.
- 티켓은 tf #105부터 `title`(한 줄)·`body`(마크다운)·`data`(기계용 JSON). 화면 제목은 title(옛 티켓을 옮기며 생긴 '<종류> 티켓'이면 data에서 찾음), 본문은 body 마크다운 + data 중 링크·번호 같은 것만. 옛 형식으로 옮겨진 본문(`**키**`·`- **키**: 값`)은 data를 한글 항목 이름으로 다시 그린다. **다른 인스턴스 폴더에서 이 맥의 다른 tf 버전 명령을 직접 돌리지 말 것** — 그 버전이 DB를 옮겨 버려 인스턴스 엔진이 못 읽는다(2026-10-28 실제 사고).
- 티켓 본문·결과·스레드는 마크다운이라 `ui/markdown.py`가 SDUI 블록(제목·들여쓴 목록·인용·코드·표)으로 풀어 그린다(앱에 마크다운 렌더러 없음, 글자 꾸밈 기호는 걷어 냄). 글 안의 링크는 그 블록 아래 링크 버튼(open_url)으로 붙인다(GitHub PR·issue는 짧은 이름).
- SDUI 액션은 스레드풀에서 돈다(`routers/ui.py`) — tf 명령처럼 오래 걸리는 처리가 웹소켓 루프를 막지 않게.
- 테스트는 가짜 taskforce(`tests/test_tf.py`)로. 다른 테스트 fixture는 실제 노드 목록·watch를 쓰지 않게 막아 둔다.

## 미디어 스튜디오 (설계 AR-18·AR-19, 집주인 승인 UP-100)

- AI 이미지(2단계부터 영상·쇼츠)를 이 맥의 생성 도구 CLI(`image-gen`, `shorts-factory`)로 만든다. **도구를 import하지 않는다** —
  계약 `moonlet-media/1`(`docs/media-tool-contract.md`)대로 `tools.py`가 subprocess로 부른다. 도구 위치는 `studio_tools` 기본값.
  `capabilities`가 실패하거나 계약 버전이 다르면 그 도구는 쓰지 않는다(1분 캐시).
- 화면(`ui/screens/studio.py`)은 두 메뉴가 같은 함수를 쓴다: 홈 → `image`(폼, 입력은 `Record` `studio_draft`) → `image/confirm`
  (translate·dry-run) → `set` → `item` · `history`. 영상·쇼츠·캐릭터는 홈의 "준비 중" 줄만(2·3단계 route는 등록하지 않음).
  폰 하단 막대는 [홈 · 그리핀 · TF · 미디어 스튜디오 · 전체](UP-101·LEADER-455·LEADER-463, `catalog` pin). crew 역할엔 `DEFAULT_ADDITIONS`로 한 번만 붙인다(UP-85).
- 트랙은 메뉴 키가 정한다(`tools.track_of`): `studio` → `sfw`(가족), `studio.private` → `nsfw`(집주인만). 앱이 보낸 트랙 값은 받지 않는다.
- 누가 볼 수 있나는 Moonlet DB `studio_sets`(소유자·공유·트랙)가 정한다. 그림의 사실(프롬프트·seed·숨김·삭제)은 도구가 정본.
  앱 밖(Claude 세션)·옛 기록은 `StudioWatcher`의 맞추기가 **집주인 소유·nsfw·'앱 밖'**으로 들인다(UP-87, 서버 켤 때와 `reset` 때).
- 실시간: 도구마다 `watch`(seq는 `Record` `studio_watch`) → 주제 `studio`·`studio.private`·`studio:set:<번호>`·`studio:pod:<도구>`.
  주제·링크에 세트 폴더 이름(프롬프트 조각)을 쓰지 않는다. 비공개 갱신은 집주인 기기에만.
- 완료 푸시: 앱에서 낸 작업(`show`의 `requested_by: moonlet:<사람>`)이 끝나면 낸 사람의 안드로이드에만 범용 알림 `type=notice`
  (title·body·menu·route·params·tag). nsfw는 "비공개 작업 완료"만, 실패는 푸시 안 함. 보낸 작업은 `Record` `studio_notified`.
- GPU 디스패처 멈춤(`gpu_watch.py`, DV-1843): 서버가 1분마다 `~/.local/share/media-gpu/dispatcher.json`의 heartbeat만 보고, 5분 넘게 멈추면
  집주인에게만 앱 알림 한 번, 풀리면 한 번. 알린 사건은 `releases_dir` 옆 `gpu-watch.json`.
- 파일: `GET /api/studio/file`(서명 링크, sfw 2시간·nsfw 10분, URL에 경로 없음, 받을 때 권한·숨김 다시 확인, nsfw는 `no-store`).
- 시험은 가짜 도구(`tests/fake_media_tool.py`, `tests/test_tools.py`). `tests/conftest.py`가 다른 시험이 진짜 도구를 부르지 않게 막는다.

## 이용 기록 (설계 AR-17)

- 어느 화면·기능을 언제 썼는지, 어디서 오류가 났는지를 **우리 서버의 `usage_events` 표에만** 남긴다(바깥 분석 서비스 없음).
  이벤트 6개: 서버가 남기는 `request`(모든 HTTP 요청) · `screen`·`action`(SDUI) + 앱이 보내는 `app_start`·`screen_time`·`client_error`.
- 서버(`usage.py`): `UsageMiddleware`가 요청이 끝난 뒤 경로 **틀**(`scope["route"].path`)·메서드·상태·ms를 남긴다. 라우트가 없으면
  `(없는 주소)`. `/health`·`/agent/`·`/download/`·`/api/usage/events`는 빼고, `routers/ui.py`가 `request.state.usage`를 정한 요청은
  `screen`·`action` 한 줄로 바뀐다(새 SDUI 화면에 기록 코드를 더할 필요 없음). `UsageRecorder`가 버퍼(최대 5000)에 모아 10초마다 한 번에 쓴다.
- 앱 → `POST /api/usage/events`(로그인 필요, 100개까지, 204). 앱 이벤트 3개만 받고 모르는 이름·형식이 틀린 이벤트는 조용히 버린다.
  기기·버전은 헤더 `X-Moonlet-Client: <platform>/<versionCode>/<deviceId>`. 같은 기기 1분 1000개 넘으면 버린다.
- **개인정보**: 사람 ID(숫자)·기기·경로 틀·route·동작 이름·상태·ms·예외 클래스 이름만. 실제 경로·쿼리·SDUI params·입력한 글·
  메시지·예외 메시지·IP는 남기지 않는다. 글자 칸은 `[A-Za-z0-9._/:{}-]` 64자까지만 받는다. `/privacy` 문구에 적혀 있다.
- 요약·정리(`usage_rollup.py`): `UsageRollup`이 lifespan에서 돌며 기동 5분 뒤부터 한 시간마다 빠진 날의 `daily/<날>.md·json`을
  만들고(하루 = 한국 시간), `latest.md`(최근 7일 + 그 앞 7일 대비, 80줄 안, "눈여겨볼 것" 최대 5줄)를 다시 쓰고, 30일 지난 원본을 지운다.
  `latest.md`의 `## 쓰는 모양`(집주인 지시 LEADER-1012)은 오류가 아니라 쓰는 모양 신호 넷을 신호마다 3줄까지 싣는다 — 안 쓰는 기능(지난 28일엔
  썼는데 7일 0회, 28일 내내 0회 메뉴) · 못 끝낸 흐름(`FLOWS` 화면을 열고 끝 동작 없이 떠남, 실패 뒤 10분 안에 성공 못 함) ·
  반복(같은 동작 30초 간격 안으로 3번 이상) · 오가기(A → B → A, B에 10초 안). Leader는 이 단락으로 /UX 점검할 화면을 고른다.
  위치는 `releases_dir`의 부모 아래 `usage/`(운영 `~/srv/moonlet/data/usage/`, 설정 추가 없음). moonlet tf 모듈은 `latest.md`만 읽는다.
  손으로: `uv run python -m moonlet_server.usage_cli summary [--date 2026-10-30]`.
  방문 수(`Period.visits`)는 서버 화면 열기(`screen`, detail 없음·`native`)와 앱 머문 시간(`screen_time`, 연 시각 = 떠난 시각 - 머문 시간)을 함께 모아
  같은 사람·같은 화면 10분 안 다시 열기를 한 번으로 센다 — 옛 앱·새 앱, SDUI·네이티브 화면이 같은 방식이 된다. `screen` 중 재료 받기(detail `state`·`git`)는 방문이 아니다(DV-1597).
- 시험: `tests/test_usage.py`(버퍼는 `app.state.usage.flush()`로 바로 비운다) · `tests/test_usage_rollup.py`(`run_once(day)`를 직접 부른다).

## 인앱 업데이트 (Android)

- `scripts/release-android.sh <versionName> "노트"` → versionCode+1, 전용 키 서명 릴리스 빌드, `release_cli`로 서버 게시
  (`~/srv/moonlet/data/releases/android/<code>.apk` + `latest.json`), Captain 토큰으로 `/api/app/android/announce` 호출(전 기기 알림).
  게시 성공 시 `client/apps/android/version.properties`가 올라가니 **커밋할 것**.
- 서버 게시 뒤 **같은 APK를 Firebase App Distribution에도 자동 업로드**한다. 서버는 맥미니에서 Cloudflare 터널을 거쳐
  나가 느리지만(2026-11-05 측정: 초당 약 127KB, 30MB APK에 4분쯤) Firebase는 구글 서버라 빠르다.
  `~/srv/moonlet/secrets/firebase-service-account.json`(서버가 FCM 푸시에도 쓰는 서비스 계정) 필요 — 없으면 경고만 내고 건너뛴다.
  테스터는 지금 `teksu.lee@gmail.com` 한 명 고정. 끄려면 `--no-firebase`. 이 단계가 실패해도 서버 게시·`version.properties`
  갱신은 그대로 되고, 다시 올리는 명령을 출력한다.
- 앱: `UpdateManager`(core) → `PackageInstallerUpdater`(android): 다운로드(로그인 토큰) → SHA-256 검증 → PackageInstaller 세션.
  `REQUEST_INSTALL_PACKAGES` + `UPDATE_PACKAGES_WITHOUT_USER_ACTION` 선언 필수(후자 빠지면 매번 확인 창).
  Moonlet이 한 번 설치한 뒤로는 Android 확인 창 없이 설치되지만 Play Protect "검사 권장" 창은 새 APK마다 뜰 수 있다.
- 첫 설치 통로: Firebase App Distribution(테스터 이메일 초대 → App Tester 앱). 휴대폰 Chrome은 이 도메인의 APK 다운로드를
  막는 경우가 있었다.

## 데스크톱 배포 (Windows · macOS)

- `scripts/release-desktop.sh "노트" [--only mac|windows]` → **Mac·Windows는 버전을 따로 센다**(LEADER-551):
  macOS는 `client/apps/desktop/version.properties`, Windows는 `version-windows.properties`의 versionCode+1·versionName 마지막 자리+1.
  **Windows MSI는 GitHub Actions**(`.github/workflows/windows-desktop.yml`, windows-latest·Temurin 21 — MSI는 Windows에서만 빌드
  가능)에서, **macOS DMG는 이 맥**에서 빌드 → 스크립트가 Actions 실행을 기다려 MSI를 받아 → `release_cli windows|desktop`으로 서버
  게시(`~/srv/moonlet/data/releases/{windows,desktop}/<code>.msi|.dmg`) → 데스크톱 기기에 알림 한 번. 한쪽 빌드가 실패해도 다른 쪽은
  게시하고 그쪽 버전 파일만 올린다(종료 4). Actions는 origin/main을 빌드하므로 **메인 체크아웃이 origin/main과 같아야** 실행된다.
  versionName은 MSI/DMG 규칙상 1.x 이상. 게시 후 버전 파일은 PR로.
- MSI는 Actions artifact가 아니라 **draft 릴리스 자산**(태그 `msi-<run id>`, git 태그 없음)으로 넘긴다. artifact 저장 한도는
  작고, 지워도 GitHub가 6~12시간마다만 다시 계산해 그동안 빌드가 막혔다(DV-473·514). 스크립트가 받은 뒤 `msi-*` draft를 지운다.
- 릴리스 플랫폼 키: `windows`(MSI), `desktop`(macOS DMG — 먼저 생겨서 이 이름). 기기 플랫폼은 둘 다 `desktop`이라 알림은
  `DEVICE_PLATFORMS`로 desktop 기기에 가고, 각 앱은 자기 OS 키로 최신본을 확인한다.
- 첫 설치(로그인 없는 공개 최신본): **`https://moonlet.stella-forge.com/download/windows`**, macOS는 `/download/desktop`.
  서명을 안 해서 Windows는 SmartScreen "추가 정보 → 실행", macOS는 Finder 우클릭 → 열기가 처음 한 번 필요하다.
- Windows 설치: 사용자 단위 MSI(`perUserInstall`, `%LOCALAPPDATA%`)라 관리자 권한이 필요 없고, 고정 `upgradeUuid`로 새 MSI가
  이전 버전을 교체한다(**upgradeUuid를 바꾸면 업그레이드가 끊김**). 시작 메뉴·바탕화면 바로가기 생성.
- 자체 업데이트(`apps/desktop/.../DesktopUpdater.kt`): 패키지 앱(`jpackage.app-path`가 있을 때)만 켜진다. 배너 → 설치 파일 다운로드
  (로그인 토큰, SHA-256 검증) → 앱 종료를 기다리는 설치 스크립트 → Windows는 `msiexec /i … /passive` 후 `Moonlet.exe` 재실행
  (`%LOCALAPPDATA%\Moonlet\updates\install.cmd`, 로그 `msiexec.log`), macOS는 DMG의 `.app`을 `ditto`로 교체(실패 시 롤백) 후
  재실행(`~/Library/Caches/Moonlet/updates`).
- **업데이트 서명**(issue #826): 해시는 같은 서버가 주므로 그것만으로는 서버·`releases/`가 뚫렸을 때 막지 못한다. 그래서
  `release_cli`가 desktop·windows 게시 때 Ed25519 비밀 키로 `moonlet-update/v1\n<플랫폼>\n<versionCode>\n<sha256>`에 서명해
  `latest.json`의 `signature`에 넣고, 앱은 `DesktopUpdater.kt`의 `UPDATE_PUBLIC_KEY`로 서명이 맞고 versionCode가 지금보다 높을 때만
  받는다(아니면 `InstallResult.Failed`). Android는 OS가 서명 키를 확인하므로 서명하지 않는다.
  - 비밀 키: 맥 비밀 저장소 `MOONLET_UPDATE_SIGNING_KEY`(UP-214·219). 서버 프로세스·`server.env`·`releases/`에는 없다.
    처음 한 번 `uv run python -m moonlet_server.release_signing keygen`(공개 키만 찍힘, 이미 있으면 거절) → 찍힌 값을 `UPDATE_PUBLIC_KEY`에.
  - `release-desktop.sh`는 빌드 전에 `release_signing check <DesktopUpdater.kt>`로 저장소 키가 앱 공개 키와 짝인지 보고, 아니면 멈춘다.
  - 전환: 옛 앱은 `signature`를 모르는 칸으로 무시하고 해시만 봐서 그대로 새 앱으로 업데이트된다. 서명을 넣는 앱이 나가는 첫 배포부터
    모든 데스크톱 게시가 서명되므로 "서명 없는 게시본 + 새 앱" 기간은 없다. 공개 키 없이(빈 값) 나간 앱은 모든 업데이트를 거절하니,
    키를 만들고 공개 키를 넣기 전에는 데스크톱을 배포하지 않는다(`check`가 막는다).
  - **키를 잃거나 바꾸면** 깔린 앱은 자동 업데이트를 못 받는다(다시 받기: `/download/windows`·`/download/desktop`). 바꿀 때는
    새 공개 키를 넣은 앱을 옛 키로 서명해 먼저 내고, 그다음부터 새 키로 서명한다.
- 앱의 API 주소·versionCode는 JVM 옵션으로 박힌다(`moonlet.apiBaseUrl.desktop`, `-Dmoonlet.versionCode`). Desktop OAuth 값은
  로컬은 `client/local.properties`, Actions는 저장소 시크릿 `MOONLET_DESKTOP_CLIENT_ID/SECRET`. 이 맥은 Homebrew JDK뿐이라
  `compose.desktop.packaging.checkJdkVendor=false`.
- 업데이트 알림(`/api/app/<platform>/announce`)은 그 플랫폼 기기에만 간다(`Messenger.send(platforms=…)`).

## 실행 · 검증 명령

```bash
# 서버
cd server && uv run pytest                      # 전부 통과 상태 유지(나란히 -n auto, live 뺌 · 하나만 볼 땐 -n 0 · live는 -m live)
uv run python -m moonlet_server.vpn_cli add tokyo-1 --name 도쿄 --country JP   # VPN 노드 등록(토큰 1회 표시) · list/disable/remove/rotate-token
git -C ~/srv/moonlet/app pull --ff-only          # 운영 반영 1) 배포 클론을 origin/main으로(아래 "운영 환경")
launchctl kickstart -k gui/$(id -u)/com.stellaforge.moonlet.server   # 2) 재시작(운영은 launchd 상시 실행)
curl http://127.0.0.1:8790/health                # 3) {"status":"ok"} 확인
tail -f ~/Library/Logs/moonlet-server.log

# 클라이언트 (client/)  — 셸 JAVA_HOME이 깨져 있을 수 있으니 명시
export JAVA_HOME=/opt/homebrew/opt/openjdk@21/libexec/openjdk.jdk/Contents/Home
./gradlew :shared:core:jvmTest                  # 링버퍼·중복제거·파일 저장 테스트
./gradlew :apps:android:assembleProductionDebug :apps:android:assembleProductionRelease
./gradlew :apps:android:assembleAlphaDebug       # 별도 설치: com.stellaforge.moonlet.alpha, Moonlet Alpha
./gradlew :apps:desktop:run
./gradlew :apps:web:wasmJsBrowserDevelopmentRun # http://localhost:8080 (CORS 허용 origin)
./gradlew :shared:ui:compileKotlinIosSimulatorArm64   # Xcode 없이 가능한 iOS 확인은 여기까지
```

- Android는 `production`·`alpha` flavor를 쓴다. 알파는 정식 앱과 별도 패키지·데이터로 설치되며 정식 APK 인앱 업데이트를 받지 않는다.
  알파 Google 로그인에는 Google Cloud에 알파 패키지와 디버그 인증서 SHA-1을 등록해야 한다. 푸시도 시험하려면 Firebase에 별도 Android 앱을
  등록하고 `client/apps/android/src/alpha/google-services.json`에 설정을 둔다. 설정이 없으면 알파는 FCM 등록 없이 실행된다.

- 에뮬레이터: AVD `moonlet_pixel`(Play 포함 이미지). 운영 서버는 개발용 로그인이 꺼져 있으므로 에뮬레이터 테스트는
  **별도 서버 인스턴스**로 한다: `MOONLET_DEV_AUTH=true MOONLET_GOOGLE_CLIENT_IDS= MOONLET_JWT_SECRET=dev-only-local-0123456789abcdef0123 MOONLET_DATABASE_URL=sqlite:////tmp/x/test.db
  MOONLET_RELEASES_DIR=/tmp/x/releases uv run uvicorn moonlet_server.main:app --port 8791` +
  (`server/.env`가 운영 설정이라 Google 클라이언트 ID를 비우고 서명 키를 따로 줘야 한다. 개발용 로그인이 켜진 채 운영 Google ID가 보이면
  서버가 시작을 거부하고, 운영 서명 키를 쓰면 이 서버가 만든 토큰이 운영에서도 통한다 — issue #818) +
  APK는 `-Pmoonlet.apiBaseUrl.android=http://10.0.2.2:8791 -Pmoonlet.lanApiBaseUrl= -Pmoonlet.tailnetApiBaseUrl=`(LAN·Tailscale 주소를 꺼야 운영으로 새지 않음, 필요하면 `-Pmoonlet.versionCode=N`).
  **운영 서버에서 `MOONLET_DEV_AUTH`를 켜지 말 것**(공개 주소라 이메일만으로 집주인 로그인 가능해짐).
- **실제 에뮬레이터 화면 찍기**: `scripts/android-shot.sh [--ime] [--dark] [--no-build] <출력 폴더> <이름>=<화면>[@<누를 것>,…] …`
  (예: `scripts/android-shot.sh --ime /tmp/shot cc-chat='admin.cc/session?s=3' cc-filter='admin.cc/repo?r=1@찾기'`).
  위 시험 서버(개발용 로그인, 그리핀은 가짜 세션 엔진 `server/tests/cc_fixtures.py` — `scripts/android-shot-server.py`)·디버그 APK·
  창 없는 에뮬레이터(`moonlet_pixel`, `-read-only`, 포트 5584)를 스스로 띄우고, 로그인 → `moonlet://<화면>` → 누르기 → (첫 입력칸을 눌러 키보드 열기)
  → `<출력>/<이름>.png`(1080×2400)를 찍고 다 끈다. 처음 빌드 포함 5분 안팎.
  **레이아웃·키보드·여백(inset)을 바꾸는 PR은 이 스크립트로 바뀐 화면을 키보드를 연 채 찍어 PR에 싣는다.** JVM 그림(`scripts/ui-snapshot.sh`)은
  키보드 높이를 흉내 낼 뿐이라 실제와 다를 수 있다(LEADER-589: 키보드 여백이 두 번 들어간 버그를 JVM 시험이 못 잡음).
- VPN 로컬 검증: `ops/vpn-node/Dockerfile`로 노드 컨테이너(Colima VM에 커널 WireGuard 있음, `ENDPOINT_HOST=10.0.2.2`,
  `MOONLET_URL=http://host.docker.internal:8791`, http라 `MOONLET_ALLOW_HTTP=1`). **Colima는 UDP 포트를 호스트로 넘기지 않으므로** 에뮬레이터 테스트에는
  호스트 UDP 51820 ↔ TCP ↔ 컨테이너 UDP 중계가 필요했다(2026-10 검증: 핸드셰이크·NAT·7시간 상주·알림 끊기 확인).

## 운영 환경

- API: `https://moonlet.stella-forge.com` → Cloudflare Tunnel(로컬 config `~/.cloudflared/config.yaml`, 터널
  `13035421-…`) → `127.0.0.1:8790`. 이 터널은 st/daehan/ssh/games와 공유하므로 재시작 시 함께 잠깐 끊긴다.
- 집 Wi-Fi 경로(AR-36): `https://lan.moonlet.stella-forge.com:8443` → Caddy(launchd `com.stellaforge.moonlet.lanproxy`,
  설정 `ops/caddy/`, 실행 파일·인증서 `~/srv/moonlet/caddy/`) → `127.0.0.1:8790`. Cloudflare DNS의 A 기록(DNS only)이
  맥미니 Wi-Fi 사설 IP를 가리키고, 인증서는 Let's Encrypt DNS-01(토큰 `~/srv/moonlet/secrets/cloudflare-dns.token`).
  맥미니는 공유기 두 곳에 함께 붙어 있어 LAN 후보가 둘이다(LEADER-592): `lan.`(유선 192.168.0.3) · `lan-a.`(Wi-Fi 172.30.1.58),
  목록은 `client/gradle.properties`의 `moonlet.lanApiBaseUrl`(쉼표). 앱(Android·데스크톱)은 후보들의 `/health`를 함께 확인해
  1.5초 안에 먼저 ok인 쪽을, 모두 아니면 공개 주소를 쓴다(`ServerRoute`). `net_route` target은 후보의 호스트 첫 이름(`lan`·`lan-a`).
  Caddy를 끄거나 A 기록을 지워도 앱은 공개 주소로 돌아갈 뿐이다.
- Tailscale 경로(LEADER-613): `https://ts.moonlet.stella-forge.com:8443` → 같은 Caddy. A 기록(DNS only)이 맥미니 tailnet IP
  `100.97.142.127`을 가리킨다. 목록은 `client/gradle.properties`의 `moonlet.tailnetApiBaseUrl`. 앱은 LAN 후보와 함께 확인하되
  LAN이 모두 안 닿을 때만 쓴다(순서 LAN → Tailscale → 공개, net_route target `ts`). 휴대폰 Tailscale이 꺼져 있으면 공개 주소에 남는다.
  서브넷 라우팅(`192.168.0.0/24` 광고)은 쓰지 않는다 — 바깥 Wi-Fi도 `192.168.0.x`가 흔해 경로가 충돌한다.
- 서버 프로세스: launchd `com.stellaforge.moonlet.server`(KeepAlive, 사본 `ops/com.stellaforge.moonlet.server.plist`).
  **배포 클론** `~/srv/moonlet/app/server`에서 돈다. 이 클론은 `origin/main`만 따라가며 `pull --ff-only` 말고는 손대지 않는다
  (브랜치 전환·커밋·직접 수정 금지). 개발 체크아웃은 운영과 분리돼 있다.
- 운영 반영: 머지 → `git -C ~/srv/moonlet/app pull --ff-only` → `launchctl kickstart -k …` → `curl http://127.0.0.1:8790/health`.
- 설정: `~/srv/moonlet/server.env`(git 밖, 예시는 `server/.env.example`). 개발 체크아웃과 배포 클론의 `server/.env`는 둘 다
  이 파일로의 symlink다.
- 운영 데이터: `~/srv/moonlet/data/`(DB·releases). `server.env`의 `MOONLET_DATABASE_URL`·`MOONLET_RELEASES_DIR`로 지정한다 —
  설정이 없을 때의 기본값 `server/data/`는 운영에서 쓰지 않는다.
- Google Cloud/Firebase 프로젝트 `moonlet-909ac`. OAuth 클라이언트: Web(웹·Android 서버 검증 aud 겸용), Android(debug SHA-1
  `D1:EC:…`, release SHA-1 `74:B8:…` 각각), iOS, Desktop. 서버 허용 aud = Web·iOS·Desktop 클라이언트 ID.
- Android 서명: `.secrets/moonlet-release.jks`(SHA-256 `1B:34:0A:…:DD:7E`). Android Developer Console 계정 **Moonlet**
  (개인·제한 배포, 기기 20대)에 이 키로 `com.stellaforge.moonlet` 등록. **배포 APK는 반드시 이 키로 서명**(다르면 업데이트 불가).
  Play Console(vulpeszerda)은 조직 인증 미완료로 제한된 계정이라 쓰지 않는다.
- Firebase Messaging 26: `getToken()/onNewToken` 대신 `register()`/`onRegistered()`, 매니페스트에
  `firebase_messaging_installation_id_enabled=true` 필요.

## 버전 (2026-10 기준, 최신 안정판으로 맞춰 둠)

Kotlin 2.4.21 · Compose Multiplatform 1.12.1(material3 1.9.0) · AGP 9.4.1(빌트인 Kotlin, KMP 모듈은
`com.android.kotlin.multiplatform.library`) · Gradle 9.8.1 · compileSdk 37 / targetSdk 36 / minSdk 26 · Ktor 3.6 ·
Firebase BoM 35.0.1 · JDK 21(brew openjdk@21).

## 컨벤션

- 코드 주석·사용자 문구는 한국어, 식별자는 영어. 주석은 "왜"를 짧게.
- 커밋 메시지 한국어, 기능 단위. 비밀값(`.secrets/`, `server/.env`, `client/local.properties`)은 절대 커밋하지 않는다 —
  커밋 전 `git diff --cached | grep -E "GOCSPX|private_key|storePassword"`로 확인.
- 아이콘은 라이브러리 없이 `MoonletIcons`(Material path)로 추가. SDUI 화면용 아이콘은 서버 `ui/icons.py`에.

## 남은 일

- iOS: Xcode 설치 후 빌드 확인, APNs 키 등록 후 FCM 연결(Apple Developer 계정 필요).
- 기기 인증: Developer Console Devices에서 기기별 초대 링크 → 기기에서 받은 코드 입력(한국은 2027 단속 전까지 선택).
- VPN: 해외 VPS 노드 실제 구축(`vpn_cli add` → `install.sh`, 클라우드 방화벽에서 UDP 51820), iOS Packet Tunnel.
- 웹 푸시(FCM Web), DB 마이그레이션(Alembic).
