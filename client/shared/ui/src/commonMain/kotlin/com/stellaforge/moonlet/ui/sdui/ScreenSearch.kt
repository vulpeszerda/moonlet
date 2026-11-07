package com.stellaforge.moonlet.ui.sdui

import androidx.compose.animation.core.FastOutSlowInEasing
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.tween
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.ime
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
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.lerp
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
 */

/** 화면 하나의 거르기 상태. 화면(UiEntry)마다 따로 두어 세션에 들어갔다 돌아와도 거른 목록 그대로다. */
@Stable
internal class ScreenSearchState(open: Boolean = false, query: String = "") {
    var open by mutableStateOf(open)
    var query by mutableStateOf(query)

    /** 거를 낱말(소문자). 칸이 닫혔거나 비었으면 빈 목록 = 거르지 않음. */
    val words: List<String> get() = if (open) filterWords(query) else emptyList()

    fun close() {
        open = false
        query = ""
    }
}

internal fun filterWords(query: String): List<String> = query.lowercase().split(Regex("\\s+")).filter { it.isNotEmpty() }

/** 지금 거르는 낱말. 비었으면 거르지 않는다. */
internal val LocalFilterWords = compositionLocalOf { emptyList<String>() }

/** 이 노드가 `filter`를 가졌고 낱말이 모두 그 안에 있는가. `filter`가 없으면 null(거르기 대상이 아님). */
internal fun JsonObject.filterMatch(words: List<String>): Boolean? {
    val text = (this["filter"] as? JsonPrimitive)?.content?.lowercase() ?: return null
    return words.all { it in text }
}

/** 본문 덩이가 거르기에 남는가: 맞는 노드를 하나라도 품었다. `filter` 노드가 없는 덩이(머리글·보관함 줄 등)는 거르는 동안 숨는다. */
internal fun JsonObject.keepsFor(words: List<String>): Boolean =
    filterMatch(words) ?: values.any { it.keepsFor(words) }

private fun JsonElement.keepsFor(words: List<String>): Boolean = when (this) {
    is JsonObject -> keepsFor(words)
    is JsonArray -> any { it.keepsFor(words) }
    else -> false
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
 */
@Composable
internal fun searchBottom(barInset: Dp): Dp {
    val bar = remember { arrayOf(barInset) }
    if (barInset > 0.dp) bar[0] = barInset
    val ime = with(LocalDensity.current) { WindowInsets.ime.getBottom(this).toDp() }
    return searchBottom(composerBottom(barInset), bar[0], ime)
}

/** [lift] = 지금 탭 바·내비게이션 바 몫(composerBottom), [bar] = 탭 바가 있던 높이, [ime] = 키보드 높이. */
internal fun searchBottom(lift: Dp, bar: Dp, ime: Dp): Dp = maxOf(lift + Space.SM, Space.LG + bar - ime)
