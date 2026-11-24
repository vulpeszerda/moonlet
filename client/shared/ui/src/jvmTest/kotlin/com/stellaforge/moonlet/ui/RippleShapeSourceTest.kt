package com.stellaforge.moonlet.ui

import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/**
 * 둥근 면의 리플·hover가 네모로 퍼지지 않게 지키는 소스 검사(moonlet #813).
 * Compose의 `clickable` 리플은 앞에 `clip(모양)`이 없으면 네모로 그려진다. `background(색, 모양)`은 색만 둥글게 칠한다.
 * 그래서 commonMain에서 아래 두 꼴을 찾으면 실패한다.
 *  1. 한 Modifier 사슬에 모양 있는 `background`·`border`와 누르기(`clickable`·`combinedClickable`·`toggleable`·`selectable`)가
 *     함께 있는데, 누르기 앞에 `clip(`이 없다 → `clip(모양)`을 누르기보다 먼저.
 *  2. `Card(`·`MoonletCard(`·`Surface(`의 modifier 인자에 `clickable`·`combinedClickable` → 카드의 `onClick` 인자로.
 *     (앞에 `clip(`이 있거나 `indication = null`로 리플을 끈 누르기는 모양을 따르므로 뺀다.)
 * 일부러 네모로 두는 자리는 그 사슬 줄에 `// ripple-rect-ok`를 단다.
 */
class RippleShapeSourceTest {
    @Test
    fun noRoundSurfaceRipplesAsRectangle() {
        val root = File("src/commonMain/kotlin")
        assertTrue(root.isDirectory, "commonMain 소스를 찾지 못함: ${root.absolutePath}")
        val found = root.walkTopDown().filter { it.extension == "kt" }.sortedBy { it.path }
            .flatMap { f -> rippleViolations(f.readText()).map { "${f.relativeTo(root)}:$it" } }.toList()
        assertEquals(emptyList(), found, "둥근 면에 clip 없는 누르기 — clip(모양)을 clickable 앞에, 카드는 onClick 인자로(docs/design-system.md)")
    }

    /** 고치기 전(origin/main 2eeb06b) 코드 그대로 — 검사가 진짜 잡는지. */
    @Test
    fun catchesTheFormsFixedInIssue813() {
        val before = mapOf(
            "1 SidebarItem" to """
                Row(
                    Modifier.fillMaxWidth()
                        .padding(vertical = 1.dp)
                        .background(if (selected) c.onNav.copy(alpha = 0.16f) else c.nav, RoundedCornerShape(Radius.MD))
                        .clickable(onClick = onClick)
                        .padding(horizontal = Space.MD, vertical = 10.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {}
            """,
            "2 나 줄" to """
                Row(
                    Modifier.clickable { onSelect(ME) }
                        .background(if (selectedKey == ME) c.onNav.copy(alpha = 0.16f) else c.nav, RoundedCornerShape(Radius.MD))
                        .padding(Space.MD),
                ) {}
            """,
            "3 Segmented" to """
                Box(
                    Modifier.weight(1f)
                        .heightIn(min = TouchTarget - 6.dp)
                        .background(if (on) c.surfaceRaised else Color.Transparent, RoundedCornerShape(Radius.MD - 3.dp))
                        .clickable(role = Role.Tab) { onSelect(value) }
                        .padding(horizontal = Space.SM),
                ) {}
            """,
            "4 tf-ask-record" to """
                MoonletCard(Modifier.fillMaxWidth().clickable(enabled = closed) { session.tfClosed.remove(item.ticket) }.testTag("tf-ask-record"),
                    CardVariant.TINTED) {}
            """,
            "5 LocationRow" to """
                Card(
                    Modifier.fillMaxWidth().clickable(enabled = node.online, onClick = onClick),
                    colors = CardDefaults.cardColors(containerColor = container),
                ) {}
            """,
            "6 attachment-remove" to """
                Box(Modifier.align(Alignment.TopEnd).padding(2.dp).size(20.dp).background(c.bg.copy(alpha = 0.8f), CircleShape)
                    .clickable { remove(i) }.testTag("attachment-remove"), contentAlignment = Alignment.Center) {}
            """,
        )
        before.forEach { (name, src) -> assertEquals(1, rippleViolations(src.trimIndent()).size, "$name 을 잡아야 한다") }
    }

    @Test
    fun passesFixedAndUnrelatedForms() {
        val ok = listOf(
            // 고친 꼴: clip → background → clickable
            "Row(Modifier.clip(RoundedCornerShape(Radius.MD)).background(c.nav).clickable { go() }.padding(Space.MD)) {}",
            // clip 뒤 모양 있는 border + then 안 누르기(TfBlock)
            "Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(Radius.MD)).border(1.dp, c.line, RoundedCornerShape(Radius.MD))\n" +
                "    .then(if (onClick != null) Modifier.clickable(onClick = onClick) else Modifier)) {}",
            // 누르기 없는 둥근 면
            "Row(Modifier.fillMaxWidth().background(c.track, RoundedCornerShape(Radius.SM)).padding(Space.MD)) {}",
            // 모양 없는 border(색만)
            "Row(Modifier.border(1.dp, c.line).clickable { go() }) {}",
            // 네모 모양
            "Row(Modifier.background(c.nav, RectangleShape).clickable { go() }) {}",
            // 카드 onClick
            "MoonletCard(Modifier.fillMaxWidth(), onClick = { go() }) {}",
            // Surface 안 clip 뒤 누르기(VpnScreen 연결 동그라미) · 리플을 끈 누르기(Composer 입력 알약)
            "Surface(Modifier.size(140.dp).clip(CircleShape).clickable(onClick = onClick), shape = CircleShape) {}",
            "Surface(Modifier.fillMaxWidth().clickable(src, indication = null) { focus() }, shape = shape) {}",
            // 일부러 네모
            "Row(Modifier.background(c.nav, RoundedCornerShape(4.dp)).clickable { go() }) {} // ripple-rect-ok",
            // 문자열·주석 속 글자는 보지 않는다
            "val s = \"Modifier.background(c, CircleShape).clickable {}\" // Modifier.background(c, CircleShape).clickable {}",
        )
        ok.forEach { assertEquals(emptyList(), rippleViolations(it), it) }
    }
}

private val CLICKS = setOf("clickable", "combinedClickable", "toggleable", "selectable")
private val CLICK_IN = Regex("""\.(clickable|combinedClickable|toggleable|selectable)\b""")
private val CARD_CLICK_IN = Regex("""\.(clickable|combinedClickable)\b""")
private val INDICATION_OFF = Regex("""indication\s*=\s*null""")
private val CHAIN_START =Regex("""\b[Mm]odifier\s*\.""")
private val CARD_CALL = Regex("""(?<![.\w])(Card|MoonletCard|Surface|OutlinedCard|ElevatedCard)\s*\(""")
private val SHAPE_ARG = Regex("""Shape\b|\bshape\b|Rounded|Circle""")
private const val OK_MARK = "ripple-rect-ok"

/** [src]에서 두 꼴을 찾아 "줄: 무엇" 목록으로. */
internal fun rippleViolations(src: String): List<String> {
    val code = blankCommentsAndStrings(src)
    val lines = src.lines()
    fun lineOf(i: Int) = code.substring(0, i).count { it == '\n' } + 1
    fun marked(from: Int, to: Int) = (lineOf(from)..lineOf(to)).any { lines.getOrNull(it - 1)?.contains(OK_MARK) == true }
    val out = mutableListOf<String>()
    val seen = mutableSetOf<Int>()

    CHAIN_START.findAll(code).forEach { m ->
        val end = chainEnd(code, m.range.last + 1)
        val calls = calls(code, m.range.last, end)
        val shaped = calls.indexOfFirst { (name, args) ->
            (name == "background" || name == "border") && splitArgs(args).let { it.size >= 2 && it.last().let { a -> SHAPE_ARG.containsMatchIn(a) && !a.contains("RectangleShape") } }
        }
        val click = calls.indexOfFirst { (name, args) -> name in CLICKS || (name == "then" && CLICK_IN.containsMatchIn(args)) }
        if (shaped < 0 || click < 0) return@forEach
        val clipped = calls.take(click).any { it.first == "clip" }
        val line = lineOf(m.range.first)
        if (!clipped && !marked(m.range.first, end) && seen.add(line)) out += "$line: 모양 있는 ${calls[shaped].first} + ${calls[click].first}, 앞에 clip 없음"
    }

    CARD_CALL.findAll(code).forEach { m ->
        val open = m.range.last
        val close = matching(code, open)
        splitArgs(code.substring(open + 1, close)).forEach { arg ->
            val a = arg.trim().removePrefix("modifier").trimStart().removePrefix("=").trim()
            if (a.startsWith("Modifier") || a.startsWith("modifier")) {
                // 앞에 clip이 있거나(모양대로 잘림) 리플을 끈 누르기(indication = null)는 괜찮다
                val hit = CARD_CLICK_IN.find(a)
                val ok = hit == null || a.substring(0, hit.range.first).contains(".clip(") || INDICATION_OFF.containsMatchIn(a)
                if (!ok && !marked(open, close)) out +="${lineOf(m.range.first)}: ${m.groupValues[1]} modifier에 clickable — onClick 인자로"
            }
        }
    }
    return out
}

/** 주석과 문자열 속 글자를 빈칸으로(줄바꿈·길이는 그대로). */
private fun blankCommentsAndStrings(s: String): String {
    val b = StringBuilder(s)
    var i = 0
    while (i < s.length) {
        when {
            s.startsWith("//", i) -> while (i < s.length && s[i] != '\n') b[i++] = ' '
            s.startsWith("/*", i) -> { val e = s.indexOf("*/", i + 2).let { if (it < 0) s.length else it + 2 }; while (i < e) { if (s[i] != '\n') b[i] = ' '; i++ } }
            s.startsWith("\"\"\"", i) -> { val e = s.indexOf("\"\"\"", i + 3).let { if (it < 0) s.length else it + 3 }; i += 3; while (i < e - 3) { if (s[i] != '\n') b[i] = ' '; i++ }; i = e }
            s[i] == '"' -> { i++; while (i < s.length && s[i] != '"' && s[i] != '\n') { if (s[i] == '\\') { b[i] = ' '; i++ }; if (i < s.length) b[i] = ' '; i++ }; i++ }
            s[i] == '\'' && i + 2 < s.length && (s[i + 2] == '\'' || s[i + 1] == '\\') -> {
                val e = s.indexOf('\'', if (s[i + 1] == '\\') i + 3 else i + 2) + 1
                if (e <= i) i++ else { i++; while (i < e - 1) b[i++] = ' '; i = e }
            }
            else -> i++
        }
    }
    return b.toString()
}

private fun matching(s: String, open: Int): Int {
    var depth = 0
    for (i in open until s.length) {
        when (s[i]) { '(', '{', '[' -> depth++; ')', '}', ']' -> if (--depth == 0) return i }
    }
    return s.length - 1
}

/** 사슬 끝: 바깥 깊이에서 `,`·닫는 괄호·사슬이 아닌 글자를 만나면. 줄이 바뀌어도 다음 줄이 `.`이면 잇는다. */
private fun chainEnd(s: String, from: Int): Int {
    var i = from
    while (i < s.length) {
        val ch = s[i]
        when {
            ch == '(' || ch == '{' || ch == '[' -> i = matching(s, i) + 1
            ch == ')' || ch == '}' || ch == ']' || ch == ',' -> return i
            ch.isWhitespace() -> {
                var j = i
                while (j < s.length && s[j].isWhitespace()) j++
                if (j < s.length && (s[j] == '.' || s[j] == '{' || s.startsWith("?.", j))) i = j else return i
            }
            ch.isLetterOrDigit() || ch == '_' || ch == '.' || ch == '?' -> i++
            else -> return i
        }
    }
    return s.length
}

/** 사슬 [from, to) 바깥 깊이의 `.이름(인자)` 목록. 뒤 람다 `{…}`도 인자로 붙인다. */
private fun calls(s: String, from: Int, to: Int): List<Pair<String, String>> {
    val out = mutableListOf<Pair<String, String>>()
    var i = from
    while (i < to) {
        when (s[i]) {
            '(', '{', '[' -> i = matching(s, i) + 1
            '.' -> {
                var j = i + 1
                while (j < to && (s[j].isLetterOrDigit() || s[j] == '_')) j++
                val name = s.substring(i + 1, j)
                var k = j
                while (k < to && s[k] == ' ') k++
                var args = ""
                if (k < to && s[k] == '(') { val e = matching(s, k); args = s.substring(k + 1, e); k = e + 1 }
                var t = k
                while (t < to && s[t].isWhitespace()) t++
                if (t < to && s[t] == '{') { val e = matching(s, t); args += if (args.isEmpty()) s.substring(t, e + 1) else ""; k = e + 1 }
                if (name.isNotEmpty()) out += name to args
                i = maxOf(k, j)
            }
            else -> i++
        }
    }
    return out
}

/** 바깥 깊이 `,`로 나눈 인자. */
private fun splitArgs(s: String): List<String> {
    val out = mutableListOf<String>()
    var depth = 0
    var start = 0
    s.forEachIndexed { i, ch ->
        when (ch) {
            '(', '{', '[' -> depth++
            ')', '}', ']' -> depth--
            ',' -> if (depth == 0) { out += s.substring(start, i); start = i + 1 }
        }
    }
    s.substring(start).takeIf { it.isNotBlank() }?.let { out += it }
    return out.filter { it.isNotBlank() }
}
