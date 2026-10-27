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
 * macOS 데스크톱 자체 업데이트: 새 DMG를 받아 해시를 검증하고, 앱이 끝난 뒤 설치 스크립트가
 * 지금 실행 중인 Moonlet.app 번들을 새 것으로 바꾼 다음 다시 연다.
 * 직접 받은 파일이라 격리(quarantine) 속성이 붙지 않아 Gatekeeper 확인 없이 열린다.
 */
class DesktopUpdater private constructor(private val appBundle: File, override val currentVersionCode: Int) : AppInstaller {
    override val platformKey = "desktop"

    override suspend fun downloadAndInstall(
        release: AppRelease,
        download: UpdateDownload,
        onProgress: (Float) -> Unit,
    ): InstallResult = withContext(Dispatchers.IO) {
        val dmg = try {
            downloadVerified(release, download, onProgress)
        } catch (e: Exception) {
            return@withContext InstallResult.Failed(e.message ?: "다운로드 실패")
        }
        if (!appBundle.parentFile.canWrite() || !appBundle.canWrite()) {
            // 관리자 권한이 없는 계정이면 직접 교체할 수 없으니 DMG를 열어 끌어 넣게 한다.
            runCatching { ProcessBuilder("open", dmg.path).start() }
            return@withContext InstallResult.Failed("앱을 바꿀 권한이 없어 설치 파일을 열었어요. Moonlet을 응용 프로그램 폴더로 끌어 넣어 주세요.")
        }
        try {
            val script = File(dmg.parentFile, "install.sh").apply { writeText(INSTALL_SCRIPT) }
            ProcessBuilder("/bin/sh", script.path, ProcessHandle.current().pid().toString(), dmg.path, appBundle.path)
                .redirectErrorStream(true)
                .redirectOutput(File(dmg.parentFile, "install.log"))
                .start()
        } catch (e: Exception) {
            return@withContext InstallResult.Failed(e.message ?: "설치를 시작하지 못했습니다")
        }
        // 화면에 '설치 중'이 잠깐 보이도록 한 박자 쉬고 종료한다. 스크립트가 종료를 기다렸다가 교체·재실행한다.
        thread(isDaemon = true) {
            Thread.sleep(800)
            exitProcess(0)
        }
        InstallResult.Started
    }

    private fun downloadVerified(release: AppRelease, download: UpdateDownload, onProgress: (Float) -> Unit): File {
        val dir = File(System.getProperty("user.home"), "Library/Caches/Moonlet/updates").apply { mkdirs() }
        dir.listFiles()?.forEach { it.delete() } // 이전에 받다 만 파일 정리
        val target = File(dir, "moonlet-${release.versionCode}.dmg")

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

    companion object {
        /** 패키지된 macOS 앱(jpackage)으로 실행 중일 때만 만든다. `gradlew run` 같은 개발 실행에서는 null. */
        fun createOrNull(): DesktopUpdater? {
            if ("mac" !in System.getProperty("os.name").lowercase()) return null
            // jpackage 런처가 넣어 주는 값: …/Moonlet.app/Contents/MacOS/Moonlet
            val launcher = System.getProperty("jpackage.app-path")?.let(::File) ?: return null
            val bundle = launcher.parentFile?.parentFile?.parentFile?.takeIf { it.name.endsWith(".app") } ?: return null
            val versionCode = System.getProperty("moonlet.versionCode")?.toIntOrNull() ?: return null
            return DesktopUpdater(bundle, versionCode)
        }

        // $1=기다릴 PID, $2=DMG, $3=교체할 .app. 복사에 실패하면 이전 번들로 되돌린다.
        private val INSTALL_SCRIPT = """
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
