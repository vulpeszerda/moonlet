package com.stellaforge.moonlet.ui.components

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
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.runtime.snapshotFlow
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.drawWithContent
import androidx.compose.ui.graphics.drawscope.clipRect
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.input.pointer.isSecondaryPressed
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.onSizeChanged
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.theme.Space
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.first

/** 밀어서 실행한 뒤 줄이 화면에서 빠지기를 기다리는 시간. 그 안에 다시 그려지지 않으면(실패 등) 줄을 제자리로 돌린다. */
private const val SWIPE_SETTLE_MS = 3000L

/**
 * 밀어서 실행(디자인 시스템 '밀어서 실행', DV-484): 줄을 왼쪽으로 끝까지 밀면 [onSwipe]. 민 자리 뒤에는 [icon]·[label]이 보인다.
 * 데스크톱(마우스)은 우클릭 메뉴에 같은 항목을 둔다 — 휴대폰에서는 오른쪽 버튼이 없어 메뉴가 뜨지 않는다.
 * 되돌리기는 동작 결과(알림의 [되돌리기])가 맡는다. SDUI list_item `swipe`와 그리핀 네이티브 목록(DV-877)이 같이 쓴다.
 * 줄마다 따로 기억해야 한다(부르는 쪽이 줄 key로 감싼다): 민 줄이 빠지면 아래 줄이 그 자리에 오는데, 민 상태를 물려받지 않게.
 * 실행 뒤 줄이 빠지지 않으면 [SWIPE_SETTLE_MS] 뒤에 제자리로 돌아온다. 바로 돌리려면 부르는 쪽이 key를 바꿔 새로 그린다.
 */
@Composable
fun SwipeRow(label: String, icon: (@Composable () -> Unit)?, onSwipe: () -> Unit, content: @Composable () -> Unit) {
    val c = MoonletTheme.colors
    val run by rememberUpdatedState(onSwipe)
    val state = rememberSwipeToDismissBoxState()
    var menu by remember { mutableStateOf(false) }
    var width by remember { mutableIntStateOf(0) }
    // 상태는 rememberSaveable이라 같은 key의 줄이 다시 나타나면(보관 되돌리기) 민 채로 되살아난다 — 그때는 실행하지 않고 제자리로(DV-877)
    var restored by remember { mutableStateOf(state.currentValue == SwipeToDismissBoxValue.EndToStart) }
    LaunchedEffect(state.currentValue) {
        if (state.currentValue != SwipeToDismissBoxValue.EndToStart) return@LaunchedEffect
        if (restored) {
            restored = false
            state.snapTo(SwipeToDismissBoxValue.Settled)
            return@LaunchedEffect
        }
        // currentValue는 끄는 중에도 반을 넘으면 바뀐다 — 손가락 아래에서 실행되지 않게, 줄이 끝까지 밀려 나간 뒤에 실행한다(DV-877).
        // 그 전에 되돌려 끌면 currentValue가 돌아오며 이 일도 취소된다
        snapshotFlow { width > 0 && -(runCatching { state.requireOffset() }.getOrNull() ?: 0f) >= width - 1 }.first { it }
        run()
        delay(SWIPE_SETTLE_MS) // 성공하면 줄이 빠지며 이 일도 취소된다
        state.reset()
    }
    Box(
        Modifier.onSizeChanged { width = it.width }.pointerInput(Unit) {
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
                // 줄 내용은 칠하지 않아 쉬는 모습은 화면 바탕 그대로다(surface로 칠하면 다크에서 밀 수 있는 줄만 밝은 띠, #554).
                // 그 대신 뒤 면은 밀려 드러난 자리에만 그린다
                Row(
                    Modifier.fillMaxSize().drawWithContent {
                        val shown = -(runCatching { state.requireOffset() }.getOrNull() ?: 0f)
                        if (shown > 0f) clipRect(left = size.width - shown) { drawRect(c.accentSoft); this@drawWithContent.drawContent() }
                    }.padding(horizontal = Space.XL),
                    horizontalArrangement = Arrangement.spacedBy(Space.SM, Alignment.End),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    CompositionLocalProvider(LocalContentColor provides c.onAccentSoft) {
                        icon?.invoke()
                        Text(label, color = c.onAccentSoft)
                    }
                }
            },
        ) {
            content()
        }
        DropdownMenu(expanded = menu, onDismissRequest = { menu = false }) {
            DropdownMenuItem(
                text = { Text(label) },
                leadingIcon = icon,
                onClick = { menu = false; run() },
            )
        }
    }
}
