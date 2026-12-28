package com.stellaforge.moonlet.ui.chat

import androidx.compose.foundation.background
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.gestures.detectTransformGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.windowInsetsPadding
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
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.testTag
import coil3.compose.AsyncImage
import com.stellaforge.moonlet.core.chat.ChatItem
import com.stellaforge.moonlet.core.chat.DocBlock
import com.stellaforge.moonlet.core.chat.TextRun
import com.stellaforge.moonlet.ui.common.FullScreenDialog
import com.stellaforge.moonlet.ui.common.SystemBarColors
import com.stellaforge.moonlet.ui.common.systemBarInsets
import com.stellaforge.moonlet.ui.components.ButtonVariant
import com.stellaforge.moonlet.ui.components.MoonletButton
import com.stellaforge.moonlet.ui.sdui.composerLinks
import com.stellaforge.moonlet.ui.theme.MoonletIcons
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.theme.Space

/*
 * 그리핀 알파 말풍선 다루기: 내 말·Claude 답도 다른 줄처럼 끌어(폰은 길게 눌러) 글자 단위로 고르고 OS 선택 도구로 복사한다
 * (LEADER-742 — 길게 누르기 메뉴는 없앴다). 답 복사·인용·다시 받기는 답 아래 아이콘 줄([ChatRow]). 내 말 아래에는 아이콘 줄이 없다(LEADER-754).
 * 인용은 답 원문이 아니라 그 답을 가리키는 참조 칩이다. 사진은 눌러 크게 보기. SDUI 그리핀에는 넣지 않는다.
 */

/** 답 참조 주소(서버 ui/links.answer): `moonlet://griffin/<세션>?m=<답 끝 seq>`. */
private val AnswerRef = Regex("""moonlet://griffin/(\d+)\?m=(\d+)""")

/** 답 참조면 (세션, seq), 아니면 null. */
internal fun answerRef(url: String): Pair<Int, Int>? = AnswerRef.matchEntire(url)?.let { m ->
    val sid = m.groupValues[1].toIntOrNull() ?: return null
    val seq = m.groupValues[2].toIntOrNull() ?: return null
    sid to seq
}

/** 글 맨 앞에 띄어쓰기로만 이어진 답 참조 칩들의 끝 — 새 [인용]은 그 뒤에 붙는다. 없으면 0. */
internal fun leadingRefsEnd(text: String): Int {
    var end = 0
    for (l in composerLinks(text)) {
        if (answerRef(l.url) == null || text.substring(end, l.start).isNotBlank()) break
        end = l.end
    }
    return end
}

/** 답 복사 줄 key(`copy:<seq>`)로 그 답 덩어리의 줄 key들 — 내 말 다음 줄부터 그 복사 줄까지. 없으면 빈 목록. */
internal fun answerKeys(items: List<ChatItem>, copyKey: String): List<String> {
    val end = items.indexOfFirst { it.key == copyKey }
    if (end < 0) return emptyList()
    val start = (end - 1 downTo 0).firstOrNull { items[it].type == "user" }?.plus(1) ?: 0
    return items.subList(start, end + 1).map { it.key }
}

/** 답 글(블록)을 복사·인용·찾기할 맨글로. 블록마다 한 줄, 목록은 표시를 앞에, 표는 칸을 " | "로. UI 블록(ui)은 대체 글(runs). */
internal fun List<DocBlock>.plainText(): String {
    fun List<TextRun>.s() = joinToString("") { it.text }
    return mapNotNull { b ->
        when (b.t) {
            "code" -> b.text
            "li" -> "  ".repeat((b.level - 1).coerceAtLeast(0)) + "${b.marker} ${b.runs.s()}"
            "table" -> (listOf(b.head) + b.rows).joinToString("\n") { r -> r.joinToString(" | ") { it.s() } }
            "rule", "ui_wait" -> null
            else -> b.runs.s()
        }
    }.joinToString("\n")
}

/** 사진 크게 보기: 화면 가득 어두운 바탕 위에 맞춰 그린다. 두 손가락으로 벌려 키우고(1~5배) 끌어 옮긴다, 두 번 누르면 2.5배 ↔ 원래. [원본]은 브라우저로. */
@Composable
internal fun ImageViewer(url: String, name: String, onOriginal: () -> Unit, onDismiss: () -> Unit) {
    com.stellaforge.moonlet.ui.common.CoversWeb()
    FullScreenDialog(onDismiss) {
        val scrim = MaterialTheme.colorScheme.scrim
        SystemBarColors(scrim, scrim)
        var scale by remember { mutableStateOf(1f) }
        var offset by remember { mutableStateOf(Offset.Zero) }
        Box(
            Modifier.fillMaxSize().background(scrim).testTag("image-viewer")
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
            // 바탕은 화면 끝까지, 사진·버튼은 시스템 바 안쪽(issue #1202). 키운 사진도 시스템 바 자리로 넘어가지 않게 자른다
            AsyncImage(url, contentDescription = name, contentScale = ContentScale.Fit,
                modifier = Modifier.fillMaxSize().windowInsetsPadding(systemBarInsets).clipToBounds()
                    .graphicsLayer { scaleX = scale; scaleY = scale; translationX = offset.x; translationY = offset.y })
            Row(Modifier.align(Alignment.TopEnd).windowInsetsPadding(systemBarInsets).padding(Space.SM), horizontalArrangement = Arrangement.spacedBy(Space.SM)) {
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
