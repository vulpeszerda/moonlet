# Moonlet

집(행성) 주위를 도는 작은 달들, 가족을 위한 개인 앱.
Google 계정 + 집주인 초대로만 들어올 수 있고, 역할에 따라 보이는 메뉴가 달라진다.

```
moonlet/
├── server/                 Python FastAPI + SQLite (맥에서 실행, Cloudflare Tunnel로 노출)
└── client/                 Kotlin Multiplatform (Gradle 루트)
    ├── shared/core/        모델 · API 클라이언트 · 인증/세션 · 리포지토리 (UI 없음)
    ├── shared/ui/          Compose Multiplatform 화면 · 테마 · 앱 진입 컴포저블
    └── apps/               플랫폼별 얇은 진입점
        ├── android/        Android 앱 (Credential Manager Google 로그인)
        ├── ios/            iOS 앱 (XcodeGen 정의, MoonletKit 프레임워크 링크)
        ├── desktop/        macOS/Windows/Linux 데스크톱 (Compose Desktop)
        └── web/            브라우저 (Compose for Web, Kotlin/Wasm)
```

## 설계

- **플랫폼 경계는 `PlatformServices` 하나**: 각 앱은 API 주소, `GoogleSignInProvider`, `DedupStore`,
  `PushTokenSource`, `SessionStore`만 채워서 `MoonletCore`를 만들고 `MoonletApp(core)`를 띄운다. 공통 코드는 플랫폼을 모른다.
- **권한 = 메뉴**: 서버 `catalog.py`의 기능 키 하나가 메뉴 하나다. 클라이언트는 `/api/me`가 준 메뉴만 그리고,
  전용 화면이 없는 키는 서버 정의 화면으로 그린다. 서버도 API마다 권한을 다시 확인한다.
- **역할**: `captain`(전체 권한, 수정 불가) · `crew` · `visitor` + 앱에서 만드는 사용자 정의 역할.
  집주인(`MOONLET_OWNER_EMAIL`)은 항상 captain이며 강등·비활성화·삭제할 수 없다.
- **초대**: 관리자가 이메일+역할을 등록 → 그 Google 계정으로 로그인하면 활성화. 목록에 없는 계정은 로그인 불가.
- **화면 크기 대응**: 840dp 이상은 고정 사이드바(데스크톱·웹·태블릿), 그보다 좁으면 서랍 메뉴(폰).

## 서버 정의 화면 (앱 배포 없이 UI 바꾸기)

홈·체크리스트처럼 전용 네이티브 화면이 없는 메뉴는 서버가 JSON 노드 트리로 내려주고, 앱이 Compose로 그린다.
서버 코드만 고치고 재시작하면 Android·iOS·데스크톱·웹 화면이 동시에 바뀐다.

```python
# server/moonlet_server/ui/screens/example.py  (screens/__init__.py에 import 추가)
from ..nodes import button, call, screen, text, text_field, toast
from ..registry import UiContext, ui_action, ui_screen

@ui_screen("example")                    # 메뉴 키 = catalog.py의 기능 키
def example(ctx: UiContext) -> dict:
    return screen("인사", text_field("name", label="이름"), button("보내기", call("hello")))

@ui_action("example", "hello")
def hello(ctx: UiContext):
    return [toast(f"안녕하세요 {ctx.text('name')}님")]
```

```bash
git -C ~/srv/moonlet/app pull --ff-only                               # 머지된 main을 배포 클론에
launchctl kickstart -k gui/$(id -u)/com.stellaforge.moonlet.server   # 반영 — 앱은 다시 열거나 새로고침하면 끝
```

- 쓸 수 있는 노드·명령은 `server/moonlet_server/ui/nodes.py`, 실제 예시는 `ui/screens/checklist.py`·`home.py`.
- 데이터는 범용 저장소 `ui/store.py`(collection + JSON)에 두면 테이블 추가 없이 기능을 붙일 수 있다.
- 액션에서 `ctx.invalidate()`를 부르면 그 화면을 열어 둔 다른 기기들도 웹소켓 알림으로 바로 갱신된다.
- 렌더러에 없는 새 노드 타입이 필요할 때만 앱 배포가 필요하다(구버전 앱은 `fallback` 노드로 대신 그린다).

## 통신 채널 (웹소켓 + FCM)

```
서버 Messenger.send ─┬─ 기기가 웹소켓 연결됨 ─ /ws로 전송 ─ ack 3초 안에 옴 ─ 끝 (ws, acked)
                     │                                    └ ack 없음 ─────┐
                     └─ 연결 없음 ───────────────────────────────────────┴─ FCM data 메시지 (fcm)
                                                                          └ 토큰도 없음 → pending
앱 (웹소켓·FCM 공통 입구 MessageCenter) ─ 링버퍼(디스크)로 중복 제거 ─ 새 메시지만 화면/알림
```

- **상시 연결**: 로그인 상태면 `RealtimeClient`가 앱 프로세스 내내 `/ws`에 붙어 있다. 끊기면 지수 백오프(최대 30초)로
  재연결하고, 앱이 포그라운드로 오면 즉시 재시도한다. 20초 핑 / 45초 무응답이면 재연결.
- **ack**: 웹소켓은 `{"type":"ack"}` 프레임, FCM으로 받은 건 `POST /api/messages/ack`. ack 전까지는 pending이며
  다음 웹소켓 연결 때 서버가 재전송한다(최근 7일).
- **중복 제거**: 같은 메시지가 웹소켓과 FCM으로 둘 다 올 수 있다(ack 지연 폴백). 앱은 최근 512개 메시지 ID를
  링버퍼로 기억하고 파일(Android `files/messaging/dedup.ring`, iOS·데스크톱 Application Support, 웹 localStorage)에
  원자적으로 저장해 프로세스가 죽었다 살아나도 중복을 걸러낸다.
- **플랫폼별 푸시**: Android = FCM(data-only, 앱이 꺼져 있어도 수신). iOS = APNs 키 등록 전까지 웹소켓만.
  데스크톱·웹 = 웹소켓만(켜져 있는 동안) + 재연결 시 pending 재전송.

## 해외 경유 VPN

Hotspot Shield처럼 위치를 골라 원탭으로 연결하는 VPN을 직접 운영한다. WireGuard 기반이며 Android만 지원한다.

```
앱(Android) ─ WireGuard UDP ─▶ 해외 VPS 노드(wg0 + NAT) ─▶ 인터넷
     │                              ▲
     └─ HTTPS: 공개키 등록 ─▶ Moonlet 서버 ◀─ HTTPS 5초 폴링: peer 목록 ─ 노드 에이전트
```

- **키**: 기기와 노드 모두 개인키를 스스로 만들고 공개키만 서버에 올린다.
- **권한**: `vpn` 메뉴 권한이 있는 활성 구성원 기기만 노드에 등록된다. 권한을 빼면 5초 안에 노드에서 빠지고 앱도 터널을 내린다.
- **누출 방지**: 모든 IPv4·IPv6가 터널로 가고 터널 밖 통신은 막힌다(Moonlet 앱 자신의 서버 통신만 예외).
  Android 설정 → VPN → Moonlet에서 '항상 켜기'와 'VPN 없는 연결 차단'을 켜면 재부팅 후에도 자동 연결된다.
- **상주**: 연결된 동안 포그라운드 서비스가 상단 알림(위치·사용량·연결 끊기)으로 떠 있다.

### 노드 추가

```bash
# 1) Moonlet 서버(맥)에서 노드 등록 → 토큰이 한 번만 출력된다
cd server && uv run python -m moonlet_server.vpn_cli add tokyo-1 --name 도쿄 --country JP

# 2) 해외 VPS(Ubuntu 22.04+/Debian 12+)에 ops/vpn-node/를 복사하고 root로 실행 → 토큰을 물으면 붙여 넣는다
#    (토큰을 명령줄에 쓰면 셸 기록에 남는다. 파일로 줄 때는 NODE_TOKEN_FILE=<파일>)
MOONLET_URL=https://moonlet.stella-forge.com ./install.sh
#    클라우드 방화벽(보안 그룹)에서 UDP 51820 인바운드 허용

# 3) 확인
uv run python -m moonlet_server.vpn_cli list     # 온라인이면 앱 위치 목록에 바로 나온다
```

노드는 기기 트래픽을 인터넷으로만 내보낸다. 터널에서 노드 자신(sshd 등)과 내부망·클라우드 메타데이터
(`169.254.0.0/16`·`10/8`·`172.16/12`·`192.168/16`·`100.64/10`·`fe80::/10`·`fc00::/7`)로 가는 것은 막는다(#833).
설치 스크립트는 `MOONLET_URL`(https만)·`WG_PORT`(숫자)·`ENDPOINT_HOST`(영문·숫자·`.:-`)를 검사하고,
에이전트는 http 서버 주소면 멈춘다(로컬 Docker 검증만 `MOONLET_ALLOW_HTTP=1`).

### 이미 돌고 있는 노드에 새 보안 규칙 적용 (집주인 승인 뒤)

1. 새 `ops/vpn-node/`를 노드에 복사한다.
2. root로 처음 설치 때와 같은 값으로 다시 실행한다: `MOONLET_URL=… [WG_PORT=…] [ENDPOINT_HOST=…] ./install.sh`.
   토큰을 물으면 엔터만 누른다 — 이미 설치된 `/etc/moonlet-vpn/agent.env`의 토큰을 그대로 쓴다. 노드 키도 그대로다.
3. 스크립트가 `wg-quick@wg0`를 다시 띄우므로 붙어 있던 기기 연결이 몇 초 끊기고, 에이전트가 5초 안에 peer를 다시 채운다.
4. 확인: `iptables -S FORWARD | head`에 `-i wg0 -d 169.254.0.0/16 -j DROP`이 `-i wg0 -j ACCEPT`보다 위에 있고,
   `vpn_cli list`가 온라인이며, 기기에서 일반 웹은 되고 `curl -m 5 http://169.254.169.254/`는 실패한다.

## Claude Code 재로그인

맥의 Claude Code 로그인이 만료되면 앱의 **관리 → Claude**에서 다시 로그인한다(집주인 계정 전용).
"Claude 로그인 시작" → 열린 승인 페이지에서 허용 → 화면에 나온 코드를 붙여 "코드 보내기". 서버가 맥에서
`claude auth login`을 대신 띄우고 코드를 넣어 주며, 끝나면 `claude auth status`로 확인한다.

## 데스크톱 앱 (Windows · macOS)

- 설치: Windows는 https://moonlet.stella-forge.com/download/windows (MSI, 관리자 권한 불필요),
  macOS는 https://moonlet.stella-forge.com/download/desktop (DMG). 서명이 없어 처음 한 번 SmartScreen "추가 정보 → 실행" /
  macOS 우클릭 → 열기가 필요하다.
- 배포: `scripts/release-desktop.sh "변경 내용"` — Windows MSI는 GitHub Actions에서, macOS DMG는 이 맥에서 빌드해
  서버에 게시하고 데스크톱 기기에 알린다. Mac·Windows는 버전을 따로 세서 한쪽이 실패해도 다른 쪽은 나간다.
  앱이 스스로 받아 설치하고 다시 열린다.

## 인앱 업데이트 (Android)

```bash
scripts/release-android.sh 0.1.2 "변경 내용"        # versionCode +1 → 릴리스 빌드(전용 키) → 서버 게시 → 전 기기 알림
```

- 서버: `~/srv/moonlet/data/releases/android/<code>.apk` + `latest.json`. `GET /api/app/android/latest`,
  `GET /api/app/android/download/<code>`(로그인 필요), `POST /api/app/android/announce`(Captain, kind=app_update 메시지).
- 앱: 로그인·포그라운드·`app_update` 메시지 수신 시 확인 → 배너 → 다운로드(SHA-256 검증) → PackageInstaller 세션.
- 첫 업데이트 때 "이 출처 앱 설치 허용"을 한 번 켠다. Moonlet이 한 번 설치한 뒤로는 `UPDATE_PACKAGES_WITHOUT_USER_ACTION`
  덕분에 Android 확인 창 없이 설치된다(에뮬레이터 Android 16에서 확인). 단 **Google Play Protect가 새 APK마다
  "검사 권장" 창을 띄울 수 있다** — 앱이 제어할 수 없는 부분.
- 배포 APK는 반드시 `.secrets/moonlet-release.jks`로 서명한다(개발자 인증 등록 키, 서명이 다르면 설치 거부).

## Android 개발자 인증

- Android Developer Console 계정 **Moonlet**(개인, 제한 배포: 무료·기기 20대), 패키지 `com.stellaforge.moonlet`을
  전용 키 SHA-256 `1B:34:0A:…:DD:7E`로 등록. 기기는 콘솔 Devices에서 기기별 초대 링크 → 기기에서 받은 코드 입력으로 추가.

## Google 계정 설정 (완료)

- Google Cloud / Firebase 프로젝트: `moonlet-909ac`
- OAuth 동의 화면: 외부, **운영(In production)**, 승인 도메인 `stella-forge.com`
  (서버가 `/privacy`, `/terms` 제공). Google 계정이 있으면 누구나 동의 화면은 통과하지만 **서버 초대 목록에 없으면 로그인 거부**.
- OAuth 클라이언트: Web(`localhost:8080`, `moonlet.stella-forge.com`) · Android(디버그 SHA-1) · iOS · Desktop
- 비밀 값은 `moonlet/.secrets/`(git 제외): OAuth secret, FCM 서비스 계정 키. 데스크톱 클라이언트 secret은 `client/local.properties`.
- 서버가 허용하는 ID 토큰 aud: Web(웹·Android 공용) · iOS · Desktop 클라이언트 ID

## 실행

### 서버
운영은 launchd가 **배포 클론** `~/srv/moonlet/app`(`origin/main`만 따라감)에서 상시 실행한다.
설정은 `~/srv/moonlet/server.env`(각 체크아웃의 `server/.env`는 이 파일로의 symlink), 데이터(DB·releases)는 `~/srv/moonlet/data/`.
머지 후 반영:
`git -C ~/srv/moonlet/app pull --ff-only` → `launchctl kickstart -k gui/$(id -u)/com.stellaforge.moonlet.server` → `curl http://127.0.0.1:8790/health`

```bash
cd server
cp .env.example .env     # 값 채우기 (운영 맥에서는 ~/srv/moonlet/server.env로의 symlink라 생략)
uv run pytest            # 테스트
./run.sh                 # http://127.0.0.1:8790
```

### 클라이언트 (`client/`에서)
```bash
./gradlew :apps:desktop:run                          # 데스크톱
./gradlew :apps:web:wasmJsBrowserDevelopmentRun      # 웹 → http://localhost:8080
./gradlew :apps:android:installDebug                 # 연결된 기기/에뮬레이터 (emulator -avd moonlet_pixel)
cd apps/ios && xcodegen generate && open Moonlet.xcodeproj   # iOS (Xcode 필요)
```

`MOONLET_DEV_AUTH=true`면 로그인 화면에 **개발용 이메일 로그인**이 함께 나온다(에뮬레이터처럼 Google 계정이 없는 기기 테스트용).

## issue로 고칠 일 맡기기 (moonlet tf)

- 이 레포에 issue를 올리면 moonlet tf(이 Moonlet을 개선하는 에이전트 팀)가 집어 브랜치에서 고치고 PR을 연다. 머지는 사람이 한다.
- moonlet tf가 집지 않게 하려면 issue에 `on-hold` 라벨을 단다.

## 남은 일

- [x] 운영 전환: `MOONLET_DEV_AUTH=false`, Cloudflare Tunnel `moonlet.stella-forge.com → localhost:8790`
- [ ] iOS: Xcode 설치 후 빌드 확인, APNs 키를 Firebase에 등록해 FCM 연결 (Apple Developer 계정 필요)
- [ ] Android 릴리스 서명 키 SHA-1을 Android OAuth 클라이언트에 추가
- [ ] 웹 푸시(FCM Web + 서비스 워커) — 지금은 탭이 열려 있을 때만 수신
- [x] 서버 상시 실행: launchd `com.stellaforge.moonlet.server` (`ops/` 참고, 로그 `~/Library/Logs/moonlet-server.log`)
- [ ] DB 마이그레이션(Alembic)
- [ ] VPN: 해외 VPS 노드 구축, iOS(NetworkExtension) 지원
