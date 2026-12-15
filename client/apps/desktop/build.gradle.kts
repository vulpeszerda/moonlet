import org.jetbrains.compose.desktop.application.dsl.TargetFormat
import java.awt.Color
import java.awt.RenderingHints
import java.awt.geom.Area
import java.awt.geom.Ellipse2D
import java.awt.geom.RoundRectangle2D
import java.awt.image.BufferedImage
import java.io.ByteArrayOutputStream
import java.nio.ByteBuffer
import java.util.Properties
import javax.imageio.ImageIO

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
    implementation(libs.sentry.jvm)
    // 파일 메뉴에서 이 PC의 PDF 첫 장·쪽 그림(LEADER-1361 6번)
    implementation(libs.pdfbox)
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

// 크래시 리포팅 Sentry(moonlet-desktop, LEADER-900). DSN은 git에 넣지 않는다:
// -Pmoonlet.sentryDsn.desktop → 환경 변수 SENTRY_DSN_DESKTOP → client/local.properties 순으로 찾고, 없으면 Sentry 없이 돈다.
val sentryDsn = providers.gradleProperty("moonlet.sentryDsn.desktop").orNull
    ?: providers.environmentVariable("SENTRY_DSN_DESKTOP").orNull
    ?: localProps.getProperty("moonlet.sentryDsn.desktop", "")

/**
 * Moonlet 앱 아이콘을 그려 PNG(창·작업 표시줄)·ICO(Windows 설치본)·ICNS(macOS Dock)로 만든다(DV-687).
 * 그림 파일을 git에 두지 않고 여기서 그린다: 먹색(nav #24292F) 둥근 네모 위에 노란(#F2C14E) 초승달.
 * 초승달은 앱 안 달 아이콘(MoonletIcons.Moon)과 같은 원 두 개다 — 24칸 기준 원(12,12) r9에서 원(16.5,7.5) r5.4를 뺀다.
 */
abstract class MoonletIconsTask : DefaultTask() {
    @get:OutputDirectory
    abstract val outputDir: DirectoryProperty

    @TaskAction
    fun draw() {
        val dir = outputDir.get().asFile.apply { mkdirs() }
        val png = listOf(16, 24, 32, 48, 64, 128, 256, 512, 1024).associateWith(::render)
        File(dir, "moonlet-icon.png").writeBytes(png.getValue(256))
        // ICO: 안에 PNG를 그대로 넣는다(Windows Vista부터 지원). 256은 크기 칸에 0을 쓴다.
        val icoSizes = listOf(16, 24, 32, 48, 64, 128, 256)
        val ico = ByteArrayOutputStream()
        val le = { v: Int, n: Int -> repeat(n) { ico.write((v shr (8 * it)) and 0xFF) } }
        le(0, 2); le(1, 2); le(icoSizes.size, 2)
        var offset = 6 + 16 * icoSizes.size
        for (s in icoSizes) {
            val data = png.getValue(s)
            le(if (s >= 256) 0 else s, 1); le(if (s >= 256) 0 else s, 1); le(0, 1); le(0, 1)
            le(1, 2); le(32, 2); le(data.size, 4); le(offset, 4)
            offset += data.size
        }
        icoSizes.forEach { ico.write(png.getValue(it)) }
        File(dir, "moonlet.ico").writeBytes(ico.toByteArray())
        // ICNS: 'icns' 머리 + (종류 4자, 길이, PNG) 묶음. ic07~ic10 = 128·256·512·1024.
        val entries = listOf("ic07" to 128, "ic08" to 256, "ic09" to 512, "ic10" to 1024)
        val icns = ByteArrayOutputStream()
        val be = { v: Int -> icns.write(ByteBuffer.allocate(4).putInt(v).array()) }
        icns.write("icns".toByteArray()); be(8 + entries.sumOf { 8 + png.getValue(it.second).size })
        for ((type, s) in entries) {
            icns.write(type.toByteArray()); be(8 + png.getValue(s).size); icns.write(png.getValue(s))
        }
        File(dir, "moonlet.icns").writeBytes(icns.toByteArray())
    }

    private fun render(size: Int): ByteArray {
        val image = BufferedImage(size, size, BufferedImage.TYPE_INT_ARGB)
        val g = image.createGraphics()
        g.setRenderingHint(RenderingHints.KEY_ANTIALIASING, RenderingHints.VALUE_ANTIALIAS_ON)
        g.setRenderingHint(RenderingHints.KEY_RENDERING, RenderingHints.VALUE_RENDER_QUALITY)
        val n = size.toDouble()
        val margin = n * 0.04
        val radius = n * 0.22
        g.color = Color(0x24292F)
        g.fill(RoundRectangle2D.Double(margin, margin, n - 2 * margin, n - 2 * margin, radius * 2, radius * 2))
        // 24칸 달(가로세로 18칸)을 아이콘 가운데 62% 크기로 놓는다
        val scale = n * 0.62 / 18
        val origin = n / 2 - 12 * scale
        fun circle(cx: Double, cy: Double, r: Double) = Ellipse2D.Double(
            origin + (cx - r) * scale, origin + (cy - r) * scale, 2 * r * scale, 2 * r * scale)
        val moon = Area(circle(12.0, 12.0, 9.0)).apply { subtract(Area(circle(16.5, 7.5, 5.4))) }
        g.color = Color(0xF2C14E)
        g.fill(moon)
        g.dispose()
        return ByteArrayOutputStream().also { ImageIO.write(image, "png", it) }.toByteArray()
    }
}

val moonletIcons = tasks.register<MoonletIconsTask>("moonletIcons") {
    outputDir.set(layout.buildDirectory.dir("generated/moonletIcons"))
}
// 창 아이콘은 실행 중 리소스(moonlet-icon.png)로 읽는다.
sourceSets.main { resources.srcDir(moonletIcons) }

compose.desktop {
    application {
        mainClass = "com.stellaforge.moonlet.desktop.MainKt"
        jvmArgs += listOf(
            "-Dmoonlet.versionCode=$appVersionCode",
            "-Dmoonlet.versionName=$appVersionName",
            "-Dmoonlet.sentryDsn=$sentryDsn",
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
            // jdk.crypto.ec: 업데이트 서명(Ed25519) 확인(issue #826). JDK 21은 Ed25519가 이 모듈(SunEC)에 있다 — 빠지면 모든 업데이트가 거절된다.
            // java.logging: PDFBox(commons-logging)가 JUL로 기록한다 — 빠지면 PDF 그림을 그릴 때 클래스를 못 찾는다
            modules("jdk.httpserver", "java.net.http", "jdk.unsupported", "jdk.crypto.ec", "java.logging")
            macOS {
                bundleID = "com.stellaforge.moonlet.desktop"
                iconFile.set(moonletIcons.map { it.outputDir.file("moonlet.icns").get() })
                // 입력창 말로 입력(LEADER-1305): macOS는 이 설명이 없으면 마이크를 열 때 앱을 막는다. 처음 누를 때 한 번 묻는다
                infoPlist {
                    extraKeysRawXml = """
                        <key>NSMicrophoneUsageDescription</key>
                        <string>말로 입력한 내용을 받아쓰려고 마이크를 써요.</string>
                    """.trimIndent()
                }
            }
            windows {
                // 설치본·바로 가기 아이콘. 실행 중 창·작업 표시줄 아이콘은 Main.kt의 Window(icon)가 맡는다.
                iconFile.set(moonletIcons.map { it.outputDir.file("moonlet.ico").get() })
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
