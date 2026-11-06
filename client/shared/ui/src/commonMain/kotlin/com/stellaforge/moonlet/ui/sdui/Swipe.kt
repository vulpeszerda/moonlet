package com.stellaforge.moonlet.ui.sdui

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.LocalContentColor
import androidx.compose.material3.SwipeToDismissBox
import androidx.compose.material3.SwipeToDismissBoxValue
import androidx.compose.material3.Text
import androidx.compose.material3.rememberSwipeToDismissBoxState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.input.pointer.isSecondaryPressed
import androidx.compose.ui.input.pointer.pointerInput
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.theme.Space
import kotlinx.coroutines.delay
import kotlinx.serialization.json.JsonObject

/** 밀어서 실행한 뒤 줄이 화면에서 빠지기를 기다리는 시간. 그 안에 다시 그려지지 않으면(실패 등) 줄을 제자리로 돌린다. */
private const val SWIPE_SETTLE_MS = 3000L

/**
 * list_item `swipe`(렌더러 13, DV-484): 줄을 왼쪽으로 끝까지 밀면 명령을 실행한다. 민 자리 뒤에는 아이콘·글이 보인다.
 * 데스크톱(마우스)은 우클릭 메뉴에 같은 항목을 둔다 — 휴대폰에서는 오른쪽 버튼이 없어 메뉴가 뜨지 않는다.
 * 되돌리기는 명령 결과(서버 toast의 [되돌리기])가 맡는다.
 */
@Composable
internal fun SwipeAction(swipe: JsonObject?, scope: RenderScope, content: @Composable () -> Unit) {
    if (swipe == null || swipe.commands("action").isEmpty()) return content()
    // 줄마다 따로 기억한다: 밀어 보관한 줄이 빠지면 아래 줄이 그 자리에 오는데, 민 상태를 물려받지 않게.
    key(swipe.toString()) { SwipeBox(swipe, scope, content) }
}

@Composable
private fun SwipeBox(swipe: JsonObject, scope: RenderScope, content: @Composable () -> Unit) {
    val commands = swipe.commands("action")
    val label = swipe.str("label").orEmpty()
    val c = MoonletTheme.colors
    val press = rememberPress(scope)
    val state = rememberSwipeToDismissBoxState()
    var menu by remember { mutableStateOf(false) }
    LaunchedEffect(state.currentValue) {
        if (state.currentValue != SwipeToDismissBoxValue.EndToStart) return@LaunchedEffect
        press.click(commands)
        delay(SWIPE_SETTLE_MS) // 성공하면 줄이 빠지며 이 일도 취소된다
        state.reset()
    }
    Box(
        Modifier.pointerInput(Unit) {
            awaitPointerEventScope {
                while (true) {
                    val e = awaitPointerEvent()
                    if (e.type == PointerEventType.Press && e.buttons.isSecondaryPressed) {
                        e.changes.forEach { it.consume() }
                        menu = true
                    }
                }
            }
        },
    ) {
        SwipeToDismissBox(
            state = state,
            enableDismissFromStartToEnd = false,
            backgroundContent = {
                Row(
                    Modifier.fillMaxSize().background(c.accentSoft).padding(horizontal = Space.XL),
                    horizontalArrangement = Arrangement.spacedBy(Space.SM, Alignment.End),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    CompositionLocalProvider(LocalContentColor provides c.onAccentSoft) {
                        swipe.obj("icon")?.let { UiNode(it, scope) }
                        Text(label, color = c.onAccentSoft)
                    }
                }
            },
        ) {
            Box(Modifier.background(c.surface)) { content() }
        }
        DropdownMenu(expanded = menu, onDismissRequest = { menu = false }) {
            DropdownMenuItem(
                text = { Text(label) },
                leadingIcon = swipe.obj("icon")?.let { { UiNode(it, scope) } },
                onClick = { menu = false; press.click(commands) },
            )
        }
    }
}
