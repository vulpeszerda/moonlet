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

- **플랫폼 경계는 `PlatformServices` 하나**: 각 앱은 API 주소, `GoogleSignInProvider`, `SessionStore`만 채워서
  `MoonletCore`를 만들고 `MoonletApp(core)`를 띄운다. 공통 코드는 플랫폼을 모른다.
- **권한 = 메뉴**: 서버 `catalog.py`의 기능 키 하나가 메뉴 하나다. 클라이언트는 `/api/me`가 준 메뉴만 그리고,
  모르는 키는 범용 화면으로 처리한다. 서버도 API마다 권한을 다시 확인한다.
- **역할**: `captain`(전체 권한, 수정 불가) · `crew` · `visitor` + 앱에서 만드는 사용자 정의 역할.
  집주인(`MOONLET_OWNER_EMAIL`)은 항상 captain이며 강등·비활성화·삭제할 수 없다.
- **초대**: 관리자가 이메일+역할을 등록 → 그 Google 계정으로 로그인하면 활성화. 목록에 없는 계정은 로그인 불가.
- **화면 크기 대응**: 840dp 이상은 고정 사이드바(데스크톱·웹·태블릿), 그보다 좁으면 서랍 메뉴(폰).

## 실행

### 서버
```bash
cd server
cp .env.example .env     # 값 채우기 (이미 만들어져 있으면 생략)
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

Google OAuth를 붙이기 전에는 서버 `.env`의 `MOONLET_DEV_AUTH=true`로 **개발용 이메일 로그인**을 쓴다.

## 남은 일

- [ ] Google Cloud Console에서 OAuth 클라이언트 발급 → 서버 `MOONLET_GOOGLE_CLIENT_IDS`, `client/gradle.properties`의 `moonlet.googleServerClientId`
- [ ] Google 로그인 구현: iOS(GoogleSignIn SDK), Desktop(loopback + PKCE), Web(Google Identity Services). Android는 구현됨
- [ ] 운영 전환: `MOONLET_DEV_AUTH=false` 확인 후 Cloudflare Tunnel에 `moonlet.stella-forge.com → localhost:8790` 추가
- [ ] 서버 상시 실행(launchd), DB 마이그레이션(Alembic)
- [ ] 더미 메뉴를 실제 기능으로 교체
