package com.stellaforge.moonlet.desktop

import com.stellaforge.moonlet.ui.reader.ExplorerMenu
import java.util.concurrent.TimeUnit

/**
 * Windows 탐색기 zip·cbz 우클릭 "Moonlet으로 보기"(집주인 지시 LEADER-1326 방식 ①, UX-410 B).
 * HKCU(이 사용자만, 관리자 권한 없음) `Software\Classes\SystemFileAssociations\.zip|.cbz\shell\Moonlet`에
 * 메뉴 글·아이콘·`"<Moonlet.exe>" "%1"`을 쓰고, 끄면 그 키를 지운다. Win11은 "더 많은 옵션 표시" 안에 보인다.
 * 레지스트리는 Windows에 늘 있는 `reg.exe`로 다룬다(새 라이브러리 없음).
 */
internal class WindowsExplorerMenu(private val exe: String, private val reg: Reg = Reg.System) : ExplorerMenu {
    override fun isOn(): Boolean = KEYS.all { reg.query("$it\\command") != null }

    /** 켜다가 하나라도 실패하면 쓴 키를 모두 지운다 — 명령 없는 반쪽 메뉴를 남기지 않는다(issue #1105). */
    override fun set(on: Boolean): Boolean {
        if (!on) return KEYS.map { reg.delete(it) }.all { it }
        if (KEYS.all { write(it) }) return true
        KEYS.forEach { reg.delete(it) }
        return false
    }

    /** 앱을 켤 때: 켜져 있는데 가리키는 exe가 지금 것과 다르면(업데이트로 경로가 바뀜) 다시 쓴다. 다시 썼으면 true. */
    fun refresh(): Boolean {
        val now = KEYS.map { reg.query("$it\\command") }
        if (now.all { it == null } || now.all { it == command() }) return false
        return set(true)
    }

    private fun command() = "\"$exe\" \"%1\""

    private fun write(key: String): Boolean =
        reg.add(key, null, LABEL) && reg.add(key, "Icon", exe) && reg.add("$key\\command", null, command())

    /** reg.exe 세 가지 일(시험은 가짜로 바꾼다). */
    interface Reg {
        /** 키의 기본 값. 키가 없으면 null. */
        fun query(key: String): String?
        fun add(key: String, name: String?, value: String): Boolean
        fun delete(key: String): Boolean

        object System : Reg {
            override fun query(key: String): String? {
                val (code, out) = run("reg", "query", key, "/ve")
                if (code != 0) return null
                // "    (기본값)    REG_SZ    <값>" — 이름 칸은 OS 언어마다 다르니 REG_SZ 뒤를 읽는다
                return out.lines().firstNotNullOfOrNull { l -> l.substringAfter("REG_SZ", "").takeIf { l.contains("REG_SZ") }?.trim() } ?: ""
            }

            override fun add(key: String, name: String?, value: String): Boolean =
                run("reg", "add", key, *(if (name == null) arrayOf("/ve") else arrayOf("/v", name)), "/t", "REG_SZ", "/d", value, "/f").first == 0

            override fun delete(key: String): Boolean {
                if (run("reg", "query", key).first != 0) return true // 이미 없다
                return run("reg", "delete", key, "/f").first == 0
            }

            private fun run(vararg cmd: String): Pair<Int, String> = runCatching {
                val p = ProcessBuilder(cmd.map(::windowsArg)).redirectErrorStream(true).start()
                // reg.exe는 OS 코드 페이지로 쓴다(한국어 Windows = MS949) — 경로에 한글이 있어도 읽히게
                val cs = java.lang.System.getProperty("native.encoding")?.let { runCatching { charset(it) }.getOrNull() } ?: Charsets.UTF_8
                val out = p.inputStream.bufferedReader(cs).readText()
                if (!p.waitFor(10, TimeUnit.SECONDS)) { p.destroyForcibly(); -1 to out } else p.exitValue() to out
            }.getOrDefault(-1 to "")
        }
    }

    companion object {
        const val LABEL = "Moonlet으로 보기"
        val KEYS = listOf(".zip", ".cbz").map { "HKCU\\Software\\Classes\\SystemFileAssociations\\$it\\shell\\Moonlet" }

        /**
         * Java(Windows)가 인자를 명령줄 한 줄로 이을 때 값 안의 `"`가 살아남게 `\"`로 바꾼다(issue #1105).
         * Java는 따옴표로 시작·끝나는 인자(`"<exe>" "%1"`)를 "이미 감쌈"으로 보고 그대로 두어서,
         * reg.exe가 `/d "<exe>"`까지만 값으로 읽고 남은 `"%1"` 때문에 실패했다.
         * Windows 명령줄 규칙: `"` 앞의 역슬래시 n개는 2n개로 늘리고 `\"`를 붙인다. 끝 역슬래시는 Java가 처리한다.
         */
        internal fun windowsArg(s: String): String {
            if ('"' !in s) return s
            val b = StringBuilder()
            var slashes = 0
            for (c in s) {
                when (c) {
                    '\\' -> { slashes++; b.append(c) }
                    '"' -> { repeat(slashes + 1) { b.append('\\') }; b.append('"'); slashes = 0 }
                    else -> { slashes = 0; b.append(c) }
                }
            }
            return b.toString()
        }

        /** 설치본(jpackage)으로 돈 Windows 앱만 — 개발 실행은 가리킬 exe가 없다. */
        fun forThisApp(): WindowsExplorerMenu? {
            if ("win" !in System.getProperty("os.name").lowercase()) return null
            val exe = System.getProperty("jpackage.app-path")?.takeIf { it.endsWith(".exe", ignoreCase = true) } ?: return null
            return WindowsExplorerMenu(exe)
        }
    }
}
