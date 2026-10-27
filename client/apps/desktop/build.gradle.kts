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
}

// Desktop OAuth 클라이언트 ID/secret은 git에 넣지 않고 client/local.properties에서 읽는다.
val localProps = Properties().apply {
    rootProject.file("local.properties").takeIf { it.exists() }?.inputStream()?.use { load(it) }
}

compose.desktop {
    application {
        mainClass = "com.stellaforge.moonlet.desktop.MainKt"
        jvmArgs += listOf(
            // 패키지한 앱은 다른 맥에서도 돌아야 하므로 localhost가 아니라 공개 주소를 기본으로 심는다.
            "-Dmoonlet.apiBaseUrl=${providers.gradleProperty("moonlet.apiBaseUrl.desktop").get()}",
            "-Dmoonlet.googleClientId=${localProps.getProperty("moonlet.desktopClientId", "")}",
            "-Dmoonlet.googleClientSecret=${localProps.getProperty("moonlet.desktopClientSecret", "")}",
        )
        nativeDistributions {
            targetFormats(TargetFormat.Dmg)
            packageName = "Moonlet"
            packageVersion = "1.0.0"
            modules("jdk.httpserver", "java.net.http")
            macOS { bundleID = "com.stellaforge.moonlet.desktop" }
        }
    }
}
