package com.stellaforge.moonlet.ui.griffin

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.Modifier
import androidx.compose.ui.layout.boundsInRoot
import androidx.compose.ui.layout.onGloballyPositioned
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import kotlin.test.Test
import kotlin.test.assertEquals

/**
 * 입력창 높이가 바뀐 그 프레임에 본문 아래 여백도 같이 바뀐다(issue #599).
 * 예전에는 입력창 onSizeChanged가 높이를 상태에 적고 목록이 다음 프레임에 그것을 읽어, 여러 줄 입력·대기 말풍선이 생기는 첫 프레임에
 * 목록 끝과 [↓]가 입력창 뒤에 겹쳤다. 본문 바닥에 붙인 표시가 매 프레임 입력창 위끝과 같은 자리인지 본다.
 */
@OptIn(ExperimentalComposeUiApi::class)
class ComposerLayoutTest {
    @Test
    fun bodyFollowsComposerInSameFrame() {
        var composer by mutableStateOf(56)
        var composerTop = -1f
        var markBottom = -1f
        val scene = ImageComposeScene(WIDTH, HEIGHT, Density(1f)) {
            ComposerLayout(
                Modifier.fillMaxSize(),
                composer = {
                    Box(Modifier.fillMaxWidth().height(composer.dp).onGloballyPositioned { composerTop = it.boundsInRoot().top })
                },
            ) { pad ->
                Box(Modifier.fillMaxSize().padding(bottom = pad)) {
                    Box(Modifier.align(Alignment.BottomCenter).size(10.dp).onGloballyPositioned { markBottom = it.boundsInRoot().bottom })
                }
            }
        }
        try {
            scene.render(0)
            assertEquals(HEIGHT - 56f, composerTop, "입력창은 바닥에 붙는다")
            assertEquals(composerTop, markBottom, "첫 프레임부터 본문 끝 = 입력창 위끝")
            // 여러 줄 입력 → 대기 말풍선이 생김 → 다시 한 줄: 바꾼 뒤 한 프레임만 그려도 맞아야 한다
            for ((f, h) in listOf(80, 104, 220, 56).withIndex()) {
                composer = h
                scene.render((f + 1) * FRAME)
                assertEquals(HEIGHT - h.toFloat(), composerTop, "입력창 ${h}dp")
                assertEquals(composerTop, markBottom, "입력창 ${h}dp로 바뀐 그 프레임에 본문 끝도 따라온다")
            }
        } finally {
            scene.close()
        }
    }

    private companion object {
        const val WIDTH = 360
        const val HEIGHT = 780
        const val FRAME = 16_000_000L
    }
}
