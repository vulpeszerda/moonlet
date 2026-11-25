import org.jetbrains.kotlin.gradle.ExperimentalWasmDsl

plugins {
    alias(libs.plugins.kotlin.multiplatform)
    alias(libs.plugins.compose.compiler)
    alias(libs.plugins.compose.multiplatform)
    alias(libs.plugins.android.kmp.library)
}

kotlin {
    android {
        namespace = "com.stellaforge.moonlet.ui"
        compileSdk = libs.versions.android.compileSdk.get().toInt()
        minSdk = libs.versions.android.minSdk.get().toInt()
        // Compose 리소스(Pretendard 글꼴)를 APK assets에 싣는다. 끄면 Android에서 글꼴을 못 찾아 앱이 죽는다.
        androidResources { enable = true }
    }
    // iOS 앱(apps/ios)이 링크하는 프레임워크. core의 타입(PlatformServices 등)도 Swift에 노출한다.
    listOf(iosArm64(), iosSimulatorArm64()).forEach { target ->
        target.binaries.framework {
            baseName = "MoonletKit"
            isStatic = true
            export(projects.shared.core)
        }
    }
    jvm()
    @OptIn(ExperimentalWasmDsl::class)
    wasmJs { browser() }

    sourceSets {
        commonMain.dependencies {
            api(projects.shared.core)
            implementation(libs.compose.runtime)
            implementation(libs.compose.foundation)
            implementation(libs.compose.ui)
            implementation(libs.compose.material3)
            // Pretendard 글꼴(composeResources/font). 라이선스는 third_party/pretendard/OFL.txt
            implementation(libs.compose.components.resources)
            implementation(libs.navigationevent.compose)
            implementation(libs.lifecycle.viewmodel.compose)
            // 서버 정의 화면의 image 노드(네트워크 이미지). HTTP 엔진은 core가 플랫폼별로 넣어 둔 Ktor 엔진을 쓴다.
            implementation(libs.coil.compose)
            implementation(libs.coil.network.ktor3)
            // 응답의 Cache-Control(no-store 등)을 지켜 디스크 캐시에 쓴다(미디어 스튜디오 비공개 기록, 설계 AR-19 3.4)
            implementation(libs.coil.network.cache.control)
        }
        // image_picker 노드의 시스템 사진 선택기, video 노드의 앱 안 재생기(Media3, 설계 AR-20 — Android만)
        androidMain.dependencies {
            implementation(libs.androidx.activity.compose)
            implementation(libs.media3.exoplayer)
            implementation(libs.media3.ui)
        }
        // 브리핑 기사의 데스크톱 시스템 웹뷰(macOS WKWebView · Windows WebView2, MIT — LEADER-1101, 결정 UP-337 가)
        jvmMain.dependencies {
            implementation(libs.wrywebview)
        }
        commonTest.dependencies {
            implementation(kotlin("test"))
        }
        // 화면 스냅샷(ScreenSnapshotTest)이 ImageComposeScene으로 그린다.
        jvmTest.dependencies {
            implementation(compose.desktop.currentOs)
            // ViewModel 시험(QuietRefreshTest)의 viewModelScope가 쓸 Main 디스패처.
            implementation(libs.kotlinx.coroutines.swing)
        }
    }
}

compose.resources {
    packageOfResClass = "com.stellaforge.moonlet.ui.resources"
}
