package com.stellaforge.moonlet.ui.files

import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontWeight
import com.stellaforge.moonlet.ui.theme.MoonletColors
import com.stellaforge.moonlet.ui.theme.contrastRatio

/**
 * 파일 미리보기 코드 하이라이트(UX-434 6번, 집주인 지시 LEADER-1361).
 * 정규식 수준의 작은 토큰 나누기다 — 키워드·글자열·주석·숫자만 색을 바꾸고 그 밖은 [MoonletColors.text] 그대로.
 * 색은 기존 토큰만 쓴다: 키워드 accent · 글자열 success · 주석 text_muted · 숫자 warning.
 */
internal enum class CodeKind { KEYWORD, STRING, COMMENT, NUMBER }

internal data class CodeToken(val start: Int, val end: Int, val kind: CodeKind)

internal class CodeLang(
    val keywords: Set<String>,
    /** 주석 정규식 조각(맨 앞에서 먼저 본다). */
    val comments: List<String>,
    /** 글자열 정규식 조각. */
    val strings: List<String>,
    val ignoreCase: Boolean = false,
) {
    val regex: Regex by lazy {
        val parts = buildList {
            add("(" + (comments.ifEmpty { listOf("(?!)") }).joinToString("|") + ")")
            add("(" + (strings.ifEmpty { listOf("(?!)") }).joinToString("|") + ")")
            add("([A-Za-z_\$][A-Za-z0-9_\$]*)")
            add("(0[xX][0-9a-fA-F_]+|\\d[\\d_]*(?:\\.\\d+)?(?:[eE][+-]?\\d+)?)")
        }
        Regex(parts.joinToString("|"))
    }
}

private const val LINE = "//[^\n]*"
private const val BLOCK = "/\\*[\\s\\S]*?(?:\\*/|$)"
private const val HASH = "#[^\n]*"
private const val DQ = "\"(?:[^\"\\\\\n]|\\\\.)*\""
private const val SQ = "'(?:[^'\\\\\n]|\\\\.)*'"
private const val BQ = "`(?:[^`\\\\]|\\\\.)*`"
private const val TRIPLE_DQ = "\"\"\"[\\s\\S]*?\"\"\""
private const val TRIPLE_SQ = "'''[\\s\\S]*?'''"
private const val XML_COMMENT = "<!--[\\s\\S]*?(?:-->|$)"

private fun words(s: String) = s.split(' ').filter { it.isNotEmpty() }.toSet()

private val KOTLIN = words("package import class interface object fun val var if else when for while do return break continue try catch finally throw " +
    "true false null this super is in as typealias data enum sealed open abstract override private protected public internal companion " +
    "lateinit const suspend inline by get set init constructor operator infix")
private val JAVA = words("package import class interface enum extends implements new if else switch case default for while do return break continue " +
    "try catch finally throw throws true false null this super static final public private protected abstract void int long double float " +
    "boolean char byte short var synchronized instanceof record")
private val JS = words("import export from default function return if else for while do switch case break continue try catch finally throw new " +
    "class extends const let var true false null undefined this super typeof instanceof in of async await yield void delete " +
    "interface type enum implements as readonly public private protected static")
private val PY = words("def class if elif else for while return import from as try except finally raise with lambda yield pass break continue " +
    "and or not in is None True False global nonlocal async await assert del")
private val GO = words("package import func var const type struct interface map chan if else for range switch case default return break continue " +
    "go defer select true false nil")
private val RUST = words("fn let mut const static struct enum impl trait pub use mod crate self Self super if else match for while loop return break " +
    "continue as in ref move true false where type unsafe async await dyn")
private val C = words("int char long short float double void unsigned signed const static struct union enum typedef if else for while do switch " +
    "case default return break continue goto sizeof extern include define ifdef ifndef endif class public private protected namespace " +
    "using template typename new delete true false nullptr auto virtual override")
private val SWIFT = words("import class struct enum protocol extension func var let if else guard switch case default for in while repeat return " +
    "break continue throw throws try catch do true false nil self Self init public private internal fileprivate static override async await")
private val SH = words("if then else elif fi for while until do done case esac in function return export local readonly echo exit")
private val SQL = words("select from where and or not insert into values update set delete create table index view drop alter add join left " +
    "right inner outer on group by order having limit offset as null is in like distinct primary key foreign references default " +
    "union all case when then else end begin commit integer text real")
private val LITERALS = words("true false null")

private val C_LIKE_STRINGS = listOf(DQ, SQ)

/** 확장자(소문자) → 언어. 없는 확장자면 하이라이트하지 않는다. */
internal fun codeLang(ext: String): CodeLang? = when (ext.lowercase()) {
    "kt", "kts", "gradle" -> CodeLang(KOTLIN, listOf(LINE, BLOCK), listOf(TRIPLE_DQ, DQ, SQ))
    "java" -> CodeLang(JAVA, listOf(LINE, BLOCK), C_LIKE_STRINGS)
    "js", "jsx", "ts", "tsx" -> CodeLang(JS, listOf(LINE, BLOCK), listOf(DQ, SQ, BQ))
    "json" -> CodeLang(LITERALS, emptyList(), listOf(DQ))
    "go" -> CodeLang(GO, listOf(LINE, BLOCK), listOf(DQ, BQ, SQ))
    "rs" -> CodeLang(RUST, listOf(LINE, BLOCK), listOf(DQ))
    "c", "h", "cpp" -> CodeLang(C, listOf(LINE, BLOCK), C_LIKE_STRINGS)
    "swift" -> CodeLang(SWIFT, listOf(LINE, BLOCK), listOf(TRIPLE_DQ, DQ))
    "py" -> CodeLang(PY, listOf(HASH), listOf(TRIPLE_DQ, TRIPLE_SQ, DQ, SQ))
    "sh", "zsh" -> CodeLang(SH, listOf(HASH), C_LIKE_STRINGS)
    "yml", "yaml" -> CodeLang(words("true false null yes no"), listOf(HASH), C_LIKE_STRINGS)
    "toml" -> CodeLang(LITERALS, listOf(HASH), listOf(TRIPLE_DQ, DQ, SQ))
    "sql" -> CodeLang(SQL, listOf("--[^\n]*", BLOCK), C_LIKE_STRINGS, ignoreCase = true)
    "css" -> CodeLang(words("important"), listOf(BLOCK), C_LIKE_STRINGS)
    "xml", "html" -> CodeLang(emptySet(), listOf(XML_COMMENT), C_LIKE_STRINGS)
    // 마크다운 본문의 따옴표·작은따옴표(줄임말)는 글자열이 아니다 — 주석과 숫자만
    "md" -> CodeLang(emptySet(), listOf(XML_COMMENT), emptyList())
    else -> null
}

/** 이름의 확장자로 언어를 고른다(".bashrc"처럼 점으로 시작하는 이름도 확장자로 본다). */
internal fun codeLangFor(fileName: String): CodeLang? =
    fileName.substringAfterLast('.', "").takeIf { it.isNotEmpty() }?.let(::codeLang)

internal fun codeTokens(text: String, lang: CodeLang): List<CodeToken> = lang.regex.findAll(text).mapNotNull { m ->
    val g = m.groups
    val kind = when {
        g[1] != null -> CodeKind.COMMENT
        g[2] != null -> CodeKind.STRING
        g[3] != null -> {
            val w = m.value
            if ((if (lang.ignoreCase) w.lowercase() else w) in lang.keywords) CodeKind.KEYWORD else null
        }
        g[4] != null -> CodeKind.NUMBER
        else -> null
    }
    kind?.let { CodeToken(m.range.first, m.range.last + 1, it) }
}.toList()

/** 조각 → 글자 모양. 토큰이 바탕(surface) 위에서 4.5:1이 안 되면 text + 굵게로 바꾼다(UX-434 명세). */
internal fun codeStyle(kind: CodeKind, c: MoonletColors): SpanStyle {
    val color: Color = when (kind) {
        CodeKind.KEYWORD -> c.accent
        CodeKind.STRING -> c.success
        CodeKind.COMMENT -> c.textMuted
        CodeKind.NUMBER -> c.warning
    }
    return if (contrastRatio(color, c.surface) >= 4.5) SpanStyle(color = color) else SpanStyle(color = c.text, fontWeight = FontWeight.Bold)
}

/** 코드 파일이면 색칠한 글, 아니면 null(지금처럼 한 색). */
internal fun highlightCode(text: String, fileName: String, c: MoonletColors): AnnotatedString? {
    val lang = codeLangFor(fileName) ?: return null
    return buildAnnotatedString {
        append(text)
        for (t in codeTokens(text, lang)) addStyle(codeStyle(t.kind, c), t.start, t.end)
    }
}
