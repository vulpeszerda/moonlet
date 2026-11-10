import org.jetbrains.compose.desktop.application.dsl.TargetFormat
import java.util.Properties

plugins {
    alias(libs.plugins.kotlin.jvm)
    alias(libs.plugins.compose.compiler)
    alias(libs.plugins.compose.multiplatform)
}

dependencies {
    implementation(projects.shared.ui)
    implementation(compose.desktop.currentOs)
    implementation(libs.kotlinx.coroutines.swing)
    // 원격 조종의 창 목록·창 앞으로·유휴 시간·소리 키(Windows user32). AWT Robot에 없는 것만 쓴다.
    implementation(libs.jna.platform)
    // Windows에서 OS 제목 표시줄을 없애고 끌기·스냅·창 버튼은 OS에 맡긴다(JetBrains Runtime에서만 동작, DV-658).
    implementation(libs.jbr.api)
    testImplementation(kotlin("test"))
}

// Desktop OAuth 클라이언트 ID/secret은 git에 넣지 않고 client/local.properties에서 읽는다.
val localProps = Properties().apply {
    rootProject.file("local.properties").takeIf { it.exists() }?.inputStream()?.use { load(it) }
}

// version.properties가 기준이고, 배포 스크립트는 -Pmoonlet.versionCode / -Pmoonlet.versionName으로 다음 버전을 넘긴다.
val versionProps = Properties().apply { file("version.properties").inputStream().use { load(it) } }
val appVersionCode = providers.gradleProperty("moonlet.versionCode").orNull ?: versionProps.getProperty("versionCode")
val appVersionName = providers.gradleProperty("moonlet.versionName").orNull ?: versionProps.getProperty("versionName")

compose.desktop {
    application {
        mainClass = "com.stellaforge.moonlet.desktop.MainKt"
        jvmArgs += listOf(
            "-Dmoonlet.versionCode=$appVersionCode",
            // 패키지한 앱은 다른 맥에서도 돌아야 하므로 localhost가 아니라 공개 주소를 기본으로 심는다.
            "-Dmoonlet.apiBaseUrl=${providers.gradleProperty("moonlet.apiBaseUrl.desktop").get()}",
            "-Dmoonlet.lanApiBaseUrl=${providers.gradleProperty("moonlet.lanApiBaseUrl").getOrElse("")}",
            "-Dmoonlet.tailnetApiBaseUrl=${providers.gradleProperty("moonlet.tailnetApiBaseUrl").getOrElse("")}",
            "-Dmoonlet.googleClientId=${localProps.getProperty("moonlet.desktopClientId", "")}",
            "-Dmoonlet.googleClientSecret=${localProps.getProperty("moonlet.desktopClientSecret", "")}",
        )
        nativeDistributions {
            // DMG는 맥에서, MSI는 Windows에서만 만들 수 있다(MSI는 GitHub Actions .github/workflows/windows-desktop.yml).
            targetFormats(TargetFormat.Dmg, TargetFormat.Msi)
            packageName = "Moonlet"
            packageVersion = appVersionName
            // jdk.unsupported: JNA(원격 조종 창 기능)가 쓸 수 있다 — 없어도 앱은 뜨고 그 기능만 "unsupported"가 된다.
            modules("jdk.httpserver", "java.net.http", "jdk.unsupported")
            macOS { bundleID = "com.stellaforge.moonlet.desktop" }
            windows {
                // 사용자 단위 설치라 관리자 권한 없이 설치·자체 업데이트된다. upgradeUuid는 바꾸면 업그레이드가 끊기니 고정.
                perUserInstall = true
                upgradeUuid = "1805ecd9-fbb7-46e0-9b22-9092744ef5f3"
                menuGroup = "Moonlet"
                shortcut = true
                dirChooser = false
            }
        }
    }
}
