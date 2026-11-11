package com.stellaforge.moonlet.ui.griffin

import androidx.compose.foundation.background
import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.gestures.awaitFirstDown
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.gestures.detectTransformGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.input.pointer.PointerEventPass
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.input.pointer.isSecondaryPressed
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import coil3.compose.AsyncImage
import com.stellaforge.moonlet.core.griffin.DocBlock
import com.stellaforge.moonlet.core.griffin.TextRun
import com.stellaforge.moonlet.ui.components.ButtonVariant
import com.stellaforge.moonlet.ui.components.MoonletButton
import com.stellaforge.moonlet.ui.sdui.SelectableText
import com.stellaforge.moonlet.ui.theme.MoonletIcons
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.theme.Radius
import com.stellaforge.moonlet.ui.theme.Space

/*
 * 그리핀 알파 말풍선 다루기(LEADER-724 2): 내 말·Claude 답을 길게 누르면(마우스는 오른쪽 클릭) 메뉴 [복사 · 인용해서 답하기 · 다시 보내기],
 * 사진은 눌러 크게 보기. SDUI 그리핀에는 넣지 않는다.
 */

/**
 * 이 기기의 주 입력이 손가락인지(Android·iOS). 손가락 기기는 길게 누르면 메뉴를 띄우고 글 고르기는 메뉴의 [글 고르기]로 옮긴다 —
 * 길게 누르기 하나에 글 고르기(DV-469)와 메뉴를 함께 걸 수 없어서다(Claude 앱도 같다). 마우스 기기는 끌어 고르기를 그대로 두고 오른쪽 클릭으로 메뉴.
 */
internal expect val touchFirst: Boolean

/** [touchFirst]를 화면에 넘기는 자리(시험이 손가락 기기를 흉내 낸다). */
internal val LocalTouchMenu = staticCompositionLocalOf { touchFirst }

/** 인용할 때 입력창에 넣는 글 길이 상한 — 긴 답을 통째로 넣으면 입력창이 글로 가득 찬다. */
private const val QUOTE_MAX = 400

/** 인용해서 답하기: 각 줄 앞에 "> "를 붙이고 빈 줄 하나. 길면 앞 [QUOTE_MAX]자만. */
internal fun quoteOf(text: String): String {
    val t = text.trim().let { if (it.length > QUOTE_MAX) it.take(QUOTE_MAX).trimEnd() + "…" else it }
    return t.lines().joinToString("\n") { "> $it" } + "\n\n"
}

/** 답 글(블록)을 복사·인용할 맨글로. 블록마다 한 줄, 목록은 표시를 앞에, 표는 칸을 " | "로. */
internal fun List<DocBlock>.plainText(): String {
    fun List<TextRun>.s() = joinToString("") { it.text }
    return mapNotNull { b ->
        when (b.t) {
            "code" -> b.text
            "li" -> "  ".repeat((b.level - 1).coerceAtLeast(0)) + "${b.marker} ${b.runs.s()}"
            "table" -> (listOf(b.head) + b.rows).joinToString("\n") { r -> r.joinToString(" | ") { it.s() } }
            "rule" -> null
            else -> b.runs.s()
        }
    }.joinToString("\n")
}

/**
 * 말풍선 하나를 감싼다: 손가락은 길게 누르면, 마우스는 오른쪽 클릭하면 메뉴. [again]이면 [다시 보내기](내 말만).
 * 손가락 기기에서는 안 글을 고를 수 없게 두고(메뉴와 부딪힘) 메뉴에 [글 고르기]를 둔다.
 */
@Composable
internal fun BubbleMenu(text: String, session: GriffinSession, copy: (String, String) -> Unit, again: Boolean, content: @Composable () -> Unit) {
    val touch = LocalTouchMenu.current
    val haptic = LocalHapticFeedback.current
    var menu by remember { mutableStateOf(false) }
    var picking by remember { mutableStateOf(false) }
    val gesture = if (touch) Modifier.pointerInput(Unit) {
        awaitEachGesture {
            // 안쪽(사진·링크)보다 먼저 본다 — 길게 누른 뒤 손을 떼도 안쪽이 "눌렀다"로 받지 않게 남은 이벤트를 먹는다
            val down = awaitFirstDown(requireUnconsumed = false, pass = PointerEventPass.Initial)
            val ended = withTimeoutOrNull(viewConfiguration.longPressTimeoutMillis) {
                while (true) {
                    val e = awaitPointerEvent(PointerEventPass.Initial)
                    val ch = e.changes.firstOrNull { it.id == down.id } ?: break
                    if (!ch.pressed || ch.isConsumed || (ch.position - down.position).getDistance() > viewConfiguration.touchSlop) break
                }
                true
            }
            if (ended == null) {
                haptic.performHapticFeedback(HapticFeedbackType.LongPress)
                menu = true
                do {
                    val e = awaitPointerEvent(PointerEventPass.Initial)
                    e.changes.forEach { it.consume() }
                } while (e.changes.any { it.pressed })
            }
        }
    } else Modifier.pointerInput(Unit) {
        awaitPointerEventScope {
            while (true) {
                val e = awaitPointerEvent(PointerEventPass.Initial)
                if (e.type == PointerEventType.Press && e.buttons.isSecondaryPressed) {
                    e.changes.forEach { it.consume() } // 글 고르기 자리의 기본 우클릭 메뉴 대신
                    menu = true
                }
            }
        }
    }
    Box(gesture.testTag("bubble")) {
        if (touch) content() else SelectableText(content)
        DropdownMenu(expanded = menu, onDismissRequest = { menu = false }) {
            MenuRow("복사", MoonletIcons.Copy) { menu = false; copy(text, "복사했어요") }
            MenuRow("인용해서 답하기", MoonletIcons.Quote) { menu = false; session.quote(text) }
            if (again && text.isNotBlank()) MenuRow("다시 보내기", MoonletIcons.Send, enabled = !session.sending) { menu = false; session.sendAgain(text) }
            if (touch) MenuRow("글 고르기", MoonletIcons.SelectAll) { menu = false; picking = true }
        }
    }
    if (picking) PickText(text) { picking = false }
}

/** 글이 있으면 [BubbleMenu], 없으면(사진만 보낸 말) 그대로. */
@Composable
internal fun MaybeMenu(text: String, session: GriffinSession, copy: (String, String) -> Unit, again: Boolean, content: @Composable () -> Unit) =
    if (text.isBlank()) content() else BubbleMenu(text, session, copy, again, content)

@Composable
private fun MenuRow(label: String, icon: ImageVector, enabled: Boolean = true, onClick: () -> Unit) =
    DropdownMenuItem(text = { Text(label) }, onClick = onClick, enabled = enabled,
        leadingIcon = { Icon(icon, contentDescription = null) }, modifier = Modifier.testTag("bubble-menu:$label"))

/** [글 고르기]: 말풍선 글을 고를 수 있는 창에 띄운다(길게 눌러 고르고 복사). */
@Composable
private fun PickText(text: String, onDismiss: () -> Unit) {
    Dialog(onDismissRequest = onDismiss) {
        Surface(shape = RoundedCornerShape(Radius.LG), color = MoonletTheme.colors.surfaceRaised, contentColor = MoonletTheme.colors.text) {
            Column(Modifier.padding(Space.LG).testTag("pick-text"), verticalArrangement = Arrangement.spacedBy(Space.SM)) {
                Text("글 고르기", style = MaterialTheme.typography.titleSmall)
                Box(Modifier.heightIn(max = 480.dp).verticalScroll(rememberScrollState())) {
                    SelectableText { Text(text, style = MaterialTheme.typography.bodyLarge) }
                }
                MoonletButton("닫기", onDismiss, Modifier.align(Alignment.End), variant = ButtonVariant.TEXT)
            }
        }
    }
}

/** 사진 크게 보기: 화면 가득 어두운 바탕 위에 맞춰 그린다. 두 손가락으로 벌려 키우고(1~5배) 끌어 옮긴다, 두 번 누르면 2.5배 ↔ 원래. [원본]은 브라우저로. */
@Composable
internal fun ImageViewer(url: String, name: String, onOriginal: () -> Unit, onDismiss: () -> Unit) {
    Dialog(onDismissRequest = onDismiss, properties = DialogProperties(usePlatformDefaultWidth = false)) {
        var scale by remember { mutableStateOf(1f) }
        var offset by remember { mutableStateOf(Offset.Zero) }
        Box(
            Modifier.fillMaxSize().background(MaterialTheme.colorScheme.scrim).testTag("image-viewer")
                .pointerInput(Unit) {
                    detectTransformGestures { _, pan, zoom, _ ->
                        scale = (scale * zoom).coerceIn(1f, 5f)
                        offset = if (scale == 1f) Offset.Zero else offset + pan
                    }
                }
                .pointerInput(Unit) {
                    detectTapGestures(onDoubleTap = {
                        scale = if (scale > 1f) 1f else 2.5f
                        offset = Offset.Zero
                    })
                },
        ) {
            AsyncImage(url, contentDescription = name, contentScale = ContentScale.Fit,
                modifier = Modifier.fillMaxSize().graphicsLayer { scaleX = scale; scaleY = scale; translationX = offset.x; translationY = offset.y })
            Row(Modifier.align(Alignment.TopEnd).padding(Space.SM), horizontalArrangement = Arrangement.spacedBy(Space.SM)) {
                Surface(shape = CircleShape, color = MoonletTheme.colors.surfaceRaised, contentColor = MoonletTheme.colors.text) {
                    MoonletButton("원본", onOriginal, variant = ButtonVariant.TEXT)
                }
                Surface(shape = CircleShape, color = MoonletTheme.colors.surfaceRaised, contentColor = MoonletTheme.colors.text) {
                    IconButton(onClick = onDismiss, modifier = Modifier.testTag("image-viewer-close")) { Icon(MoonletIcons.Close, contentDescription = "닫기") }
                }
            }
        }
    }
}
