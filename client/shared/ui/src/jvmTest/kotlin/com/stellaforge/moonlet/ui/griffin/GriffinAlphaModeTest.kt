package com.stellaforge.moonlet.ui.griffin

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.wrapContentHeight
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.material3.Surface
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.Alignment
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Rect
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.layout.boundsInRoot
import androidx.compose.ui.layout.onGloballyPositioned
import androidx.compose.ui.unit.Density
import com.russhwolf.settings.PropertiesSettings
import com.stellaforge.moonlet.core.griffin.GriffinRepository
import com.stellaforge.moonlet.core.griffin.GriffinView
import com.stellaforge.moonlet.core.griffin.OpResult
import com.stellaforge.moonlet.core.settings.GriffinAlphaStore
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.ui.common.LocalTopBar
import com.stellaforge.moonlet.ui.common.MoonletTopBar
import com.stellaforge.moonlet.ui.common.TopBarState
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.theme.Space
import java.io.File
import java.util.Properties
import kotlin.test.Test
import kotlin.test.assertFalse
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
 * 그리핀을 네이티브판으로 올린 뒤(집주인 지시 LEADER-743·744):
 * - 대화 화면 제목 옆 '알파' 알약은 걷었다(LEADER-723에서 정한 대로).
 * - 대화 [⋮] 시트의 서버 메뉴 아래에 '알파 모드' 스위치가 있고, 값은 기기에 남는다(기본 꺼짐).
 * 그림은 build/griffin-alpha/에 남긴다(PR·결과 첨부용). 데이터는 서버가 가짜 엔진으로 낸 대화(resources/griffin/list-session.json).
 */
@OptIn(ExperimentalComposeUiApi::class)
class GriffinAlphaModeTest {
    private val out = File("build/griffin-alpha").apply { mkdirs() }
    private val view = Json { ignoreUnknownKeys = true }
        .decodeFromString(GriffinView.serializer(), javaClass.getResource("/griffin/list-session.json")!!.readText())

    @Test
    fun alphaModeIsOffByDefaultAndSurvivesRestart() {
        val settings = PropertiesSettings(Properties())
        val store = GriffinAlphaStore(settings)
        assertFalse(store.on.value, "기본은 꺼짐")
        store.set(true)
        assertTrue(GriffinAlphaStore(settings).on.value, "앱을 다시 만들어도 켜져 있다")
        store.set(false)
        assertFalse(GriffinAlphaStore(settings).on.value)
    }

    @Test
    fun menuSheetSwitchTogglesAndSavesWithoutClosing() {
        val settings = PropertiesSettings(Properties())
        val store = GriffinAlphaStore(settings)
        var sheet = Rect.Zero
        var ran = false
        var closed = false
        Scene(WIDTH, SHEET_HEIGHT) {
            val on by store.on.collectAsState()
            CompositionLocalProvider(LocalGriffinAlpha provides GriffinAlpha(on, store::set)) {
                // 시트 높이만큼만 잰다(바탕 Surface가 화면 높이를 최소 높이로 준다)
                Column(Modifier.wrapContentHeight(Alignment.Top).onGloballyPositioned { sheet = it.boundsInRoot() }) {
                    SessionMenuSheet(view.title, view.menu, run = { ran = true }, close = { closed = true })
                }
            }
        }.use { s ->
            assertTrue(view.menu.isNotEmpty(), "실제 서버 메뉴가 위 카드에 있다")
            s.save("menu-sheet-off")
            // 시트 맨 아래 카드가 알파 카드다: 아래 여백(Space.XL) 바로 위 20dp 줄을 누른다
            val y = sheet.bottom - (Space.XL.value + 20f) * DENSITY
            s.tap(80f * DENSITY, y)
            assertTrue(store.on.value, "줄(글자 쪽)을 누르면 켜진다")
            assertTrue(GriffinAlphaStore(settings).on.value, "바로 저장한다")
            assertFalse(closed, "시트는 닫지 않는다")
            assertFalse(ran, "서버 메뉴 줄을 누른 게 아니다")
            s.save("menu-sheet-on")
            // 스위치 자체(오른쪽 끝)를 눌러도 바뀐다
            s.tap(sheet.right - (Space.LG.value + 36f) * DENSITY, y)
            assertFalse(store.on.value, "스위치를 누르면 꺼진다")
        }
    }

    @Test
    fun nativeSessionHasNoAlphaBadge() {
        val topBar = TopBarState()
        val session = GriffinSession(FixedRepo(view), view.id, CoroutineScope(Dispatchers.Unconfined))
        runBlocking { session.load() }
        var badge: String? = "?"
        var pill = emptyList<Int>()
        Scene(WIDTH, PHONE_HEIGHT) {
            Column {
                MoonletTopBar(topBar)
                CompositionLocalProvider(LocalTopBar provides topBar) {
                    GriffinSessionScreen(session, emptyFlow(), remember { LazyListState() }, "", onBack = {}, onOpen = { _, _ -> },
                        onOpenUrl = {}, onLeave = {}, live = false)
                }
            }
        }.use { s ->
            s.save("session-phone")
            badge = topBar.badge
            val b = Bitmap.makeFromImage(s.image())
            pill = (0 until BAR * DENSITY).flatMap { y -> (0 until WIDTH * DENSITY).filter { x -> b.getColor(x, y) == s.soft } }
        }
        assertNull(badge, "제목 옆 '알파' 표시가 없다")
        assertTrue(pill.isEmpty(), "상단 바에 알약이 없다")
    }

    /** 시트 그림(폰 폭)과 넓은 창 폭 그림, 다크까지 — 첨부용. */
    @Test
    fun drawMenuSheetVariants() {
        for ((name, w, mode) in listOf(Triple("menu-sheet-dark", WIDTH, ThemeMode.DARK), Triple("menu-sheet-desktop", DESKTOP_WIDTH, ThemeMode.LIGHT))) {
            Scene(w, SHEET_HEIGHT, mode) {
                CompositionLocalProvider(LocalGriffinAlpha provides GriffinAlpha(true) {}) {
                    Column { SessionMenuSheet(view.title, view.menu, run = {}, close = {}) }
                }
            }.use { it.save(name) }
        }
    }

    private inner class Scene(w: Int, h: Int, mode: ThemeMode = ThemeMode.LIGHT, content: @Composable () -> Unit) : AutoCloseable {
        var soft = 0
        private var t = 0L
        val scene = ImageComposeScene(w * DENSITY, h * DENSITY, Density(DENSITY.toFloat())) {
            MoonletTheme(mode, 1f) {
                soft = MoonletTheme.colors.accentSoft.toArgb()
                Surface(Modifier.fillMaxSize(), color = MoonletTheme.colors.bg) { content() }
            }
        }

        init { frames() }

        fun frames(n: Int = 30) = repeat(n) { scene.render(t); t += 16_000_000L }
        fun image(): Image = scene.render(t)
        fun save(name: String) = File(out, "$name.png").writeBytes(image().encodeToData(EncodedImageFormat.PNG)!!.bytes)

        fun tap(x: Float, y: Float) {
            val at = Offset(x, y)
            scene.sendPointerEvent(PointerEventType.Move, at)
            scene.sendPointerEvent(PointerEventType.Press, at)
            frames(3)
            scene.sendPointerEvent(PointerEventType.Release, at)
            frames(20)
        }

        override fun close() = scene.close()
    }

    private class FixedRepo(private val view: GriffinView) : GriffinRepository {
        override suspend fun view(sid: Int, pages: Int, since: Int?) = view
        override suspend fun op(sid: Int, name: String, args: JsonObject) = OpResult()
    }

    private companion object {
        const val WIDTH = 360
        const val PHONE_HEIGHT = 640
        const val SHEET_HEIGHT = 520
        const val DESKTOP_WIDTH = 900
        const val BAR = 64
        const val DENSITY = 2
    }
}
