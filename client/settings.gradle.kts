rootProject.name = "moonlet"

enableFeaturePreview("TYPESAFE_PROJECT_ACCESSORS")

pluginManagement {
    repositories {
        google()
        mavenCentral()
        gradlePluginPortal()
    }
}

dependencyResolutionManagement {
    repositories {
        google()
        mavenCentral()
    }
}

// 플랫폼 무관 코드
include(":shared:core") // 모델, API 클라이언트, 인증·세션, 리포지토리 (UI 없음)
include(":shared:ui")   // Compose Multiplatform 화면과 앱 진입 컴포저블

// 플랫폼별 실행 앱 (얇은 진입점 + 플랫폼 구현 주입)
include(":apps:android")
include(":apps:desktop")
include(":apps:web")
// iOS 앱은 Xcode 프로젝트(apps/ios)이며 :shared:ui의 MoonletKit 프레임워크를 링크한다.
