package com.stellaforge.moonlet.desktop

import com.stellaforge.moonlet.core.auth.SessionStore
import com.sun.jna.platform.win32.Crypt32Util
import java.io.File
import java.nio.file.Files
import java.nio.file.StandardCopyOption
import java.util.concurrent.TimeUnit

/**
 * 데스크톱 세션 토큰을 OS 자격 증명 저장소에 둔다(#828). 못 쓰면 예외를 던진다 —
 * [com.stellaforge.moonlet.core.auth.SecureSessionStore]가 옛 방식(Java Preferences)으로 돌아간다.
 * 맞는 OS가 아니면(리눅스 등) null.
 */
fun osTokenVault(appDataDir: File): SessionStore? {
    val os = System.getProperty("os.name").lowercase()
    return when {
        "win" in os -> DpapiTokenVault(File(appDataDir, "session.dpapi"))
        "mac" in os && File(MacKeychainTokenVault.SECURITY).canExecute() -> MacKeychainTokenVault()
        else -> null
    }
}

/** Windows: DPAPI(이 Windows 사용자만 풀 수 있는 암호화)로 감싼 토큰을 앱 데이터 폴더 파일에 둔다. 다른 PC·사용자로 옮긴 파일은 못 푼다. */
internal class DpapiTokenVault(private val file: File) : SessionStore {
    override fun readToken(): String? {
        if (!file.exists()) return null
        return String(Crypt32Util.cryptUnprotectData(file.readBytes()), Charsets.UTF_8)
    }

    override fun writeToken(token: String?) {
        if (token == null) {
            if (file.exists()) check(file.delete()) { "토큰 파일 지우기 실패" }
            return
        }
        file.parentFile?.mkdirs()
        val tmp = File(file.parentFile, "${file.name}.tmp")
        tmp.writeBytes(Crypt32Util.cryptProtectData(token.toByteArray(Charsets.UTF_8)))
        Files.move(tmp.toPath(), file.toPath(), StandardCopyOption.REPLACE_EXISTING, StandardCopyOption.ATOMIC_MOVE)
    }
}

/**
 * macOS: 로그인 키체인의 일반 암호 항목. `/usr/bin/security`로 읽고 쓴다(JNA로 Security 프레임워크를 부르지 않아도 된다).
 * 토큰은 명령 인자가 아니라 표준 입력(`security -i`)으로 넘긴다 — 인자는 같은 사용자의 `ps`에 보인다.
 */
internal class MacKeychainTokenVault : SessionStore {
    override fun readToken(): String? {
        val (code, out) = run(listOf(SECURITY, "find-generic-password", "-s", SERVICE, "-a", ACCOUNT, "-w"))
        if (code == NOT_FOUND) return null
        check(code == 0) { "키체인 읽기 실패($code)" }
        return out.trimEnd('\n').ifEmpty { null }
    }

    override fun writeToken(token: String?) {
        if (token == null) {
            val (code, _) = run(listOf(SECURITY, "delete-generic-password", "-s", SERVICE, "-a", ACCOUNT))
            check(code == 0 || code == NOT_FOUND) { "키체인 지우기 실패($code)" }
            return
        }
        // 대화형 줄은 따옴표로 묶어 넘긴다. 토큰에 따옴표·공백·역슬래시가 있으면 쓰지 않고 옛 방식으로 돌아간다.
        require(token.none { it == '"' || it == '\\' || it.isWhitespace() }) { "키체인에 넣을 수 없는 글자" }
        val (code, _) = run(
            listOf(SECURITY, "-i"),
            stdin = "add-generic-password -U -s $SERVICE -a $ACCOUNT -w \"$token\"\n",
        )
        check(code == 0) { "키체인 쓰기 실패($code)" }
        // `security -i`는 안의 명령이 실패해도 0으로 끝날 수 있어 다시 읽어 확인한다
        check(readToken() == token) { "키체인 쓰기 확인 실패" }
    }

    private fun run(command: List<String>, stdin: String? = null): Pair<Int, String> {
        val process = ProcessBuilder(command).redirectError(ProcessBuilder.Redirect.DISCARD).start()
        process.outputStream.use { out -> stdin?.let { out.write(it.toByteArray(Charsets.UTF_8)) } }
        val output = process.inputStream.bufferedReader().readText()
        check(process.waitFor(10, TimeUnit.SECONDS)) { process.destroyForcibly(); "키체인 응답 없음" }
        return process.exitValue() to output
    }

    companion object {
        const val SECURITY = "/usr/bin/security"
        private const val SERVICE = "com.stellaforge.moonlet.session"
        private const val ACCOUNT = "session_token"
        private const val NOT_FOUND = 44
    }
}
