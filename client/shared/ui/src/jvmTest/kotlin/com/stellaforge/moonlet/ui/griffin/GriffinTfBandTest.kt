package com.stellaforge.moonlet.ui.griffin

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.material3.Surface
import androidx.compose.material3.VerticalDivider
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.remember
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.InternalComposeUiApi
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.core.griffin.Band
import com.stellaforge.moonlet.core.griffin.BandRow
import com.stellaforge.moonlet.core.griffin.GriffinDo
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
import kotlin.test.assertNull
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
 * 그리핀 대화의 tf 진행(LEADER-781): 입력창 위 띠 대신 대화 왼쪽 위에 뜬 둥근 버튼 + 개수 배지, 누르면 드롭다운 목록.
 * - 진행 중 0개면 버튼이 없고, 있으면 배지 색이 내 답 기다림(human 노랑)·아님(accent)을 가른다.
 * - 버튼을 누르면 목록이 열리고, 행을 누르면 그 tf 티켓 화면으로 간다(목록은 닫힌다).
 * 대화 데이터는 서버가 가짜 엔진으로 실제로 낸 것(resources/griffin/list-session.json)에 진행 띠만 끼운다.
 * 그림은 build/griffin-tfband/에 남긴다(PR·결과 첨부용).
 */
@OptIn(ExperimentalComposeUiApi::class, InternalComposeUiApi::class)
class GriffinTfBandTest {
    private val out = File("build/griffin-tfband").apply { mkdirs() }
    private val json = Json { ignoreUnknownKeys = true }
    private val base = json.decodeFromString(GriffinView.serializer(), javaClass.getResource("/griffin/list-session.json")!!.readText())

    // 서버 band_data 행 모양(LEADER-797): id = 지시 번호, who = 지금 담당 모듈 이름. 내 답 기다림이 위(서버가 정렬)
    private fun row(id: String, title: String, who: String, tone: String = "live", ask: Boolean = false) =
        BandRow(ask = ask, tone = tone, id = id, who = who, title = title, action = GriffinDo(route = "tf.ticket", params = mapOf("id" to id)))

    private val all = GriffinDo(route = "admin.cc/session/tickets", params = mapOf("s" to "1"))
    private val one = Band(rows = listOf(row("LEADER-797", "그리핀 대화: \"이어 받은 티켓\" 구분을 없애고, tf 좌상단 버튼 메뉴의 행을 두 줄로 단순하게", "구축")),
        count = 1, all = all)
    private val many = Band(
        rows = listOf(
            row("LEADER-797", "그리핀 대화: \"이어 받은 티켓\" 구분을 없애고, tf 좌상단 버튼 메뉴의 행을 두 줄로 단순하게", "구축"),
            row("LEADER-790", "남은 목록에도 줄 key·애니메이션·낙관적 업데이트 적용(2단계)", "UX", tone = "done"),
            row("LEADER-796", "그리핀 대화: 맨 위 세션 칩 \"tf 진행 중 N · 보고 N\"을 없애고 좌상단 배지 버튼 메뉴로 일원화", "리더", tone = "idle"),
            row("LEADER-801", "앱 배포", ""), // 담당이 없는 줄(옛 서버): 첫 줄은 번호만
        ),
        fold = true, count = 4, all = all,
    )
    private val three = Band(
        rows = listOf(
            row("LEADER-788", "앱 배포 승인", "리더", tone = "human", ask = true),
            row("LEADER-781", "그리핀 대화: tf 진행 표시를 좌상단 버튼으로", "구축"),
            row("LEADER-790", "남은 목록에도 줄 key·애니메이션·낙관적 업데이트 적용(2단계)", "UX"),
        ),
        fold = true, count = 3, asks = 1, summary = "tf 진행 중 3 · 내 답 1", all = all,
    )

    private class Repo(val view: GriffinView) : GriffinRepository {
        override suspend fun view(sid: Int, pages: Int, since: Int?) = view
        override suspend fun op(sid: Int, name: String, args: JsonObject) = OpResult()
    }

    private inner class Scene(band: Band?, w: Int = 360, h: Int = 780, wide: Boolean = false, val density: Int = 2) : AutoCloseable {
        val opened = mutableListOf<Pair<String, Map<String, String>>>()
        var human = 0
        var accent = 0
        private var t = 0L
        private val session = GriffinSession(Repo(base.copy(band = band)), base.id, CoroutineScope(Dispatchers.Unconfined)).also { runBlocking { it.load() } }
        val scene = ImageComposeScene(w * density, h * density, Density(density.toFloat())) {
            MoonletTheme(ThemeMode.LIGHT, 1f) {
                human = MoonletTheme.colors.statusHumanFill.toArgb()
                accent = MoonletTheme.colors.accentFill.toArgb()
                CompositionLocalProvider(LocalBottomBarInset provides 0.dp) {
                    Surface(Modifier.fillMaxSize(), color = MoonletTheme.colors.bg) {
                        if (wide) Row(Modifier.fillMaxSize()) {
                            Box(Modifier.width(360.dp).fillMaxHeight())
                            VerticalDivider()
                            Box(Modifier.weight(1f).fillMaxHeight()) { Phone() }
                        } else Phone()
                    }
                }
            }
        }

        @Composable
        private fun Phone() {
            val bar = remember { TopBarState() }
            Column {
                MoonletTopBar(bar)
                CompositionLocalProvider(LocalTopBar provides bar) {
                    GriffinSessionScreen(session, emptyFlow(), remember { LazyListState() }, "", onBack = {},
                        onOpen = { r, p -> opened += r to p }, onOpenUrl = {}, onLeave = {}, live = false)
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

        /** 화면 위쪽 절반에서 [color] 픽셀이 모인 칸의 가운데(dp). 없으면 null — 배지를 찾는 데 쓴다. */
        fun center(color: Int): Offset? {
            val b = Bitmap.makeFromImage(image())
            var x0 = Int.MAX_VALUE; var y0 = Int.MAX_VALUE; var x1 = -1; var y1 = -1
            for (y in 0 until b.height / 2) for (x in 0 until b.width) if (b.getColor(x, y) == color) {
                x0 = minOf(x0, x); y0 = minOf(y0, y); x1 = maxOf(x1, x); y1 = maxOf(y1, y)
            }
            if (x1 < 0) return null
            return Offset((x0 + x1) / 2f / density, (y0 + y1) / 2f / density)
        }

        override fun close() = scene.close()
    }

    @Test
    fun noTicketsMeansNoButton() = Scene(null).use { s ->
        s.save("0-none")
        assertNull(s.center(s.accent), "진행 중이 없으면 버튼·배지가 없어야 해요")
        assertNull(s.center(s.human))
    }

    @Test
    fun oneTicketShowsAccentBadgeTopLeft() = Scene(one).use { s ->
        s.save("1-one")
        val badge = assertNotNull(s.center(s.accent), "배지가 보여야 해요")
        assertNull(s.center(s.human), "내 답 기다림이 없으면 노란 배지가 아니에요")
        // 왼쪽 위: 화면 여백 16dp + 버튼 40dp 오른쪽 끝 근처, 앱바(64dp) 아래
        assertTrue(badge.x in 40f..70f && badge.y in 56f..100f, "배지 자리: $badge")
        s.tap(Offset(badge.x - 15f, badge.y + 15f))
        s.save("1-menu-open")
    }

    @Test
    fun manyTicketsMenuRowsAreTwoLines() = Scene(many).use { s ->
        val badge = assertNotNull(s.center(s.accent))
        s.tap(Offset(badge.x - 15f, badge.y + 15f))
        s.save("4-menu-open")
    }

    @Test
    fun tapOpensMenuAndRowOpensTicket() = Scene(three).use { s ->
        s.save("3-asks")
        val badge = assertNotNull(s.center(s.human), "내 답 기다림이 있으면 노란 배지")
        val button = Offset(badge.x - 15f, badge.y + 15f) // 배지 가운데는 버튼 가운데에서 오른쪽 15dp·위 15dp
        s.tap(button)
        s.save("3-menu-open")
        // 첫 행: 버튼 아래(버튼 끝 + 메뉴 위 여백 8dp + 행 안)
        s.tap(Offset(button.x + 120f, button.y + 20f + 8f + 24f))
        assertEquals(listOf("tf.ticket" to mapOf("id" to "LEADER-788")), s.opened)
        s.save("3-menu-closed")
        // 다시 열어 맨 아래 [이 대화의 tf 지시 모두 보기]까지 보인다 — 두 줄 행 셋(제목 한 줄 약 56dp · 두 줄 약 76dp) 아래, 버튼에서 약 240dp
        s.tap(button)
        s.tap(Offset(button.x + 100f, button.y + 240f))
        assertEquals("admin.cc/session/tickets" to mapOf("s" to "1"), s.opened.last())
    }

    @Test
    fun wideScreenPutsButtonInConversationPane() = Scene(three, w = 1200, h = 800, wide = true).use { s ->
        val badge = assertNotNull(s.center(s.human))
        s.save("wide-3")
        assertTrue(badge.x in 361f + 40f..361f + 70f, "오른쪽 대화 칸의 왼쪽 위: $badge")
        s.tap(Offset(badge.x - 15f, badge.y + 15f))
        s.save("wide-3-menu-open")
    }
}
