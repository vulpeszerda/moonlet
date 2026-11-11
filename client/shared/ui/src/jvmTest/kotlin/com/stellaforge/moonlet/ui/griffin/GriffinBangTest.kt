package com.stellaforge.moonlet.ui.griffin

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.material3.Surface
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.remember
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.input.TextFieldValue
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.core.griffin.GriffinRepository
import com.stellaforge.moonlet.core.griffin.GriffinView
import com.stellaforge.moonlet.core.griffin.OpResult
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.ui.common.LocalBottomBarInset
import com.stellaforge.moonlet.ui.common.LocalTopBar
import com.stellaforge.moonlet.ui.common.MoonletTopBar
import com.stellaforge.moonlet.ui.common.TopBarState
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.emptyFlow
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import org.jetbrains.skia.EncodedImageFormat

/**
 * 입력창의 `!` 표시(집주인 지시 LEADER-740, UX 명세 4): 글이 `!`로 시작하면 입력창 아래 단축키 안내 줄 자리에
 * "셸 명령으로 바로 실행해요"(키보드 기기는 "· Esc 중지"). 폰은 이때만 같은 줄을 보인다. bash 세션(bang=false)은 바꾸지 않는다.
 * 그림은 build/griffin-bang/(글 없음 · `! ls` · `ls`).
 */
class GriffinBangTest {
    private val out = File("build/griffin-bang").apply { mkdirs() }
    private val json = Json { ignoreUnknownKeys = true }
    private val served = json.decodeFromString(GriffinView.serializer(), javaClass.getResource("/griffin/list-session.json")!!.readText())

    @Test
    fun footerSwitchesToShellHint() {
        // 폰(화면 키보드): 평소 줄 없음 → `!`일 때만
        assertNull(composerFooter("", bang = true, keyboard = false))
        assertNull(composerFooter("ls", bang = true, keyboard = false))
        assertEquals("셸 명령으로 바로 실행해요", composerFooter("! ls", bang = true, keyboard = false))
        assertEquals("셸 명령으로 바로 실행해요", composerFooter("  !ls", bang = true, keyboard = false))
        assertEquals("셸 명령으로 바로 실행해요", composerFooter("!", bang = true, keyboard = false)) // 치는 중에도 보인다
        // 키보드 기기: 평소 단축키 줄 → `!`이면 바뀐 줄 + Esc 중지
        assertEquals(SHORTCUTS, composerFooter("ls", bang = true, keyboard = true))
        assertEquals("셸 명령으로 바로 실행해요 · Esc 중지", composerFooter("! ls", bang = true, keyboard = true))
        // bash 세션·옛 서버(bang 없음): 그대로
        assertNull(composerFooter("! ls", bang = false, keyboard = false))
        assertEquals(SHORTCUTS, composerFooter("! ls", bang = false, keyboard = true))
        // 첫 글자가 `!`가 아니면 아니다
        assertNull(composerFooter("왜 ! 이래", bang = true, keyboard = false))
    }

    private class Repo(val view: GriffinView) : GriffinRepository {
        override suspend fun view(sid: Int, pages: Int, since: Int?) = view
        override suspend fun op(sid: Int, name: String, args: JsonObject) = OpResult()
    }

    @Test
    fun drawsShellHintUnderComposer() {
        val view = served.copy(composer = served.composer.copy(bang = true))
        val s = GriffinSession(Repo(view), view.id, CoroutineScope(Dispatchers.Unconfined)).also { runBlocking { it.load() } }
        val scene = ImageComposeScene(W * D, H * D, Density(D.toFloat())) {
            MoonletTheme(ThemeMode.LIGHT, 1f) {
                val topBar = remember { TopBarState() }
                CompositionLocalProvider(LocalBottomBarInset provides 0.dp) {
                    Surface(Modifier.fillMaxSize(), color = MoonletTheme.colors.bg) {
                        Column {
                            MoonletTopBar(topBar)
                            CompositionLocalProvider(LocalTopBar provides topBar) {
                                GriffinSessionScreen(s, emptyFlow(), remember { LazyListState() }, "", onBack = {}, onOpen = { _, _ -> },
                                    onOpenUrl = {}, onLeave = {}, live = false)
                            }
                        }
                    }
                }
            }
        }
        var t = 0L
        try {
            for ((name, typed) in listOf("empty" to "", "bang" to "! ls", "plain" to "ls")) {
                s.text = TextFieldValue(typed)
                repeat(20) { scene.render(t); t += 16_000_000L }
                File(out, "$name.png").writeBytes(scene.render(t).encodeToData(EncodedImageFormat.PNG)!!.bytes)
            }
        } finally {
            scene.close()
        }
    }

    private companion object {
        const val W = 360
        const val H = 760
        const val D = 2
    }
}
