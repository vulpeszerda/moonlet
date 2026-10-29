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
            implementation(libs.navigationevent.compose)
            implementation(libs.lifecycle.viewmodel.compose)
            // 서버 정의 화면의 image 노드(네트워크 이미지). HTTP 엔진은 core가 플랫폼별로 넣어 둔 Ktor 엔진을 쓴다.
            implementation(libs.coil.compose)
            implementation(libs.coil.network.ktor3)
        }
        // image_picker 노드의 시스템 사진 선택기
        androidMain.dependencies {
            implementation(libs.androidx.activity.compose)
        }
        commonTest.dependencies {
            implementation(kotlin("test"))
        }
        // 화면 스냅샷(ScreenSnapshotTest)이 ImageComposeScene으로 그린다.
        jvmTest.dependencies {
            implementation(compose.desktop.currentOs)
        }
    }
}
