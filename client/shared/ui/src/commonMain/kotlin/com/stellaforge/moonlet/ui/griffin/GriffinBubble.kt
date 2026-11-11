package com.stellaforge.moonlet.ui.griffin

import androidx.compose.foundation.background
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.gestures.detectTransformGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import coil3.compose.AsyncImage
import com.stellaforge.moonlet.core.griffin.DocBlock
import com.stellaforge.moonlet.core.griffin.TextRun
import com.stellaforge.moonlet.ui.components.ButtonVariant
import com.stellaforge.moonlet.ui.components.MoonletButton
import com.stellaforge.moonlet.ui.theme.MoonletIcons
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.theme.Space

/*
 * 그리핀 알파 말풍선 다루기: 내 말·Claude 답도 다른 줄처럼 끌어(폰은 길게 눌러) 글자 단위로 고르고 OS 선택 도구로 복사한다
 * (LEADER-742 — 길게 누르기 메뉴는 없앴다). 답 복사·인용은 답 아래 아이콘 줄, 다시 보내기는 마지막 내 말 아래 아이콘 줄([ChatRow]).
 * 사진은 눌러 크게 보기. SDUI 그리핀에는 넣지 않는다.
 */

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
