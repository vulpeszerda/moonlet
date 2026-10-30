package com.stellaforge.moonlet.desktop

import com.stellaforge.moonlet.core.update.AppInstaller
import com.stellaforge.moonlet.core.update.AppRelease
import com.stellaforge.moonlet.core.update.InstallResult
import com.stellaforge.moonlet.core.update.UpdateDownload
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.io.File
import java.net.HttpURLConnection
import java.net.URI
import java.security.MessageDigest
import kotlin.concurrent.thread
import kotlin.system.exitProcess

/**
 * 데스크톱 자체 업데이트. 새 설치 파일을 받아 해시를 검증하고, 앱이 끝난 뒤 설치 스크립트가 새 버전을 깔고 다시 연다.
 * 패키지된 앱(jpackage 런처가 `jpackage.app-path`를 넣어 줌)으로 실행될 때만 켜진다. `gradlew run` 같은 개발 실행은 null.
 */
fun desktopUpdaterOrNull(): AppInstaller? {
    val launcher = System.getProperty("jpackage.app-path")?.let(::File) ?: return null
    val versionCode = System.getProperty("moonlet.versionCode")?.toIntOrNull() ?: return null
    val os = System.getProperty("os.name").lowercase()
    return when {
        "mac" in os -> MacUpdater.create(launcher, versionCode)
        "win" in os -> WindowsUpdater(launcher, versionCode)
        else -> null
    }
}

/**
 * 공통 흐름: 다운로드·검증 → 설치 스크립트 실행 → 잠시 뒤 앱 종료(스크립트가 종료를 기다렸다가 설치·재실행).
 * 서버 릴리스 플랫폼 키는 macOS가 "desktop"(먼저 생겨서), Windows가 "windows"다.
 */
private abstract class ScriptedUpdater(override val currentVersionCode: Int) : AppInstaller {
    protected abstract val cacheDir: File
    protected abstract val extension: String

    /** 설치 스크립트를 띄운다. 막혀 있으면 사용자에게 보여 줄 실패 메시지를 돌려준다. */
    protected abstract fun launchInstaller(installer: File): String?

    override suspend fun downloadAndInstall(
        release: AppRelease,
        download: UpdateDownload,
        onProgress: (Float) -> Unit,
    ): InstallResult = withContext(Dispatchers.IO) {
        val file = try {
            downloadVerified(release, download, onProgress)
        } catch (e: Exception) {
            return@withContext InstallResult.Failed(e.message ?: "다운로드 실패")
        }
        val failure = try {
            launchInstaller(file)
        } catch (e: Exception) {
            e.message ?: "설치를 시작하지 못했습니다"
        }
        if (failure != null) return@withContext InstallResult.Failed(failure)
        // 화면에 '설치 중'이 잠깐 보이도록 한 박자 쉬고 종료한다.
        thread(isDaemon = true) {
            Thread.sleep(800)
            exitProcess(0)
        }
        InstallResult.Started
    }

    private fun downloadVerified(release: AppRelease, download: UpdateDownload, onProgress: (Float) -> Unit): File {
        val dir = cacheDir.apply { mkdirs() }
        dir.listFiles()?.forEach { it.delete() } // 이전에 받다 만 파일 정리
        val target = File(dir, "moonlet-${release.versionCode}$extension")

        val connection = (URI(download.url).toURL().openConnection() as HttpURLConnection).apply {
            setRequestProperty("Authorization", "Bearer ${download.bearerToken}")
            connectTimeout = 15_000
            readTimeout = 30_000
        }
        try {
            if (connection.responseCode != 200) error("다운로드 실패 (HTTP ${connection.responseCode})")
            val total = connection.contentLengthLong.takeIf { it > 0 } ?: release.size
            val digest = MessageDigest.getInstance("SHA-256")
            connection.inputStream.use { input ->
                target.outputStream().use { output ->
                    val buffer = ByteArray(256 * 1024)
                    var read = 0L
                    while (true) {
                        val n = input.read(buffer)
                        if (n < 0) break
                        output.write(buffer, 0, n)
                        digest.update(buffer, 0, n)
                        read += n
                        if (total > 0) onProgress((read.toFloat() / total).coerceIn(0f, 1f))
                    }
                }
            }
            val actual = digest.digest().joinToString("") { "%02x".format(it) }
            if (!actual.equals(release.sha256, ignoreCase = true)) {
                target.delete()
                error("파일 검증에 실패했습니다(해시 불일치)")
            }
            return target
        } finally {
            connection.disconnect()
        }
    }

    protected fun writeScript(name: String, content: String): File = File(cacheDir, name).apply { writeText(content) }

    protected val pid: String get() = ProcessHandle.current().pid().toString()
}

/**
 * macOS: DMG를 마운트해 실행 중인 Moonlet.app 번들을 `ditto`로 교체(실패 시 롤백)하고 다시 연다.
 * 직접 받은 파일이라 격리(quarantine) 속성이 붙지 않아 Gatekeeper 확인 없이 열린다.
 */
private class MacUpdater(private val appBundle: File, versionCode: Int) : ScriptedUpdater(versionCode) {
    override val platformKey = "desktop"
    override val cacheDir = File(System.getProperty("user.home"), "Library/Caches/Moonlet/updates")
    override val extension = ".dmg"

    override fun launchInstaller(installer: File): String? {
        if (!appBundle.parentFile.canWrite() || !appBundle.canWrite()) {
            // 관리자 권한이 없는 계정이면 직접 교체할 수 없으니 DMG를 열어 끌어 넣게 한다.
            runCatching { ProcessBuilder("open", installer.path).start() }
            return "앱을 바꿀 권한이 없어 설치 파일을 열었어요. Moonlet을 응용 프로그램 폴더로 끌어 넣어 주세요."
        }
        val script = writeScript("install.sh", MAC_SCRIPT)
        ProcessBuilder("/bin/sh", script.path, pid, installer.path, appBundle.path)
            .redirectErrorStream(true)
            .redirectOutput(File(cacheDir, "install.log"))
            .start()
        return null
    }

    companion object {
        /** 런처 경로 …/Moonlet.app/Contents/MacOS/Moonlet → 번들 경로. */
        fun create(launcher: File, versionCode: Int): MacUpdater? {
            val bundle = launcher.parentFile?.parentFile?.parentFile?.takeIf { it.name.endsWith(".app") } ?: return null
            return MacUpdater(bundle, versionCode)
        }

        // $1=기다릴 PID, $2=DMG, $3=교체할 .app. 복사에 실패하면 이전 번들로 되돌린다.
        private val MAC_SCRIPT = """
            #!/bin/sh
            PID="${'$'}1"; DMG="${'$'}2"; APP="${'$'}3"
            i=0
            while kill -0 "${'$'}PID" 2>/dev/null && [ ${'$'}i -lt 120 ]; do sleep 0.5; i=${'$'}((i + 1)); done
            MNT="${'$'}(mktemp -d /tmp/moonlet-update.XXXXXX)"
            if hdiutil attach -nobrowse -readonly -noautoopen -mountpoint "${'$'}MNT" "${'$'}DMG"; then
              if [ -d "${'$'}MNT/Moonlet.app" ]; then
                rm -rf "${'$'}APP.old"
                if mv "${'$'}APP" "${'$'}APP.old"; then
                  if ditto "${'$'}MNT/Moonlet.app" "${'$'}APP"; then
                    rm -rf "${'$'}APP.old"
                  else
                    rm -rf "${'$'}APP"; mv "${'$'}APP.old" "${'$'}APP"
                  fi
                fi
              fi
              hdiutil detach -quiet "${'$'}MNT"
            fi
            rmdir "${'$'}MNT" 2>/dev/null
            rm -f "${'$'}DMG"
            open "${'$'}APP"
        """.trimIndent() + "\n"
    }
}

/**
 * Windows: 사용자 단위(perUser) MSI라 관리자 권한 없이 같은 upgradeUuid로 업그레이드된다.
 * 실행 중인 파일은 잠겨 있으므로 앱이 끝나길 기다렸다가 msiexec로 설치하고 다시 연다.
 * 받은 파일·스크립트·로그는 설치 폴더(`%LOCALAPPDATA%\Moonlet`) 밖에 둔다. 업그레이드 때 MSI가 옛 설치 폴더를 비우는데,
 * 그 안에 스크립트가 열어 둔 install.log가 있으면 오류 1306으로 설치 전체가 되돌려진다(1.0.14~1.0.16 업데이트 실패).
 */
private class WindowsUpdater(private val launcherExe: File, versionCode: Int) : ScriptedUpdater(versionCode) {
    override val platformKey = "windows"
    override val cacheDir = File(System.getenv("LOCALAPPDATA") ?: System.getProperty("user.home"), "MoonletUpdates")
    override val extension = ".msi"

    override fun launchInstaller(installer: File): String? {
        val script = writeScript("install.cmd", WINDOWS_SCRIPT)
        // start로 띄워 앱(JVM)이 끝나도 스크립트가 계속 돌게 한다. 첫 인자는 창 제목.
        ProcessBuilder("cmd.exe", "/c", "start", "Moonlet 업데이트", "/min", script.path, pid, installer.path, launcherExe.path)
            .redirectErrorStream(true)
            .redirectOutput(File(cacheDir, "install.log"))
            .start()
        return null
    }

    companion object {
        // %1=기다릴 PID, %2=MSI, %3=다시 열 Moonlet.exe. 대기는 ping으로(창 없는 실행에서도 동작).
        private val WINDOWS_SCRIPT = """
            @echo off
            set n=0
            :wait
            tasklist /FI "PID eq %1" 2>nul | find "%1" >nul
            if errorlevel 1 goto install
            set /a n+=1
            if %n% geq 120 goto install
            ping -n 2 127.0.0.1 >nul
            goto wait
            :install
            msiexec /i "%~2" /passive /norestart /l*v "%~dp0msiexec.log"
            del "%~2"
            start "" "%~3"
        """.trimIndent().replace("\n", "\r\n") + "\r\n"
    }
}
