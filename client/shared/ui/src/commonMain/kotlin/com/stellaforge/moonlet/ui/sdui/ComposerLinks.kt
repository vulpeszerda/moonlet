package com.stellaforge.moonlet.ui.sdui

import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.gestures.awaitFirstDown
import androidx.compose.foundation.gestures.waitForUpOrCancellation
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.Rect
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.drawOutline
import androidx.compose.ui.graphics.drawscope.translate
import androidx.compose.ui.input.pointer.PointerEventPass
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.TextLayoutResult
import androidx.compose.ui.text.TextRange
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.OffsetMapping
import androidx.compose.ui.text.input.TextFieldValue
import androidx.compose.ui.text.input.TransformedText
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.core.ScreenLink
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive

/**
 * 입력창 링크 라벨(집주인 지시 LEADER-664 — Slack·GitHub 입력창처럼). 글(form 값)은 원래 URL 그대로 두고,
 * 화면에만 URL 자리에 짧은 라벨을 칩으로 그린다([LinkLabels]). 그래서 고르기·복사·보내기는 원래 URL이다.
 * 칩은 한 덩어리다: 커서는 칩 안에 들어가지 않고, 칩 글자 하나를 지우면 링크 전체가 지워진다([keepLinksWhole]).
 */
internal class ComposerLink(val start: Int, val end: Int, val url: String, val label: String)

// URL은 ASCII만 — 링크 바로 뒤에 붙여 쓴 한글("…UP-10왜")이 링크로 먹히지 않게. 끝의 문장부호는 링크가 아니다.
// 앞 갈래: 이름을 단 앱 안 링크 `[이름](moonlet://…)` — 답 참조(LEADER-754 [인용])가 이 꼴이라 칩 라벨이 글 안에 있다(`)`는 주소에 없다).
private val LinkPattern = Regex("""\[([^\]\n]*)\]\((moonlet://[!-(*-~]+)\)|(?:https?|moonlet)://[!-~]+""")
private const val TrailingPunct = ".,;:!?)]}>'\""

internal fun composerLinks(text: String): List<ComposerLink> = LinkPattern.findAll(text).mapNotNull { m ->
    m.groups[2]?.let { named ->
        return@mapNotNull ComposerLink(m.range.first, m.range.last + 1, named.value, m.groupValues[1].trim().ifEmpty { linkLabel(named.value) })
    }
    val url = m.value.trimEnd { it in TrailingPunct }
    if (url.substringAfter("://").isEmpty()) null
    else ComposerLink(m.range.first, m.range.first + url.length, url, linkLabel(url))
}.toList()

/**
 * 링크를 알아볼 수 있는 짧은 이름으로:
 * - GitHub PR·issue `https://github.com/<o>/<레포>/pull/123` → `<레포>#123`
 * - tf 티켓 `moonlet://tf/moonlet.LEADER-618` → `LEADER-618` · 그리핀 대화 `moonlet://griffin/12` → `그리핀 대화 #12`(서버 글 안 이름과 같게)
 * - 그 밖은 도메인+경로(길면 줄임)
 */
internal fun linkLabel(url: String): String {
    val scheme = url.substringBefore("://")
    val path = url.substringAfter("://").substringBefore('?').substringBefore('#')
    if (scheme == "moonlet") {
        // 경로형(moonlet://griffin/12 · moonlet://tf/moonlet.LEADER-646, LEADER-661)과 옛 꼴을 앱이 여는 그대로 푼다
        val link = ScreenLink.parse(url)
        when (link?.route) {
            "tf/ticket" -> (link.params["t"] ?: link.params["id"])?.let { return it.substringAfter('.') }
            "admin.cc/session" -> link.params["s"]?.let { return "그리핀 대화 #$it" }
        }
        return shorten(path.trimEnd('/'))
    }
    val host = path.substringBefore('/').removePrefix("www.")
    val parts = path.substringAfter('/', "").split('/').filter { it.isNotEmpty() }
    if (host == "github.com" && parts.size >= 4 && parts[2] in setOf("pull", "issues") && parts[3].all { it.isDigit() }) {
        return "${parts[1]}#${parts[3]}"
    }
    return shorten(if (parts.isEmpty()) host else "$host/${parts.joinToString("/")}")
}

private const val LabelMax = 32

private fun shorten(s: String): String = if (s.length <= LabelMax) s else s.take(LabelMax - 1) + "…"

// 칩 양옆 숨 쉴 자리 — 라벨 앞뒤에 얇은 칸을 하나씩 둔다(배경이 글자에 붙지 않게).
private const val Pad = " "

/** 화면에만 URL을 칩 라벨로 바꿔 그린다. 칩 자리(그린 글 기준)는 [chips]. */
internal class LinkLabels(private val links: List<ComposerLink>, private val color: Color) : VisualTransformation {
    /** 그린 글에서 칩(앞뒤 얇은 칸 포함) 자리와 그 링크. */
    val chips = mutableListOf<Pair<IntRange, ComposerLink>>()

    override fun filter(text: AnnotatedString): TransformedText {
        chips.clear()
        if (links.isEmpty()) return TransformedText(text, OffsetMapping.Identity)
        // 원래 글의 경계 → 그린 글의 경계. 링크 안 오프셋은 링크 끝(칩 뒤)으로 보낸다.
        val out = buildAnnotatedString {
            var at = 0
            links.forEach { l ->
                append(text.subSequence(at, l.start))
                val from = length
                append(Pad)
                withStyle(SpanStyle(color = color, fontWeight = FontWeight.Medium)) { append(l.label) }
                append(Pad)
                chips += (from until length) to l
                at = l.end
            }
            append(text.subSequence(at, text.length))
        }
        val mapping = object : OffsetMapping {
            override fun originalToTransformed(offset: Int): Int {
                var shift = 0
                for ((range, l) in chips) {
                    if (offset <= l.start) break
                    if (offset < l.end) return range.last + 1
                    shift += (range.last + 1 - range.first) - (l.end - l.start)
                }
                return offset + shift
            }

            override fun transformedToOriginal(offset: Int): Int {
                var shift = 0
                for ((range, l) in chips) {
                    if (offset <= range.first) break
                    if (offset <= range.last) return if (offset - range.first <= (range.last - range.first) / 2) l.start else l.end
                    shift += (range.last + 1 - range.first) - (l.end - l.start)
                }
                return offset - shift
            }
        }
        return TransformedText(out, mapping)
    }
}

/**
 * 링크를 한 덩어리로 지킨다. [old] → [new] 바뀜이
 * - 링크 일부만 지웠으면(칩 바로 뒤 Backspace, 앞 Delete, 키보드 지우기) 그 링크 전체를 지운다.
 * - 커서·선택 끝이 링크 안에 들어오면 링크 경계로 옮긴다.
 */
internal fun keepLinksWhole(old: TextFieldValue, new: TextFieldValue): TextFieldValue {
    var v = new
    if (new.text.length < old.text.length) {
        val links = composerLinks(old.text)
        // 앞뒤로 같은 글을 걷어 지운 자리 [a, b)를 찾는다
        var a = 0
        while (a < new.text.length && old.text[a] == new.text[a]) a++
        var tail = 0
        while (tail < new.text.length - a && old.text[old.text.length - 1 - tail] == new.text[new.text.length - 1 - tail]) tail++
        val b = old.text.length - tail
        val inserted = new.text.substring(a, new.text.length - tail)
        val hit = links.filter { it.start < b && a < it.end && !(a <= it.start && it.end <= b) }
        if (hit.isNotEmpty()) {
            val from = minOf(a, hit.minOf { it.start })
            val to = maxOf(b, hit.maxOf { it.end })
            val text = old.text.substring(0, from) + inserted + old.text.substring(to)
            v = TextFieldValue(text, TextRange(from + inserted.length))
        }
    } else if (new.text.length > old.text.length && new.selection.collapsed && new.composition == null) {
        // 칩 바로 뒤에 영문·숫자를 붙여 치면 URL에 먹힌다 — 사이에 빈칸 하나를 넣는다(한글은 URL이 아니라 그대로).
        // 키보드가 글자를 조합하는 중(composition — 폰 키보드)이면 글을 바꾸지 않는다: 바꾸면 키보드가 다시 시작해 친 글자가 사라진다
        // (에뮬레이터 Gboard에서 "why"가 " y"가 됨). 폰에서 칩 바로 뒤로 오는 길(이어 얘기하기)은 서버가 링크 뒤에 빈칸을 둔다.
        val at = new.selection.start - (new.text.length - old.text.length)
        val first = new.text.getOrNull(at)
        if (first != null && first in '!'..'~' && first !in TrailingPunct && composerLinks(old.text).any { it.end == at } &&
            new.text.regionMatches(0, old.text, 0, at)) {
            v = TextFieldValue(new.text.substring(0, at) + " " + new.text.substring(at), TextRange(new.selection.start + 1),
                new.composition?.let { TextRange(it.start + 1, it.end + 1) })
        }
    }
    val links = composerLinks(v.text)
    fun snap(o: Int, oldO: Int): Int {
        val l = links.firstOrNull { it.start < o && o < it.end } ?: return o
        return if (oldO <= l.start) l.end else if (oldO >= l.end) l.start else l.end
    }
    val s = snap(v.selection.start, old.selection.start)
    val e = snap(v.selection.end, old.selection.end)
    return if (s == v.selection.start && e == v.selection.end) v else v.copy(selection = TextRange(s, e))
}

/**
 * 입력창 글 상태. form 값은 원래 글(String)이고 이 상태는 선택(커서)까지 든다.
 * 바깥에서 글이 바뀌면(서버가 채운 링크·초안, 보내고 빈 칸) 커서를 글 끝에 둔다 — 예전 BasicTextField(String)은
 * 처음 만든 선택(0)을 그대로 써서, 이어 얘기하기 링크 앞에 커서가 놓였다(LEADER-664).
 */
@Composable
internal fun rememberComposerText(id: String, scope: RenderScope): Pair<TextFieldValue, (TextFieldValue) -> Unit> {
    val value = scope.form[id]?.text.orEmpty()
    var local by remember { mutableStateOf(TextFieldValue(value, TextRange(value.length))) }
    if (local.text != value) local = TextFieldValue(value, TextRange(value.length))
    return local to { next ->
        val kept = keepLinksWhole(local, next)
        local = kept
        if (kept.text != value) scope.onEdit(id, JsonPrimitive(kept.text))
    }
}

/** 칩 배경(둥근 면)을 글 뒤에 그린다. [layout]은 그린 글의 배치. */
internal fun Modifier.linkChips(labels: LinkLabels, layout: () -> TextLayoutResult?, fill: Color): Modifier = drawBehind {
    val l = layout() ?: return@drawBehind
    val n = l.layoutInput.text.length
    labels.chips.forEach { (range, _) ->
        if (range.last >= n) return@forEach
        val box = l.getPathForRange(range.first, range.last + 1).getBounds()
        val r = Rect(box.left, box.top + 1.dp.toPx(), box.right, box.bottom - 1.dp.toPx())
        val outline = RoundedCornerShape(6.dp).createOutline(r.size, layoutDirection, this)
        translate(r.left, r.top) { drawOutline(outline, fill) }
    }
}

/** 칩을 누르면 원래 링크를 연다(앱 안 화면이면 그 화면, 아니면 브라우저 — 화면의 open_url과 같다). */
internal fun Modifier.openLinkChips(labels: LinkLabels, layout: () -> TextLayoutResult?, scope: RenderScope): Modifier =
    openLinkChips(labels, layout) { url -> scope.onCommands(listOf(JsonObject(mapOf("type" to JsonPrimitive("open_url"), "url" to JsonPrimitive(url))))) }

/** 칩을 누르면 [onOpen](원래 링크 주소). */
internal fun Modifier.openLinkChips(labels: LinkLabels, layout: () -> TextLayoutResult?, onOpen: (String) -> Unit): Modifier =
    pointerInput(labels, onOpen) {
        awaitEachGesture {
            val down = awaitFirstDown(requireUnconsumed = false, pass = PointerEventPass.Initial)
            val up = waitForUpOrCancellation(PointerEventPass.Initial) ?: return@awaitEachGesture
            if ((up.position - down.position).getDistance() > viewConfiguration.touchSlop) return@awaitEachGesture
            val l = layout() ?: return@awaitEachGesture
            val hit = labels.chips.firstOrNull { (range, _) ->
                range.last < l.layoutInput.text.length && l.getPathForRange(range.first, range.last + 1).getBounds().contains(up.position)
            } ?: return@awaitEachGesture
            onOpen(hit.second.url)
        }
    }
