package com.stellaforge.moonlet.ui.shell

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.material3.SnackbarDuration
import androidx.compose.material3.SnackbarResult
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.input.nestedscroll.NestedScrollSource
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.core.ui.UiScreen
import com.stellaforge.moonlet.ui.common.ChromeVisibility
import com.stellaforge.moonlet.ui.common.LocalChromeVisibility
import com.stellaforge.moonlet.ui.common.SnackbarSpot
import com.stellaforge.moonlet.ui.common.snackbarBottom
import com.stellaforge.moonlet.ui.sdui.RenderScope
import com.stellaforge.moonlet.ui.sdui.ServerScreenContent
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.jsonPrimitive
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull
import kotlin.test.assertTrue

/**
 * 스낵바 자리(DV-444, 집주인 "스낵바도 같이 움직여야지 탭바랑"): 화면 틀 한 곳이 정한다.
 * - 폰: 탭 바 바로 위에 뜨고, 탭 바가 숨는 만큼 같이 내려온다(반쯤 숨으면 반만).
 * - 대화 화면(맨 아래 입력창): 입력창 위 — 키보드가 있어도(입력창이 키보드 바로 위) 입력창을 가리지 않는다.
 * - 넓은 화면(사이드바, 탭 바 없음): 화면 아래, 대화 화면이면 입력창 위.
 * 자리는 사람이 누르는 곳으로 잰다: 스낵바의 닫기(X)를 그 자리에서 눌러 닫히는지, 입력창의 보내기가 그대로 눌리는지.
 */
@OptIn(ExperimentalComposeUiApi::class)
class SnackbarPlacementTest {
    private val json = Json { ignoreUnknownKeys = true }

    // 서버 cc.py 세션 화면 모양(본문만 줄임). chat=false면 입력창 없는 보통 화면.
    private fun screen(chat: Boolean) = json.decodeFromString<UiScreen>(
        """{"route":"admin.cc/session","params":{"s":"3"},"title":"세션","stick_bottom":$chat,
           "body":[${(1..40).joinToString(",") { """{"type":"text","text":"줄 $it"}""" }}]
           ${if (chat) ""","composer":{"id":"msg","send":{"type":"call","name":"send","args":{}},"placeholder":"메시지를 적어요"}""" else ""}}""",
    )

    private class Run(val scene: ImageComposeScene, val spot: SnackbarSpot, val sent: List<String>, val result: () -> SnackbarResult?)

    private fun run(height: Int, chat: Boolean, frame: String, hidden: Float = 0f, keyboardUp: Boolean = false, block: Run.() -> Unit) {
        val spot = SnackbarSpot()
        val sent = mutableListOf<String>()
        var result: SnackbarResult? = null
        val form = mutableStateMapOf<String, JsonElement>("msg" to JsonPrimitive("안녕"))
        val scope = RenderScope(baseUrl = "", form = form, onCommands = { c -> c.forEach { sent += it["name"]!!.jsonPrimitive.content } },
                                onEdit = { id, v -> form[id] = v })
        val chrome = ChromeVisibility(maxHidePx = 1f).also {
            if (hidden > 0f) it.connection.onPostScroll(Offset(0f, -hidden), Offset.Zero, NestedScrollSource.Drag)
        }
        val s = screen(chat)
        val list = LazyListState()
        val width = if (frame == WIDE) WIDE_WIDTH else WIDTH
        val scene = ImageComposeScene(width, height, Density(1f)) {
            MoonletTheme(ThemeMode.LIGHT) {
                LaunchedEffect(spot) { result = spot.host.showSnackbar("할 일을 끝냈어요", withDismissAction = true, duration = SnackbarDuration.Indefinite) }
                if (frame == PHONE) {
                    PhoneFrame(topBar = {}, bottomBar = { Box(Modifier.fillMaxWidth().height(BAR.dp)) }, snackbar = spot, chrome = chrome,
                               keyboardUp = keyboardUp) {
                        CompositionLocalProvider(LocalChromeVisibility provides chrome) {
                            ServerScreenContent(s, s.title, scope, list, loading = false, error = null, onRefresh = {}, onBack = {})
                        }
                    }
                } else {
                    WideFrame(sidebar = { Box(Modifier.width(SIDEBAR.dp).fillMaxHeight()) }, snackbar = spot) {
                        ServerScreenContent(s, s.title, scope, list, loading = false, error = null, onRefresh = {}, onBack = {})
                    }
                }
            }
        }
        try {
            frames(scene)
            Run(scene, spot, sent) { result }.block()
        } finally {
            scene.close()
        }
    }

    // 스낵바가 나오고 닫히는 움직임이 거꾸로 돌지 않게 시각은 앞으로만 간다.
    private var clock = 0L

    private fun frames(scene: ImageComposeScene) {
        repeat(60) { clock += 16_000_000L; scene.render(clock) }
    }

    private fun Run.tap(x: Float, y: Float) {
        val at = Offset(x, y)
        scene.sendPointerEvent(PointerEventType.Move, at)
        scene.sendPointerEvent(PointerEventType.Press, at)
        scene.sendPointerEvent(PointerEventType.Release, at)
        frames(scene)
    }

    /**
     * 스낵바 아래 끝이 화면 아래에서 [bottom]만큼 위라면, 그 한 줄 스낵바(48dp)의 닫기(X)를 누르면 닫힌다. 그보다 아래를 누르면 닫히지 않는다.
     * [right]는 스낵바 오른쪽 끝(폰은 화면 끝에서 16 + 12dp 안, 넓은 화면은 최대 폭 600dp로 본문 가운데).
     * 스낵바 자체가 바깥에 12dp를 두므로 아래 끝은 [bottom] + 16 + 12dp, 닫기(48dp)의 가운데는 그 위 24dp.
     */
    private fun Run.assertSnackbarAt(right: Float, height: Int, bottom: Float, why: String) {
        val xX = right - 24f
        val snackBottom = height - bottom - 16f - 12f
        tap(xX, snackBottom + 10f)
        assertNull(result(), "$why: 스낵바 아래 끝보다 낮은 자리는 스낵바가 아니다")
        tap(xX, snackBottom - 24f)
        assertEquals(SnackbarResult.Dismissed, result(), "$why: 아래 끝이 화면 아래에서 ${bottom}dp + 16dp 위")
    }

    @Test
    fun bottomIsVisibleTabBarOrComposerWhicheverIsHigher() {
        assertEquals(76.dp, snackbarBottom(76.dp, 0f, 0.dp))
        assertEquals(38.dp, snackbarBottom(76.dp, 0.5f, 0.dp))
        assertEquals(0.dp, snackbarBottom(76.dp, 1f, 0.dp))
        assertEquals(64.dp, snackbarBottom(0.dp, 0f, 64.dp))
        assertEquals(64.dp, snackbarBottom(76.dp, 1f, 64.dp))
    }

    @Test
    fun phoneSnackbarFollowsTabBar() {
        for (hidden in listOf(0f, 0.5f, 1f)) {
            run(HEIGHT, chat = false, frame = PHONE, hidden = hidden) {
                assertSnackbarAt(PHONE_RIGHT, HEIGHT, BAR * (1f - hidden), "탭 바 숨김 $hidden")
            }
        }
    }

    @Test
    fun chatSnackbarSitsAboveComposerWithAndWithoutKeyboard() {
        for (keyboardUp in listOf(false, true)) {
            val h = if (keyboardUp) HEIGHT - 300 else HEIGHT
            for (hidden in listOf(0f, 1f)) {
                run(h, chat = true, frame = PHONE, hidden = hidden, keyboardUp = keyboardUp) {
                    val composer = spot.composerHeight.value
                    assertTrue(composer >= 48f, "입력창 높이를 틀에 알렸다($composer)")
                    // 입력창 보내기(아래 끝에서 8 + 24dp)는 스낵바에 가리지 않고 그대로 눌린다.
                    tap(WIDTH - 44f, h - 8f - 24f)
                    assertEquals(listOf("send"), sent, "키보드=$keyboardUp 숨김=$hidden: 입력창이 가려지지 않는다")
                    assertNull(result(), "입력창을 눌러도 스낵바는 그대로")
                    assertSnackbarAt(PHONE_RIGHT, h, composer,"대화 화면 키보드=$keyboardUp 숨김=$hidden")
                }
            }
        }
    }

    @Test
    fun wideSnackbarAtBottomOrAboveComposer() {
        run(HEIGHT, chat = false, frame = WIDE) { assertSnackbarAt(WIDE_RIGHT, HEIGHT, 0f, "넓은 화면") }
        run(HEIGHT, chat = true, frame = WIDE) {
            val composer = spot.composerHeight.value
            assertTrue(composer >= 48f, "입력창 높이를 틀에 알렸다($composer)")
            tap(WIDE_WIDTH - 44f, HEIGHT - 8f - 24f)
            assertEquals(listOf("send"), sent, "넓은 화면 대화: 입력창이 가려지지 않는다")
            assertSnackbarAt(WIDE_RIGHT, HEIGHT, composer, "넓은 화면 대화")
        }
    }

    private companion object {
        const val PHONE = "phone"
        const val WIDE = "wide"
        const val WIDTH = 360
        const val HEIGHT = 640
        const val WIDE_WIDTH = 1024
        const val SIDEBAR = 260
        const val BAR = 76
        const val PHONE_RIGHT = WIDTH - 16f - 12f
        const val WIDE_RIGHT = SIDEBAR + (WIDE_WIDTH - SIDEBAR) / 2f + 300f - 12f
    }
}
