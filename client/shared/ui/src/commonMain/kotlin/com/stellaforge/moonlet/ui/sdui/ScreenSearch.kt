package com.stellaforge.moonlet.ui.sdui

import androidx.compose.animation.core.FastOutSlowInEasing
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.tween
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.Stable
import androidx.compose.runtime.compositionLocalOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.lerp
import androidx.compose.ui.input.key.Key
import androidx.compose.ui.input.key.KeyEventType
import androidx.compose.ui.input.key.key
import androidx.compose.ui.input.key.onPreviewKeyEvent
import androidx.compose.ui.input.key.type
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.platform.LocalSoftwareKeyboardController
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.lerp
import com.stellaforge.moonlet.ui.common.LocalChromeVisibility
import com.stellaforge.moonlet.ui.common.keyboardInsets
import com.stellaforge.moonlet.ui.common.safeBottom
import com.stellaforge.moonlet.ui.components.RoundIconButton
import com.stellaforge.moonlet.ui.components.floatingEdge
import com.stellaforge.moonlet.ui.components.floatingShadow
import com.stellaforge.moonlet.ui.theme.MoonletIcons
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.theme.Space
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive

/*
 * 화면 search(렌더러 15, DV-570 — Claude 앱 Code 세션 목록 모양): 왼쪽 아래 둥근 돋보기 버튼 → 누르면 아래에 거르기 칸 + [X].
 * 거르기는 앱 안에서만 한다(서버를 다시 부르지 않는다): 노드의 `filter`(서버가 넣은 찾을 글 — 세션 제목·레포·브랜치 등)에
 * 쓴 낱말이 모두 들어 있는 노드만 남긴다. 본문 덩이는 맞는 노드를 하나라도 품은 것만 남고, 덩이 안의 맞지 않는 노드는 그리지 않는다.
 * 렌더러 16(DV-577): search에 `action`이 있으면 입력을 멈춘 뒤 그 액션을 args {q}로 불러, 서버만 아는 글(그리핀 대화 내용)로도 찾는다.
 * 결과 명령 search_hits의 `hits`(search_key → 맞은 글 조각)에 든 노드도 남고, 그 조각을 낱말을 칠해 줄 아래에 보여 준다.
 */

/** 입력을 이만큼 멈추면 서버에 찾기를 묻는다 — 한 글자마다 묻지 않게. */
internal const val SEARCH_DELAY_MS = 300L

/** 서버가 낱말 [words]로 찾은 것(렌더러 16): search_key → 맞은 글 조각. */
internal data class SearchHits(val words: List<String>, val snippets: Map<String, String>)

/** 지금 거르는 것: 낱말과 서버가 찾은 노드. 낱말이 비었으면 거르지 않는다. */
internal data class SearchFilter(val words: List<String> = emptyList(), val hits: Map<String, String> = emptyMap())

/** 화면 하나의 거르기 상태. 화면(UiEntry)마다 따로 두어 세션에 들어갔다 돌아와도 거른 목록 그대로다. */
@Stable
internal class ScreenSearchState(open: Boolean = false, query: String = "", hits: SearchHits? = null) {
    var open by mutableStateOf(open)
    var query by mutableStateOf(query)
    var hits by mutableStateOf(hits)

    /** 거를 낱말(소문자). 칸이 닫혔거나 비었으면 빈 목록 = 거르지 않음. */
    val words: List<String> get() = if (open) filterWords(query) else emptyList()

    /**
     * 지금 낱말과 서버 결과. 결과는 지금 낱말로 받은 것, 또는 낱말을 더 써 넣는 중이면(결과가 줄기만 한다) 앞 낱말로 받은 것을 쓴다 —
     * 한 글자 더 칠 때마다 대화로 찾은 줄이 사라졌다 다시 나오지 않게. 다른 말로 바꾸면 새 결과가 올 때까지 filter로만 거른다.
     */
    val filter: SearchFilter get() {
        val w = words
        if (w.isEmpty()) return SearchFilter()
        val h = hits?.takeIf { it.words.isNotEmpty() && w.size >= it.words.size && it.words.indices.all { i -> it.words[i] in w[i] } }
        return SearchFilter(w, h?.snippets.orEmpty())
    }

    fun close() {
        open = false
        query = ""
        hits = null
    }
}

internal fun filterWords(query: String): List<String> = query.lowercase().split(Regex("\\s+")).filter { it.isNotEmpty() }

/** 지금 거르는 것. 낱말이 비었으면 거르지 않는다. */
internal val LocalSearchFilter = compositionLocalOf { SearchFilter() }

/**
 * 이 노드가 `filter`를 가졌고 낱말이 모두 그 안에 있는가, 또는 서버가 찾은 노드(search_key)인가.
 * `filter`가 없으면 null(거르기 대상이 아님).
 */
internal fun JsonObject.filterMatch(filter: SearchFilter): Boolean? {
    val text = (this["filter"] as? JsonPrimitive)?.content?.lowercase() ?: return null
    return filter.words.all { it in text } || searchSnippet(filter) != null
}

/** 거르는 동안 이 노드를 숨기는가: 낱말이 있고 `filter`가 맞지 않는다. */
internal fun JsonObject.hiddenBy(filter: SearchFilter): Boolean = filter.words.isNotEmpty() && filterMatch(filter) == false

/** 서버가 대화 내용으로 찾은 이 노드의 글 조각(렌더러 16). 없으면 null. */
internal fun JsonObject.searchSnippet(filter: SearchFilter): String? =
    (this["search_key"] as? JsonPrimitive)?.content?.let { filter.hits[it] }

/** 본문 덩이가 거르기에 남는가: 맞는 노드를 하나라도 품었다. `filter` 노드가 없는 덩이(머리글·보관함 줄 등)는 거르는 동안 숨는다. */
internal fun JsonObject.keepsFor(filter: SearchFilter): Boolean =
    filterMatch(filter) ?: values.any { it.keepsFor(filter) }

private fun JsonElement.keepsFor(filter: SearchFilter): Boolean = when (this) {
    is JsonObject -> keepsFor(filter)
    is JsonArray -> any { it.keepsFor(filter) }
    else -> false
}

/** [text]에서 낱말 [words]가 나온 자리(대소문자 무시)를 [style]로 칠한다 — 찾은 글 조각에서 맞은 곳을 보이게. */
internal fun highlightWords(text: String, words: List<String>, style: SpanStyle): AnnotatedString = buildAnnotatedString {
    append(text)
    val lower = text.lowercase()
    for (w in words) {
        var i = lower.indexOf(w)
        while (i >= 0) {
            addStyle(style, i, i + w.length)
            i = lower.indexOf(w, i + w.length)
        }
    }
}

/** 펼치고 접는 시간(ms). 키보드가 올라오는 시간(약 250ms)과 맞춰 둘이 함께 움직인다(DV-576). */
internal const val SEARCH_ANIM_MS = 250

private val BUTTON = 56.dp

/**
 * 왼쪽 아래 돋보기 버튼(닫힘) 또는 거르기 칸 + [X](열림). 열면 칸에 포커스·키보드, [X]는 글을 지우고 닫는다.
 * 버튼과 칸은 같은 둥근 면 하나다: 열면 그 면이 버튼 자리에서 오른쪽으로 넓어지며 글칸·[X]가 서서히 나타나고, 닫으면 거꾸로(DV-576).
 */
@Composable
internal fun ScreenSearch(search: JsonObject, state: ScreenSearchState, modifier: Modifier = Modifier) {
    val c = MoonletTheme.colors
    val t by animateFloatAsState(if (state.open) 1f else 0f, tween(SEARCH_ANIM_MS, easing = FastOutSlowInEasing), label = "search")
    val shown = state.open || t > 0f
    val field = remember { FocusRequester() }
    val keyboard = LocalSoftwareKeyboardController.current
    val focus = LocalFocusManager.current
    LaunchedEffect(state.open) {
        if (!state.open) return@LaunchedEffect
        field.requestFocus()
        keyboard?.show() // 포커스만으로 키보드가 안 뜨는 기기가 있어 함께 부른다(composer autofocus와 같이)
    }
    val close = {
        focus.clearFocus()
        state.close()
    }
    BoxWithConstraints(modifier.fillMaxWidth()) {
        Surface(
            modifier = Modifier.align(Alignment.CenterStart).width(lerp(BUTTON, maxWidth - BUTTON - Space.SM, t)).height(BUTTON)
                .floatingShadow(CircleShape, c.isDark)
                // 누르기는 닫혔을 때만 붙인다. 열린 뒤에도 남겨 두면(끄기만 하면) 누른 자리·포커스 밝기가 칸 위에 그대로 남는다
                .then(if (state.open) Modifier else Modifier.clip(CircleShape).clickable { state.open = true }
                    .testTag("search-open").semantics { contentDescription = "찾기" }),
            shape = CircleShape, color = c.surfaceRaised, contentColor = c.text, border = floatingEdge(c),
        ) {
            // 닫힘의 24dp 돋보기는 56dp 버튼 한가운데(왼쪽 16dp = Space.LG) — 열린 칸의 돋보기 자리와 같아 펼치는 동안 제자리에 있다
            Row(Modifier.padding(start = Space.LG, end = Space.LG * t), horizontalArrangement = Arrangement.spacedBy(Space.SM), verticalAlignment = Alignment.CenterVertically) {
                Icon(MoonletIcons.Search, contentDescription = null, tint = lerp(c.text, c.textMuted, t), modifier = Modifier.size(lerp(24.dp, 22.dp, t)))
                if (shown) {
                    val textStyle = MaterialTheme.typography.bodyLarge.copy(color = c.text)
                    BasicTextField(
                        value = state.query,
                        onValueChange = { state.query = it },
                        modifier = Modifier.weight(1f).alpha(t).testTag("search-field").focusRequester(field)
                            // 데스크톱: Esc로 닫는다
                            .onPreviewKeyEvent { if (it.key == Key.Escape && it.type == KeyEventType.KeyDown) { close(); true } else false },
                        enabled = state.open,
                        textStyle = textStyle,
                        cursorBrush = SolidColor(c.accent),
                        singleLine = true,
                        keyboardOptions = KeyboardOptions(imeAction = ImeAction.Search),
                        keyboardActions = KeyboardActions(onSearch = { keyboard?.hide() }),
                        decorationBox = { inner ->
                            Box {
                                if (state.query.isEmpty()) Text(search.str("placeholder") ?: "찾기", style = textStyle, color = c.textMuted, maxLines = 1)
                                inner()
                            }
                        },
                    )
                }
            }
        }
        if (shown) {
            RoundIconButton(MoonletIcons.Close, "찾기 닫기", onClick = close, enabled = state.open,
                modifier = Modifier.align(Alignment.CenterEnd).testTag("search-close")
                    // 흐리게(alpha)는 쓰지 않는다 — 판 한 장으로 흐려지며 버튼 밖 그림자가 네모로 잘린다. 크기만 0에서 키운다
                    .graphicsLayer { scaleX = t; scaleY = t },
                floating = true, size = BUTTON, iconSize = 24.dp)
        }
    }
}

/**
 * 거르기(닫힌 버튼·열린 칸) 아래 여백 — 키보드와 함께 움직이게 한다(DV-576).
 * 키보드가 올라오기 시작하면 화면 틀이 탭 바를 한 번에 치워 [barInset]이 0으로 떨어진다. 그대로 쓰면 칸이 탭 바 높이만큼
 * 툭 내려갔다가 키보드를 따라 올라온다. 그래서 탭 바가 있던 높이를 기억해 두고, 키보드가 버튼 자리(아래에서 [Space.LG] + 탭 바)를
 * 넘기 전까지는 그 자리에 머물고, 넘으면 키보드 바로 위([Space.SM])를 따라간다.
 * 앱 뿌리의 imePadding이 본문을 이미 키보드 위에서 끝내므로, 화면에서 같은 자리가 되게 키보드 높이만큼 여백에서 뺀다.
 * 탭 바가 스크롤로 숨으면 버튼 자리도 같이 내려가 내비게이션 바 위 [Space.LG]에서 멈춘다(LEADER-778, 스낵바·입력창과 같다).
 */
@Composable
internal fun searchBottom(barInset: Dp): Dp {
    val bar = remember { arrayOf(barInset) }
    if (barInset > 0.dp) bar[0] = barInset
    val ime = with(LocalDensity.current) { keyboardInsets.getBottom(this).toDp() }
    val hidden = LocalChromeVisibility.current?.hidden ?: 0f
    return searchBottom(composerBottom(barInset), maxOf(bar[0] * (1f - hidden), safeBottom), ime)
}

/** [lift] = 지금 탭 바·내비게이션 바 몫(composerBottom), [bar] = 탭 바가 있던 높이, [ime] = 키보드 높이. */
internal fun searchBottom(lift: Dp, bar: Dp, ime: Dp): Dp = maxOf(lift + Space.SM, Space.LG + bar - ime)
