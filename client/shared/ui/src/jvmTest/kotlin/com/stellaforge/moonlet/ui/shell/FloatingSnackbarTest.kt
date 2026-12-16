package com.stellaforge.moonlet.ui.shell

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.material3.SnackbarDuration
import androidx.compose.material3.SnackbarResult
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.remember
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.input.nestedscroll.NestedScrollSource
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import com.russhwolf.settings.PropertiesSettings
import com.stellaforge.moonlet.core.chat.ChatList
import com.stellaforge.moonlet.core.chat.ChatRepository
import com.stellaforge.moonlet.core.chat.ChatView
import com.stellaforge.moonlet.core.chat.OpResult
import com.stellaforge.moonlet.core.files.FileEntry
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.core.ui.UiScreen
import com.stellaforge.moonlet.ui.chat.ChatListScreen
import com.stellaforge.moonlet.ui.chat.ChatListState
import com.stellaforge.moonlet.ui.common.ChromeVisibility
import com.stellaforge.moonlet.ui.common.LocalChromeVisibility
import com.stellaforge.moonlet.ui.common.LocalTopBar
import com.stellaforge.moonlet.ui.common.SnackbarSpot
import com.stellaforge.moonlet.ui.common.TopBarState
import com.stellaforge.moonlet.ui.common.snackbarBottom
import com.stellaforge.moonlet.ui.files.DirState
import com.stellaforge.moonlet.ui.files.FileViewPrefs
import com.stellaforge.moonlet.ui.files.FolderBody
import com.stellaforge.moonlet.ui.files.LocalFilesDock
import com.stellaforge.moonlet.ui.sdui.RenderScope
import com.stellaforge.moonlet.ui.sdui.ServerScreenContent
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.emptyFlow
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import java.util.Properties
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull
import kotlin.test.assertTrue

/**
 * 스낵바가 아래 떠 있는 버튼(🔍·[+])을 가리지 않는다(issue #1096, 명세 UX-447).
 * 스낵바 아래 여백 = max(보이는 탭 바, 입력창, 떠 있는 것 위 끝 + 8dp). 떠 있는 것 위 끝은 화면이 [BottomFade]에 넘기는 값과 같다.
 * 시험 장면은 내비게이션 바가 0이라 🔍·[+] 아래 끝 = 16 + 탭 바 × (1 − 숨김), 위 끝 = 그 + 56dp(전송 띠가 보이면 + 띠 + 8dp).
 * 자리는 사람이 누르는 곳으로 잰다: 스낵바 닫기(X)를 그 자리에서 눌러 닫히는지, [+]를 누르면 스낵바가 아니라 [+]가 눌리는지.
 */
@OptIn(ExperimentalComposeUiApi::class)
class FloatingSnackbarTest {
    private val json = Json { ignoreUnknownKeys = true }

    private class Run(val scene: ImageComposeScene, val spot: SnackbarSpot, val result: () -> SnackbarResult?)

    private var clock = 0L

    private fun frames(scene: ImageComposeScene) = repeat(60) { clock += 16_000_000L; scene.render(clock) }

    private fun run(hidden: Float, content: @Composable () -> Unit, block: Run.() -> Unit) {
        val spot = SnackbarSpot()
        var result: SnackbarResult? = null
        val chrome = ChromeVisibility(maxHidePx = 1f).also {
            if (hidden > 0f) it.connection.onPostScroll(Offset(0f, -hidden), Offset.Zero, NestedScrollSource.Drag)
        }
        val scene = ImageComposeScene(WIDTH, HEIGHT, Density(1f)) {
            MoonletTheme(ThemeMode.LIGHT) {
                LaunchedEffect(spot) { result = spot.host.showSnackbar("휴지통으로 옮겼어요", withDismissAction = true, duration = SnackbarDuration.Indefinite) }
                PhoneFrame(topBar = {}, bottomBar = { Box(Modifier.fillMaxWidth().height(BAR.dp)) }, snackbar = spot, chrome = chrome) {
                    CompositionLocalProvider(LocalChromeVisibility provides chrome, LocalTopBar provides remember { TopBarState() }) { content() }
                }
            }
        }
        try {
            frames(scene)
            Run(scene, spot) { result }.block()
        } finally {
            scene.close()
        }
    }

    private fun Run.tap(x: Float, y: Float) {
        val at = Offset(x, y)
        scene.sendPointerEvent(PointerEventType.Move, at)
        scene.sendPointerEvent(PointerEventType.Press, at)
        scene.sendPointerEvent(PointerEventType.Release, at)
        frames(scene)
    }

    /** 스낵바 아래 여백이 [bottom]이면 보이는 면 아래 끝은 [bottom] + 16 + 12dp(SnackbarPlacementTest와 같은 잼), 닫기(X)는 그 위 24dp. */
    private fun Run.assertSnackbarAt(bottom: Float, why: String) {
        val snackBottom = HEIGHT - bottom - 16f - 12f
        tap(RIGHT - 24f, snackBottom + 10f)
        assertNull(result(), "$why: 스낵바 아래 끝보다 낮은 자리는 스낵바가 아니다")
        tap(RIGHT - 24f, snackBottom - 24f)
        assertEquals(SnackbarResult.Dismissed, result(), "$why: 스낵바 아래 여백 ${bottom}dp")
    }

    private fun buttonsBottom(hidden: Float) = 16f + BAR * (1f - hidden)

    @Test
    fun bottomIncludesFloatingTopPlusGap() {
        assertEquals(76.dp, snackbarBottom(76.dp, 0f, 0.dp, 0.dp), "떠 있는 것이 없으면 예전과 같다")
        assertEquals(156.dp, snackbarBottom(76.dp, 0f, 0.dp, 148.dp), "🔍·[+] 위 끝 148 + 8")
        assertEquals(80.dp, snackbarBottom(76.dp, 1f, 0.dp, 72.dp), "탭 바가 숨어도 버튼 위")
        assertEquals(200.dp, snackbarBottom(76.dp, 0f, 200.dp, 148.dp), "입력창이 더 높으면 입력창")
    }

    // ---- 파일 폴더(🔍 · [+] · 전송 띠) ----

    private val entries = (1..30).map { FileEntry("파일 $it.txt", "/Users/stella/Downloads/파일 $it.txt", "file", size = 2_048L * it, mime = "text/plain") }

    private fun dir() = DirState("server", "맥미니", "/Users/stella/Downloads", "/", "/").also { it.entries = entries; it.total = entries.size }

    @Composable
    private fun Folder(dock: Dp, onAdd: () -> Unit) {
        val p = remember { FileViewPrefs(PropertiesSettings(Properties())) }
        val s = remember { dir() }
        CompositionLocalProvider(LocalFilesDock provides dock) {
            FolderBody(s, rememberLazyListState(), p.arrange(s.entries.orEmpty(), ""), false, p, { _, _, _ -> }, {}, {}, null, {}, {}, {}, {}, {}, onAdd)
        }
    }

    @Test
    fun filesFolderSnackbarSitsAboveSearchAndAdd() {
        for (dock in listOf(0f, 48f)) for (hidden in listOf(0f, 0.5f, 1f)) {
            var added = 0
            run(hidden, { Folder(dock.dp) { added++ } }) {
                val why = "파일 폴더 전송 띠=$dock 숨김=$hidden"
                val buttons = buttonsBottom(hidden)
                val top = buttons + 56f + if (dock > 0f) dock + 8f else 0f
                assertEquals(top, spot.floatingTop.value, 0.5f, "$why: 🔍·[+](·전송 띠) 위 끝을 틀에 알렸다")
                // [+](오른쪽 아래 56dp 원) 가운데를 누르면 [+]가 눌리고 스낵바는 그대로다
                tap(WIDTH - 16f - 28f, HEIGHT - buttons - 28f)
                assertEquals(1, added, "$why: [+]가 스낵바에 가리지 않고 눌린다")
                assertNull(result(), "$why: [+]를 눌러도 스낵바는 그대로")
                assertSnackbarAt(top + 8f, why)
            }
        }
    }

    // ---- 그리핀 세션 목록(🔍 · [+ 새 세션]) ----

    private class Repo(val list: ChatList) : ChatRepository {
        override suspend fun view(sid: Int, pages: Int, since: Int?): ChatView = error("안 부름")
        override suspend fun list(params: Map<String, String>, q: String) = list
        override suspend fun op(sid: Int, name: String, args: JsonObject): OpResult = OpResult()
    }

    @Test
    fun griffinListSnackbarSitsAboveFab() {
        val list = json.decodeFromString(ChatList.serializer(), javaClass.getResource("/griffin/list-repo1.json")!!.readText())
        assertTrue(list.fab != null, "실제 서버 목록(list-repo1)에 [+ 새 세션]이 있다")
        val state = ChatListState(Repo(list), mapOf("r" to "1"), CoroutineScope(Dispatchers.Unconfined)).also { runBlocking { it.load() } }
        run(0f, { ChatListScreen(state, emptyFlow(), LazyListState(), title = null, onBack = {}, onOpen = { _, _ -> }, live = false) }) {
            val top = buttonsBottom(0f) + 56f
            assertEquals(top, spot.floatingTop.value, 0.5f, "그리핀 목록: [+ 새 세션] 위 끝을 틀에 알렸다")
            assertSnackbarAt(top + 8f, "그리핀 목록")
        }
    }

    // ---- SDUI 화면(떠 있는 버튼 · 🔍) — 서버 cc.py repo_sessions 모양(FabPlacementTest와 같은 것) ----

    private fun sduiScreen() = json.decodeFromString<UiScreen>(
        """{"route": "admin.cc/repo", "title": "moonlet", "search": {"placeholder": "세션 필터링"},
            "fab": {"type": "button", "label": "새 세션", "action": {"type": "navigate", "route": "admin.cc/new", "params": {"r": "1"}}},
            "body": [${(1..30).joinToString(",") { """{"type": "list_item", "headline": "세션 $it"}""" }}]}""",
    )

    @Test
    fun sduiFabScreenSnackbarSitsAboveFab() {
        val scope = RenderScope(baseUrl = "", form = mutableStateMapOf<String, JsonElement>(), onCommands = {}, onEdit = { _, _ -> })
        val s = sduiScreen()
        for (hidden in listOf(0f, 1f)) {
            run(hidden, { ServerScreenContent(s, s.title, scope, LazyListState(), loading = false, error = null, onBack = {}) }) {
                val top = buttonsBottom(hidden) + 56f
                assertEquals(top, spot.floatingTop.value, 0.5f, "SDUI fab 숨김=$hidden: 떠 있는 버튼 위 끝을 틀에 알렸다")
                assertSnackbarAt(top + 8f, "SDUI fab 숨김=$hidden")
            }
        }
    }

    @Test
    fun chatScreenWithComposerKeepsItsPlace() {
        // 입력창이 있는 화면은 입력창 높이만 알린다 — 스낵바 자리는 예전과 같다(SnackbarPlacementTest가 자리를 잰다)
        val scope = RenderScope(baseUrl = "", form = mutableStateMapOf<String, JsonElement>(), onCommands = {}, onEdit = { _, _ -> })
        val s = json.decodeFromString<UiScreen>(
            """{"route":"admin.cc/session","title":"세션","stick_bottom":true,"body":[{"type":"text","text":"줄"}],
               "composer":{"id":"msg","send":{"type":"call","name":"send","args":{}},"placeholder":"메시지를 적어요"}}""",
        )
        run(0f, { ServerScreenContent(s, s.title, scope, LazyListState(), loading = false, error = null, onBack = {}) }) {
            assertEquals(0f, spot.floatingTop.value, "입력창 화면은 떠 있는 것 높이를 따로 알리지 않는다")
            assertTrue(spot.composerHeight.value >= 48f, "입력창 높이는 알렸다")
            assertSnackbarAt(spot.composerHeight.value, "대화 화면")
        }
    }

    private companion object {
        const val WIDTH = 360
        const val HEIGHT = 640
        const val BAR = 76
        const val RIGHT = WIDTH - 16f - 12f
    }
}
