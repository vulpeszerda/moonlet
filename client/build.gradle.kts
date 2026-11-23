plugins {
    alias(libs.plugins.kotlin.multiplatform) apply false
    alias(libs.plugins.kotlin.jvm) apply false
    alias(libs.plugins.kotlin.serialization) apply false
    alias(libs.plugins.compose.compiler) apply false
    alias(libs.plugins.compose.multiplatform) apply false
    alias(libs.plugins.android.application) apply false
    alias(libs.plugins.android.kmp.library) apply false
    alias(libs.plugins.google.services) apply false
}

// 테스트 JVM(jvmTest·desktop·Android 단위 테스트)이 Compose/AWT를 띄울 때 macOS Dock 앱으로 등록돼
// 전체화면 영상 같은 사람 화면의 포커스를 가져가지 않게 배경 앱(UIElement)으로 돌린다(LEADER-1030).
// java.awt.headless=true는 Compose UI 테스트(ImageComposeScene)를 깨뜨릴 수 있어 쓰지 않는다.
// 데스크톱 앱 run·패키지는 진짜 창을 띄우는 것이라 넣지 않는다.
subprojects {
    tasks.withType<Test>().configureEach {
        jvmArgs("-Dapple.awt.UIElement=true")
    }
}
