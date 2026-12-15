package com.stellaforge.moonlet.ui.files

import androidx.compose.ui.text.font.FontWeight
import com.stellaforge.moonlet.ui.theme.DarkMoonletColors
import com.stellaforge.moonlet.ui.theme.LightMoonletColors
import com.stellaforge.moonlet.ui.theme.contrastRatio
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue

/** 파일 미리보기 코드 하이라이트(UX-434 6번, LEADER-1361). */
class CodeHighlightTest {
    private fun kinds(text: String, name: String): Map<String, CodeKind> {
        val lang = assertNotNull(codeLangFor(name))
        return codeTokens(text, lang).associate { text.substring(it.start, it.end) to it.kind }
    }

    @Test
    fun pythonTokens() {
        val src = "# 메모\ndef f(x=30):\n    return \"안녕 # 주석 아님\" if x else 'a'\n"
        val k = kinds(src, "정리.py")
        assertEquals(CodeKind.COMMENT, k["# 메모"])
        assertEquals(CodeKind.KEYWORD, k["def"])
        assertEquals(CodeKind.KEYWORD, k["return"])
        assertEquals(CodeKind.NUMBER, k["30"])
        assertEquals(CodeKind.STRING, k["\"안녕 # 주석 아님\""])  // 글자열 안 #은 주석이 아니다
        assertEquals(CodeKind.STRING, k["'a'"])
        assertNull(k["f"])  // 보통 이름은 text 그대로
    }

    @Test
    fun kotlinTokens() {
        val src = "/* 묶음\n주석 */ val x2 = 0x1F + 3.5 // 끝\nfun g() = \"a\\\"b\""
        val k = kinds(src, "Main.KT")
        assertEquals(CodeKind.COMMENT, k["/* 묶음\n주석 */"])
        assertEquals(CodeKind.KEYWORD, k["val"])
        assertEquals(CodeKind.KEYWORD, k["fun"])
        assertNull(k["x2"])  // 이름 속 숫자는 숫자로 칠하지 않는다
        assertEquals(CodeKind.NUMBER, k["0x1F"])
        assertEquals(CodeKind.NUMBER, k["3.5"])
        assertEquals(CodeKind.COMMENT, k["// 끝"])
        assertEquals(CodeKind.STRING, k["\"a\\\"b\""])
    }

    @Test
    fun sqlIgnoresCase() {
        val k = kinds("SELECT name FROM t -- 이름\nwhere id = 1", "q.sql")
        assertEquals(CodeKind.KEYWORD, k["SELECT"])
        assertEquals(CodeKind.KEYWORD, k["where"])
        assertEquals(CodeKind.COMMENT, k["-- 이름"])
    }

    @Test
    fun onlyListedExtensions() {
        val listed = "kt kts java py js ts tsx jsx json go rs c h cpp swift sh zsh yml yaml toml xml html css sql md gradle".split(' ')
        for (ext in listed) assertNotNull(codeLang(ext), ext)
        // 그 밖 글 파일은 지금 그대로(한 색)
        assertNull(highlightCode("def x = 1", "메모.txt", LightMoonletColors))
        assertNull(highlightCode("def x = 1", "README", LightMoonletColors))
        assertNull(highlightCode("a,b", "표.csv", LightMoonletColors))
    }

    /** 명세: 각 토큰이 라이트·다크 surface 위에서 4.5:1 이상 — 못 미치면 그 조각을 text + 굵게. */
    @Test
    fun tokenContrastOnSurface() {
        for (c in listOf(LightMoonletColors, DarkMoonletColors)) {
            for (kind in CodeKind.entries) {
                val s = codeStyle(kind, c)
                val ratio = contrastRatio(s.color, c.surface)
                assertTrue(ratio >= 4.5, "${if (c.isDark) "다크" else "라이트"} $kind ${"%.2f".format(ratio)}")
                if (s.color == c.text) assertEquals(FontWeight.Bold, s.fontWeight)
            }
        }
        // 지금 토큰 값으로는 넷 다 제 색을 쓴다(바꿔 치운 조각 없음)
        for (c in listOf(LightMoonletColors, DarkMoonletColors)) {
            assertEquals(listOf(c.accent, c.success, c.textMuted, c.warning), CodeKind.entries.map { codeStyle(it, c).color })
        }
    }
}
