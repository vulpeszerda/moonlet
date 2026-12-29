package com.stellaforge.moonlet.ui.chat

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.Immutable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.Stable
import androidx.compose.runtime.compositionLocalOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.platform.LocalSoftwareKeyboardController
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.input.key.Key
import androidx.compose.ui.input.key.KeyEventType
import androidx.compose.ui.input.key.isShiftPressed
import androidx.compose.ui.input.key.key
import androidx.compose.ui.input.key.onPreviewKeyEvent
import androidx.compose.ui.input.key.type
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.input.ImeAction
import com.stellaforge.moonlet.core.chat.ChatItem
import com.stellaforge.moonlet.ui.components.floatingEdge
import com.stellaforge.moonlet.ui.components.floatingShadow
import com.stellaforge.moonlet.ui.theme.IconSize
import com.stellaforge.moonlet.ui.theme.MoonletIcons
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.theme.Radius
import com.stellaforge.moonlet.ui.theme.Space

/*
 * 대화 안 찾기(집주인 지시 LEADER-724 3, 브라우저·Claude 앱의 "대화에서 찾기"와 같은 결): 상단 바 돋보기 → 대화 위에 뜬 찾기 칸.
 * 받아 둔 대화 줄([이전 보기]로 받은 것까지)에서 쓴 글이 든 줄을 찾고, 가장 최근 것부터 그 줄로 스크롤한다. ↑ 더 앞 · ↓ 더 뒤.
 * 맞은 글자는 모든 줄에서 옅게, 지금 고른 줄에서는 진하게 칠한다. 찾는 일은 앱 안에서만 한다(서버를 부르지 않는다).
 */

/** 찾기 칸 상태. 세션 화면 상태([ChatSession.find])에 붙어 다른 탭에 갔다 와도 그대로다. */
@Stable
internal class ChatFind {
    var open by mutableStateOf(false)
    var query by mutableStateOf("")

    /** 지금 고른 맞은 줄의 key. */
    var at by mutableStateOf<String?>(null)

    /** 찾기 칸에 포커스를 달라는 횟수 — ⌘/Ctrl+F(LEADER-724 4)가 올린다. 이미 열려 있어도 칸으로 간다. */
    var focusAsks by mutableStateOf(0)

    /** 낱말을 고른 횟수. 글 읽기 화면은 이것이 바뀔 때마다 그 줄로 간다 — 하나뿐인 낱말을 다시 골라도(issue #1209). */
    var picks by mutableStateOf(0)
        private set

    fun pick(key: String?) {
        at = key
        picks++
    }

    fun close() {
        open = false
        query = ""
        at = null
    }

    /**
     * 맞은 줄 [hits] 안에서 [dir](-1 앞 · +1 뒤)만큼 옮긴다. 끝에 닿으면 반대 끝으로 돈다.
     * 고른 줄이 없으면 맨 끝 줄로, [next](읽는 자리 뒤의 첫 줄 번호)가 있으면 거기(뒤)나 그 앞 줄(앞)로.
     */
    fun step(hits: List<String>, dir: Int, next: Int? = null) {
        if (hits.isEmpty()) return
        val i = hits.indexOf(at)
        pick(hits[when {
            i >= 0 -> (i + dir).mod(hits.size)
            next == null -> hits.lastIndex
            else -> (if (dir > 0) next else next - 1).mod(hits.size)
        }])
    }
}

/** 찾을 글: 앞뒤 빈칸을 떼고 글자마다 소문자로(글자 수가 바뀌지 않게 — 칠할 자리를 맞추려고). */
internal fun findWord(query: String): String = query.trim().map { it.lowercaseChar() }.joinToString("")

/** 이 줄에서 찾는 글 — 화면에 보이는 글과 같다(도구 묶음은 접혀 있어도 안의 줄까지). */
internal fun ChatItem.findText(): String = when (type) {
    "user" -> text.orEmpty()
    "answer" -> doc.plainText()
    "tools" -> (listOf(title) + lines.map { it.text }).joinToString("\n")
    "error", "line", "tf_notice" -> text.orEmpty()
    "file" -> name
    "todos" -> items.joinToString("\n") { it.text }
    "tf_ticket" -> "$head\n$title"
    "tf_ask" -> listOfNotNull(title, question).joinToString("\n")
    "ask" -> listOfNotNull(question, text).joinToString("\n")
    else -> ""
}

/** [word]가 든 줄의 key(위에서 아래 순서). [word]가 비면 없음. */
internal fun findHits(items: List<ChatItem>, word: String): List<String> =
    if (word.isEmpty()) emptyList() else items.filter { word in findWord(it.findText()) }.map { it.key }

/** 줄 하나에 내려 주는 찾기 표시: 칠할 글과 이 줄이 지금 고른 줄인지. */
@Immutable
internal data class FindMark(val word: String = "", val current: Boolean = false)

internal val LocalFindMark = compositionLocalOf { FindMark() }

/**
 * [text]에서 [word]가 나온 자리를 [style]로 칠한다(대소문자 무시). 한글 줄바꿈 묶음 글자(WORD JOINER, keepWords)는 건너 맞춘다 —
 * 그리는 글에는 그 글자가 끼어 있고 찾는 글에는 없다.
 */
internal fun markWord(text: AnnotatedString, word: String, style: SpanStyle): AnnotatedString {
    if (word.isEmpty()) return text
    val raw = text.text
    val at = ArrayList<Int>(raw.length)
    val plain = StringBuilder(raw.length)
    raw.forEachIndexed { i, ch ->
        if (ch != '⁠') {
            plain.append(ch.lowercaseChar())
            at += i
        }
    }
    var j = plain.indexOf(word)
    if (j < 0) return text
    return buildAnnotatedString {
        append(text)
        while (j >= 0) {
            addStyle(style, at[j], at[j + word.length - 1] + 1)
            j = plain.indexOf(word, j + word.length)
        }
    }
}

/** 이 줄의 찾기 표시대로 칠한 글. 찾는 중이 아니면 그대로. 지금 고른 줄은 `warning_bg`, 다른 맞은 줄은 `accent_soft`. */
@Composable
internal fun AnnotatedString.found(): AnnotatedString {
    val mark = LocalFindMark.current
    if (mark.word.isEmpty()) return this
    val c = MoonletTheme.colors
    val bg = if (mark.current) c.warningBg else c.accentSoft
    return remember(this, mark, bg) { markWord(this, mark.word, SpanStyle(background = bg)) }
}

@Composable
internal fun String.found(): AnnotatedString = AnnotatedString(this).found()

/**
 * 대화 위에 뜬 찾기 칸: 돋보기 · 글칸 · "3/7" · [↑ 앞] · [↓ 뒤] · [X]. 열면 글칸에 포커스.
 * 키보드: Enter = 앞(더 오래된 줄), Shift+Enter = 뒤, Esc = 닫기.
 * 닫기를 시작하면(칸이 흐려지며 올라가는 동안, issue #603) 글칸 포커스를 풀어 키보드를 내리고, 글·키·버튼을 받지 않는다.
 * 사라지는 중에 다시 열면 그대로 이어 글칸으로 간다.
 *
 * 대화는 최근 것부터 거슬러 찾지만 글은 앞에서 뒤로 읽는다(issue #1209, UP-463): [next](읽는 자리 뒤의 첫 맞은 줄 번호)를 주면
 * Enter = 뒤, Shift+Enter = 앞, 휴대폰 키보드의 검색 키 = 고른 낱말에 머물고 키보드만 내림.
 */
@Composable
internal fun FindBar(
    find: ChatFind, hits: List<String>, modifier: Modifier = Modifier, placeholder: String = "대화에서 찾기", next: (() -> Int)? = null,
) {
    val enter = if (next == null) -1 else 1
    fun step(dir: Int) = find.step(hits, dir, next?.invoke())
    val c = MoonletTheme.colors
    val type = MaterialTheme.typography
    val shape = RoundedCornerShape(Radius.LG)
    val field = remember { FocusRequester() }
    val focus = LocalFocusManager.current
    val keyboard = LocalSoftwareKeyboardController.current
    var focused by remember { mutableStateOf(false) }
    val live = find.open
    LaunchedEffect(find.focusAsks, live) {
        if (live) field.requestFocus()
        else if (focused) {
            focus.clearFocus()
            keyboard?.hide()
        }
    }
    val go = { f: () -> Unit -> if (find.open) f() }
    Surface(
        modifier.fillMaxWidth().floatingShadow(shape, c.isDark).testTag("find-bar"),
        shape = shape, color = c.surfaceRaised, contentColor = c.text, border = floatingEdge(c),
    ) {
        Row(Modifier.padding(start = Space.MD), verticalAlignment = Alignment.CenterVertically) {
            Icon(MoonletIcons.Search, contentDescription = null, tint = c.textMuted, modifier = Modifier.size(IconSize.M))
            val textStyle = type.bodyLarge.copy(color = c.text)
            BasicTextField(
                value = find.query,
                onValueChange = { if (find.open) find.query = it },
                readOnly = !live,
                modifier = Modifier.weight(1f).padding(horizontal = Space.SM).focusRequester(field)
                    .onFocusChanged { focused = it.isFocused }.testTag("find-field")
                    .onPreviewKeyEvent {
                        if (!find.open) return@onPreviewKeyEvent true // 사라지는 중 — 키를 먹고 아무것도 안 한다
                        if (it.type != KeyEventType.KeyDown) return@onPreviewKeyEvent false
                        when (it.key) {
                            Key.Escape -> find.close()
                            Key.Enter, Key.NumPadEnter -> step(if (it.isShiftPressed) -enter else enter)
                            else -> return@onPreviewKeyEvent false
                        }
                        true
                    },
                textStyle = textStyle,
                cursorBrush = SolidColor(c.accent),
                singleLine = true,
                keyboardOptions = KeyboardOptions(imeAction = ImeAction.Search),
                keyboardActions = KeyboardActions(onSearch = { go { if (next == null) step(-1) else keyboard?.hide() } }),
                decorationBox = { inner ->
                    Box {
                        if (find.query.isEmpty()) Text(placeholder, style = textStyle, color = c.textMuted, maxLines = 1)
                        inner()
                    }
                },
            )
            if (findWord(find.query).isNotEmpty()) {
                val i = hits.indexOf(find.at)
                Text(if (hits.isEmpty()) "없음" else "${i + 1}/${hits.size}", style = type.labelMedium, color = c.textMuted,
                    modifier = Modifier.testTag("find-count"))
            }
            Row(horizontalArrangement = Arrangement.spacedBy(Space.NONE)) {
                IconButton(onClick = { go { step(-1) } }, enabled = hits.isNotEmpty(), modifier = Modifier.testTag("find-prev")) {
                    Icon(MoonletIcons.ArrowUp, contentDescription = "앞에서 찾기", modifier = Modifier.size(IconSize.M))
                }
                IconButton(onClick = { go { step(1) } }, enabled = hits.isNotEmpty(), modifier = Modifier.testTag("find-next")) {
                    Icon(MoonletIcons.ArrowDown, contentDescription = "뒤에서 찾기", modifier = Modifier.size(IconSize.M))
                }
                IconButton(onClick = { go(find::close) }, modifier = Modifier.testTag("find-close")) {
                    Icon(MoonletIcons.Close, contentDescription = "찾기 닫기", modifier = Modifier.size(IconSize.M))
                }
            }
        }
    }
}
