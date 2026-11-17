package com.stellaforge.moonlet.ui.griffin

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.material3.Surface
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.remember
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.InternalComposeUiApi
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.text.input.TextFieldValue
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.core.griffin.AskCard
import com.stellaforge.moonlet.core.griffin.ChatItem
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
import kotlin.test.assertNotNull
import kotlin.test.assertTrue
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.emptyFlow
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import org.jetbrains.skia.Bitmap
import org.jetbrains.skia.EncodedImageFormat
import org.jetbrains.skia.Image

/**
 * 답하기 입력창(issue #621): 그리핀이 선택지·허락 질문을 열면 맨 아래 입력창 자리가 답하기 입력창으로 바뀐다.
 * - X = "dismiss"(답하지 않음) · 버튼 = "answer"(choice) · 직접 답 ↑ = "answer"(free, text). 쓰던 보통 입력창 글은 그대로 남는다.
 * - 대화 안에는 버튼 없는 기록 카드("아래 입력창에서 답해요")만, 질문이 여럿이면 머리에 "질문 N개 중 1".
 * 대화 데이터는 서버가 가짜 엔진으로 낸 것(resources/griffin/list-session.json)에 질문만 끼운다. 그림은 build/griffin-answer/.
 */
@OptIn(ExperimentalComposeUiApi::class, InternalComposeUiApi::class)
class GriffinAnswerTest {
    private val out = File("build/griffin-answer").apply { mkdirs() }
    private val json = Json { ignoreUnknownKeys = true }
    private val base = json.decodeFromString(GriffinView.serializer(), javaClass.getResource("/griffin/list-session.json")!!.readText())

    private val permission = AskCard(5, "permission", tool = "Bash", summary = "rm -rf build && ./gradlew assembleDebug",
        question = "Bash 작업을 허용할까요?", choices = listOf("allow", "deny", "always"))
    private val choice = AskCard(6, "choice", question = "어느 쪽으로 할까요?", choices = listOf("A 짧게", "B 자세히"), free = true)
    private val fixed = AskCard(7, "choice", question = "며칠 넘은 로그를 지울까요?", choices = listOf("7일", "30일", "90일"))

    private class Repo(val view: GriffinView) : GriffinRepository {
        val ops = mutableListOf<Pair<String, String>>()
        override suspend fun view(sid: Int, pages: Int, since: Int?) = view
        override suspend fun op(sid: Int, name: String, args: JsonObject): OpResult {
            ops += name to args.toString()
            return OpResult()
        }
    }

    private inner class Scene(asks: List<AskCard>, items: List<ChatItem> = base.items, val density: Int = 2) : AutoCloseable {
        val repo = Repo(base.copy(asks = asks, items = items))
        val session = GriffinSession(repo, base.id, CoroutineScope(Dispatchers.Unconfined)).also { runBlocking { it.load() } }
        var accent = 0
        private var t = 0L
        val scene = ImageComposeScene(W * density, H * density, Density(density.toFloat())) {
            MoonletTheme(ThemeMode.LIGHT, 1f) {
                accent = MoonletTheme.colors.accent.toArgb()
                val bar = remember { TopBarState() }
                CompositionLocalProvider(LocalBottomBarInset provides 0.dp) {
                    Surface(Modifier.fillMaxSize(), color = MoonletTheme.colors.bg) {
                        Column {
                            MoonletTopBar(bar)
                            CompositionLocalProvider(LocalTopBar provides bar) {
                                GriffinSessionScreen(session, emptyFlow(), remember { LazyListState() }, "", onBack = {},
                                    onOpen = { _, _ -> }, onOpenUrl = {}, onLeave = {}, live = false)
                            }
                        }
                    }
                }
            }
        }

        init { frames(60) }

        fun frames(n: Int = 30) = repeat(n) { scene.render(t); t += 16_000_000L }
        fun image(): Image = scene.render(t)
        fun save(name: String) = File(out, "$name.png").writeBytes(image().encodeToData(EncodedImageFormat.PNG)!!.bytes)

        fun tap(at: Offset) {
            val px = Offset(at.x * density, at.y * density)
            scene.sendPointerEvent(PointerEventType.Move, px)
            scene.sendPointerEvent(PointerEventType.Press, px)
            frames(3)
            scene.sendPointerEvent(PointerEventType.Release, px)
            frames(30)
        }

        /**
         * 화면 아래쪽 2/5에서 주 색 픽셀이 모인 칸(dp: 왼·위·오른·아래). 허락 답하기 입력창의 1.5dp 주 색 테두리가 가장 바깥이다.
         * 위쪽은 보지 않는다 — 지금 턴 상태 줄(주 색 글)이 그 위에 있다.
         */
        fun accentBox(): FloatArray? {
            val b = Bitmap.makeFromImage(image())
            var x0 = Int.MAX_VALUE; var y0 = Int.MAX_VALUE; var x1 = -1; var y1 = -1
            for (y in b.height * 3 / 5 until b.height) for (x in 0 until b.width) if (b.getColor(x, y) == accent) {
                x0 = minOf(x0, x); y0 = minOf(y0, y); x1 = maxOf(x1, x); y1 = maxOf(y1, y)
            }
            if (x1 < 0) return null
            return floatArrayOf(x0 / density.toFloat(), y0 / density.toFloat(), x1 / density.toFloat(), y1 / density.toFloat())
        }

        override fun close() = scene.close()
    }

    @Test
    fun permissionAskTurnsComposerIntoAnswerBarAndXDismisses() = Scene(listOf(permission)).use { s ->
        s.session.text = TextFieldValue("쓰던 글")
        s.frames()
        s.save("1-permission")
        val (left, top, right, bottom) = assertNotNull(s.accentBox(), "허락 답하기 입력창은 주 색 테두리가 있어요").toList()
        assertTrue(bottom - top in 150f..260f, "답하기 입력창 높이(약 196dp): ${bottom - top}")
        assertTrue(right - left > 300f, "폭은 화면 너비: ${right - left}")
        // 오른쪽 위 X(32dp 원): 테두리 안쪽 끝 SM(8) + 반지름 16, 위 MD(12) + 16
        s.tap(Offset(right - 24f, top + 28f))
        assertEquals(listOf("dismiss" to """{"ask":5}"""), s.repo.ops, "X는 답하지 않음(dismiss)")
        assertEquals("쓰던 글", s.session.text.text, "보통 입력창에 쓰던 글은 그대로")
        // 버튼 줄 첫 칸 [한 번 허용]: 아래 안내 한 줄 위. 버튼 셋이 한 줄이라 왼쪽 1/6 자리
        s.tap(Offset(left + (right - left) / 6f, bottom - 52f))
        assertEquals("answer" to """{"ask":5,"choice":"allow"}""", s.repo.ops.last(), "버튼은 그 답")
    }

    @Test
    fun choiceAskSendsTypedAnswer() = Scene(listOf(choice)).use { s ->
        s.session.drafts["ask_6"] = "둘 다 싫어요"
        s.frames()
        s.save("2-choice-free")
        // 선택지는 TINTED 면이라 주 색 테두리가 없다 — ↑(주 색 원, 글이 있으면 채움)가 아래쪽 주 색의 오른쪽 아래 끝
        val (_, _, right, bottom) = assertNotNull(s.accentBox(), "글이 있으면 ↑가 주 색").toList()
        s.tap(Offset(right - 20f, bottom - 20f))
        assertEquals("answer" to """{"ask":6,"free":1,"text":"둘 다 싫어요"}""", s.repo.ops.last())
    }

    @Test
    fun drawsOtherStates() {
        Scene(listOf(fixed)).use { it.save("3-choice-fixed") }
        Scene(listOf(permission, choice)).use { it.save("4-two-asks") }
        val done = base.items + ChatItem("ev:900", "ask", question = "어느 폴더부터 볼까요?", text = "답: logs") +
            ChatItem("ev:901", "ask", question = "Bash 작업을 허용할까요?", text = "답하지 않음")
        Scene(emptyList(), done).use { it.save("5-records-after-x") }
    }

    private companion object {
        const val W = 360
        const val H = 760
    }
}
