package com.stellaforge.moonlet.ui.sdui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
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
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.input.key.Key
import androidx.compose.ui.input.key.KeyEventType
import androidx.compose.ui.input.key.key
import androidx.compose.ui.input.key.onPreviewKeyEvent
import androidx.compose.ui.input.key.type
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.platform.LocalSoftwareKeyboardController
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.unit.dp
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

/** 왼쪽 아래 돋보기 버튼(닫힘) 또는 거르기 칸 + [X](열림). 열면 칸에 포커스·키보드, [X]는 글을 지우고 닫는다. */
@Composable
internal fun ScreenSearch(search: JsonObject, state: ScreenSearchState, modifier: Modifier = Modifier) {
    val c = MoonletTheme.colors
    if (!state.open) {
        RoundIconButton(MoonletIcons.Search, "찾기", onClick = { state.open = true }, modifier = modifier.testTag("search-open"),
            floating = true, size = 56.dp, iconSize = 24.dp)
        return
    }
    val field = remember { FocusRequester() }
    val keyboard = LocalSoftwareKeyboardController.current
    val focus = LocalFocusManager.current
    LaunchedEffect(Unit) {
        field.requestFocus()
        keyboard?.show() // 포커스만으로 키보드가 안 뜨는 기기가 있어 함께 부른다(composer autofocus와 같이)
    }
    val close = {
        focus.clearFocus()
        state.close()
    }
    Row(modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(Space.SM), verticalAlignment = Alignment.CenterVertically) {
        Surface(
            Modifier.weight(1f).height(56.dp).floatingShadow(CircleShape, c.isDark),
            shape = CircleShape, color = c.surfaceRaised, contentColor = c.text, border = floatingEdge(c),
        ) {
            Row(Modifier.padding(horizontal = Space.LG), horizontalArrangement = Arrangement.spacedBy(Space.SM), verticalAlignment = Alignment.CenterVertically) {
                Icon(MoonletIcons.Search, contentDescription = null, tint = c.textMuted, modifier = Modifier.size(22.dp))
                val textStyle = MaterialTheme.typography.bodyLarge.copy(color = c.text)
                BasicTextField(
                    value = state.query,
                    onValueChange = { state.query = it },
                    modifier = Modifier.weight(1f).testTag("search-field").focusRequester(field)
                        // 데스크톱: Esc로 닫는다
                        .onPreviewKeyEvent { if (it.key == Key.Escape && it.type == KeyEventType.KeyDown) { close(); true } else false },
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
        RoundIconButton(MoonletIcons.Close, "찾기 닫기", onClick = close, modifier = Modifier.testTag("search-close"),
            floating = true, size = 56.dp, iconSize = 24.dp)
    }
}
