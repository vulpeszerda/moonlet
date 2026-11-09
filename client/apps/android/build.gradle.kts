import java.util.Properties

plugins {
    alias(libs.plugins.android.application)
    alias(libs.plugins.compose.compiler)
    alias(libs.plugins.google.services)
}

android {
    namespace = "com.stellaforge.moonlet.android"
    compileSdk = libs.versions.android.compileSdk.get().toInt()

    defaultConfig {
        applicationId = "com.stellaforge.moonlet"
        minSdk = libs.versions.android.minSdk.get().toInt()
        targetSdk = libs.versions.android.targetSdk.get().toInt()
        // version.properties가 기준이고, 테스트용으로 -Pmoonlet.versionCode / -Pmoonlet.versionName으로 덮어쓸 수 있다.
        val versionProps = Properties().apply { file("version.properties").inputStream().use { load(it) } }
        versionCode = providers.gradleProperty("moonlet.versionCode").orNull?.toInt()
            ?: versionProps.getProperty("versionCode").toInt()
        versionName = providers.gradleProperty("moonlet.versionName").orNull ?: versionProps.getProperty("versionName")

        fun prop(name: String) = providers.gradleProperty(name).getOrElse("")
        buildConfigField("String", "API_BASE_URL", "\"${prop("moonlet.apiBaseUrl.android")}\"")
        buildConfigField("String", "LAN_API_BASE_URL", "\"${prop("moonlet.lanApiBaseUrl")}\"")
        buildConfigField("String", "TAILNET_API_BASE_URL", "\"${prop("moonlet.tailnetApiBaseUrl")}\"")
        buildConfigField("String", "GOOGLE_SERVER_CLIENT_ID", "\"${prop("moonlet.googleServerClientId")}\"")
    }

    // 배포용 서명 키. Android 개발자 인증에 이 키의 인증서로 패키지명을 등록했으므로 배포 APK는 반드시 이 키로 서명한다.
    // 키와 비밀번호는 git 밖(moonlet/.secrets/release-signing.properties)에 있다.
    val releaseSigning = rootProject.file("../.secrets/release-signing.properties").takeIf { it.exists() }?.let { file ->
        Properties().apply { file.inputStream().use { load(it) } }
    }
    signingConfigs {
        if (releaseSigning != null) {
            create("release") {
                storeFile = file(releaseSigning.getProperty("storeFile"))
                storePassword = releaseSigning.getProperty("storePassword")
                keyAlias = releaseSigning.getProperty("keyAlias")
                keyPassword = releaseSigning.getProperty("keyPassword")
            }
        }
    }

    buildTypes {
        release {
            signingConfig = signingConfigs.findByName("release")
            // 난독화는 Ktor·serialization keep 규칙을 정리한 뒤에 켠다.
            isMinifyEnabled = false
        }
    }

    buildFeatures {
        compose = true
        buildConfig = true
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
}

dependencies {
    implementation(projects.shared.ui)
    implementation(libs.androidx.activity.compose)
    implementation(libs.androidx.lifecycle.process)
    // play-services 계열이 옛 Fragment를 끌고 와 ActivityResult API가 깨지지 않게 최신으로 고정
    implementation(libs.androidx.fragment)
    implementation(libs.androidx.credentials)
    implementation(libs.androidx.credentials.play.services)
    implementation(libs.googleid)
    implementation(project.dependencies.platform(libs.firebase.bom))
    implementation(libs.firebase.messaging)
    implementation(libs.kotlinx.coroutines.play.services)
    // 해외 경유 VPN: wireguard-go 기반 사용자 공간 WireGuard(GoBackend)
    implementation(libs.wireguard.tunnel)
}
