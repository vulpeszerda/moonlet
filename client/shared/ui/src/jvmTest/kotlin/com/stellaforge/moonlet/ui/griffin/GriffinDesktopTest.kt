package com.stellaforge.moonlet.ui.griffin

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.Surface
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.remember
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.InternalComposeUiApi
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.input.key.Key
import androidx.compose.ui.input.key.KeyEvent
import androidx.compose.ui.input.key.KeyEventType
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.layout.onGloballyPositioned
import androidx.compose.ui.layout.positionInRoot
import androidx.compose.ui.text.input.TextFieldValue
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.core.griffin.GriffinList
import com.stellaforge.moonlet.core.griffin.GriffinRepository
import com.stellaforge.moonlet.core.griffin.GriffinView
import com.stellaforge.moonlet.core.griffin.OpResult
import com.stellaforge.moonlet.core.griffin.Waiting
import com.stellaforge.moonlet.core.griffin.WaitingItem
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.ui.common.LocalBottomBarInset
import com.stellaforge.moonlet.ui.common.LocalTopBar
import com.stellaforge.moonlet.ui.common.MoonletTopBar
import com.stellaforge.moonlet.ui.common.ScreenScaffold
import com.stellaforge.moonlet.ui.common.TopBarState
import com.stellaforge.moonlet.ui.sdui.LocalOpenedLink
import com.stellaforge.moonlet.ui.sdui.PaneRole
import com.stellaforge.moonlet.ui.sdui.PaneStrip
import com.stellaforge.moonlet.ui.theme.MoonletIcons
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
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
 * 그리핀 알파 데스크톱(LEADER-724 4). 데이터는 서버가 가짜 엔진으로 실제로 낸 것(resources/griffin/list-*.json — 서버 `GET /api/cc/list`·대화).
 * - 넓은 창: 왼쪽 네이티브 세션 목록 · 오른쪽 대화. 왼쪽 줄을 누르면 그 세션을 열고, 오른쪽에 열린 줄은 칠해진다.
 * - 폰: 레포 목록 · 세션 목록을 한 칸으로 그린다(목록 → 대화로 넘어가는 스택은 GriffinListStackTest).
 * - 단축키: Enter 보내기 · Shift+Enter 줄바꿈 · ⌘/Ctrl+Enter 보내기 · Esc 중지 · ↑ 마지막 글 고치기 · ⌘/Ctrl+F 찾기.
 *   입력창 아래 안내는 실제 보내는 키(Enter)로 적는다(UP-235).
 * 그림은 build/griffin-desktop/에 남긴다(PR·결과 첨부용).
 */
@OptIn(ExperimentalComposeUiApi::class, InternalComposeUiApi::class)
class GriffinDesktopTest {
    private val out = File("build/griffin-desktop").apply { mkdirs() }
    private val json = Json { ignoreUnknownKeys = true }
    private fun res(name: String) = javaClass.getResource("/griffin/$name.json")!!.readText()
    private val home = json.decodeFromString(GriffinList.serializer(), res("list-home"))
    private val repo1 = json.decodeFromString(GriffinList.serializer(), res("list-repo1"))
    private val view = json.decodeFromString(GriffinView.serializer(), res("list-session"))

    private class Repo(val list: GriffinList, var view: GriffinView) : GriffinRepository {
        val ops = mutableListOf<Pair<String, JsonObject>>()
        override suspend fun view(sid: Int, pages: Int, since: Int?) = view
        override suspend fun op(sid: Int, name: String, args: JsonObject): OpResult {
            ops += name to args
            return if (name == "cancel_waiting") OpResult(text = "대기열에서 고칠 글") else OpResult()
        }
        override suspend fun list(params: Map<String, String>, q: String) = list
    }

    private fun listState(data: GriffinList, params: Map<String, String>) =
        GriffinListState(Repo(data, view), params, CoroutineScope(Dispatchers.Unconfined)).also { runBlocking { it.load() } }

    private fun session(repo: Repo) = GriffinSession(repo, view.id, CoroutineScope(Dispatchers.Unconfined)).also { runBlocking { it.load() } }

    private inner class Scene(w: Int, h: Int, val density: Int, mode: ThemeMode = ThemeMode.LIGHT, content: @Composable () -> Unit) : AutoCloseable {
        var soft = 0
        private var t = 0L
        val scene = ImageComposeScene(w * density, h * density, Density(density.toFloat())) {
            MoonletTheme(mode, 1f) {
                soft = MoonletTheme.colors.accentSoft.toArgb()
                CompositionLocalProvider(LocalBottomBarInset provides 0.dp) {
                    Surface(Modifier.fillMaxSize(), color = MoonletTheme.colors.bg) { content() }
                }
            }
        }

        fun frames(n: Int = 30) = repeat(n) { scene.render(t); t += 16_000_000L }
        fun image(): Image = scene.render(t)

        fun tap(xDp: Float, yDp: Float) {
            val at = Offset(xDp * density, yDp * density)
            scene.sendPointerEvent(PointerEventType.Move, at)
            scene.sendPointerEvent(PointerEventType.Press, at)
            frames(3)
            scene.sendPointerEvent(PointerEventType.Release, at)
            frames(20)
        }

        fun key(key: Key, command: Boolean = false, shift: Boolean = false) {
            val mac = org.jetbrains.skiko.hostOs.isMacOS
            for (type in listOf(KeyEventType.KeyDown, KeyEventType.KeyUp)) {
                scene.sendKeyEvent(KeyEvent(key, type, isMetaPressed = command && mac, isCtrlPressed = command && !mac, isShiftPressed = shift))
                frames(2)
            }
            frames(10)
        }

        fun save(name: String) = File(out, "$name.png").writeBytes(image().encodeToData(EncodedImageFormat.PNG)!!.bytes)

        /** [x0, x1) dp 칸에서 accent_soft 픽셀 수(열린 줄 칠하기 — 상단 바 '알파' 알약도 같은 색이라 [y0] 아래만). */
        fun softIn(x0: Int, x1: Int, y0: Int): Int {
            val b = Bitmap.makeFromImage(image())
            return (y0 * density until b.height step 2).sumOf { y -> (x0 * density until x1 * density step 2).count { x -> b.getColor(x, y) == soft } }
        }

        override fun close() = scene.close()
    }

    @Test
    fun widePaneShowsNativeSessionListLeftAndConversationRight() {
        val opened = mutableListOf<Pair<String, Map<String, String>>>()
        val list = listState(repo1, mapOf("r" to "1"))
        val talk = session(Repo(repo1, view))
        val now = "admin.cc/session" to mapOf("s" to view.id.toString())
        for (mode in listOf(ThemeMode.LIGHT, ThemeMode.DARK)) Scene(W, H, 1, mode) {
            PaneStrip(listOf("list", "talk")) { item, role ->
                if (item == "list") {
                    CompositionLocalProvider(LocalOpenedLink provides now.takeIf { role == PaneRole.Left }) {
                        GriffinListScreen(list, emptyFlow(), remember { LazyListState() }, title = null, onBack = { },
                            onOpen = { r, p -> opened += r to p }, opened = LocalOpenedLink.current, live = false)
                    }
                } else {
                    GriffinSessionScreen(talk, emptyFlow(), remember { LazyListState() }, "", onBack = null, onOpen = { _, _ -> },
                        onOpenUrl = {}, onLeave = {}, onFold = {}, live = false)
                }
            }
        }.use { s ->
            s.frames(40)
            s.save(if (mode == ThemeMode.LIGHT) "1-two-pane" else "1-two-pane.dark")
            if (mode == ThemeMode.DARK) return@use
            assertTrue(s.softIn(0, 360, 100) > 500, "오른쪽에 열린 세션 줄을 왼쪽 목록에서 칠한다")
            // 왼쪽 칸(360dp)을 위에서부터 눌러 첫 세션 줄을 찾는다 — 첫 줄은 서버 목록 첫 세션
            var y = 60f
            while (opened.isEmpty() && y < H) {
                s.tap(150f, y)
                y += 8f
            }
            assertEquals("admin.cc/session" to mapOf("s" to repo1.sessions.first().id.toString()), opened.firstOrNull(), "왼쪽 줄을 누르면 그 세션을 연다")
        }
    }

    /** 넓은 창 머리 줄의 제목·경로 부제는 한 줄 말줄임(UP-234) — 긴 경로여도 머리 줄 높이가 짧은 경로와 같다. */
    @Test
    fun wideHeaderKeepsTitleAndPathOnOneLine() {
        fun contentTop(title: String, subtitle: String, name: String): Float {
            var top = -1f
            Scene(LEFT, 200, 2) {
                ScreenScaffold(title, loading = false, error = null, onBack = {}, subtitle = subtitle, badge = "알파",
                    leading = { IconButton(onClick = {}) { Icon(MoonletIcons.PanelClose, contentDescription = null) } },
                    actions = { repeat(2) { IconButton(onClick = {}) { Icon(MoonletIcons.Close, contentDescription = null) } } }) {
                    Box(Modifier.fillMaxSize().onGloballyPositioned { top = it.positionInRoot().y })
                }
            }.use { s ->
                s.frames(10)
                s.save(name)
            }
            return top
        }
        // 실제 서버 목록(list-repo1)의 제목·경로와 짧은 것을 맞댄다
        val short = contentTop("m", "/a", "6-wide-header-short")
        val long = contentTop(repo1.title, repo1.subtitle!!, "6-wide-header-long")
        assertEquals(short, long, "긴 경로 부제가 머리 줄을 늘리지 않는다")
        val longTitle = contentTop("아주 긴 레포 이름이 들어가 제목이 넘치는 경우", repo1.subtitle!!, "6-wide-header-long-title")
        // 한글 글꼴은 줄 높이가 조금 달라 짧은 한글 제목과 맞댄다
        val shortKo = contentTop("짧은", "/a", "6-wide-header-short-ko")
        assertEquals(shortKo, longTitle, "긴 제목도 한 줄로 줄인다('알파' 알약은 늘 보인다)")
    }

    @Test
    fun phoneListsDrawOnePane() {
        for ((name, data, params) in listOf(Triple("2-phone-home", home, emptyMap()), Triple("3-phone-repo", repo1, mapOf("r" to "1")))) {
            val state = listState(data, params)
            val topBar = TopBarState()
            Scene(360, 640, 2) {
                Column {
                    MoonletTopBar(topBar)
                    CompositionLocalProvider(LocalTopBar provides topBar) {
                        GriffinListScreen(state, emptyFlow(), remember { LazyListState() }, title = if (params.isEmpty()) "그리핀 알파" else null,
                            onBack = if (params.isEmpty()) null else ({}), onOpen = { _, _ -> }, live = false)
                    }
                }
            }.use { s ->
                s.frames(40)
                s.save(name)
                assertEquals(if (params.isEmpty()) "그리핀 알파" else "moonlet", topBar.title)
            }
        }
    }

    @Test
    fun shortcutsSendStopRecallAndFind() {
        val repo = Repo(repo1, view)
        val talk = session(repo)
        Scene(DESK, H, 1) {
            GriffinSessionScreen(talk, emptyFlow(), remember { LazyListState() }, "", onBack = null, onOpen = { _, _ -> },
                onOpenUrl = {}, onLeave = {}, live = false)
        }.use { s ->
            s.frames(30)
            s.save("4-shortcut-hint")
            // 입력창(맨 아래 카드, 아래 안내 한 줄 위)을 눌러 포커스
            s.tap(DESK / 3f, H - 60f)
            // ↑(빈 입력창): 대기 글이 없고 보내지 못한 말도 없으면 마지막 내 말을 입력창으로
            s.key(Key.DirectionUp)
            val last = view.items.last { it.type == "user" }.text!!
            assertEquals(last, talk.text.text, "↑ → 마지막 내 말을 입력창으로")
            // ⌘/Ctrl+Enter 보내기
            talk.text = TextFieldValue("단축키로 보냄")
            s.frames(5)
            s.key(Key.Enter, command = true)
            assertEquals("send", repo.ops.lastOrNull()?.first, "⌘/Ctrl+Enter → 보내기")
            assertEquals("", talk.text.text)
            // 안내 문구대로 Enter는 보내고 Shift+Enter는 보내지 않는다(UP-235)
            talk.text = TextFieldValue("엔터로 보냄")
            s.frames(5)
            s.key(Key.Enter)
            assertEquals(2, repo.ops.count { it.first == "send" }, "Enter → 보내기")
            talk.text = TextFieldValue("줄바꿈")
            s.frames(5)
            s.key(Key.Enter, shift = true)
            assertEquals(2, repo.ops.count { it.first == "send" }, "Shift+Enter는 보내지 않는다")
            talk.text = TextFieldValue("")
            s.frames(5)
            // Esc: 답이 돌고 있으면(composer.stop) 중지
            s.key(Key.Escape)
            assertEquals("stop", repo.ops.lastOrNull()?.first, "Esc → 중지")
            // ⌘/Ctrl+F: 찾기 칸. 찾기 칸이 열려 있으면 Esc는 찾기 칸을 닫는다(중지하지 않는다)
            s.key(Key.F, command = true)
            assertTrue(talk.find.open, "⌘/Ctrl+F → 찾기 칸")
            s.save("5-find-shortcut")
            val before = repo.ops.size
            s.key(Key.Escape)
            assertTrue(!talk.find.open, "찾기 칸의 Esc는 칸을 닫는다")
            assertEquals(before, repo.ops.size, "찾기 칸을 닫는 Esc는 중지를 부르지 않는다")
        }
        // 대기 글이 있으면 ↑는 가장 늦은 대기 글을 대기열에서 빼 입력창으로(정말 고친다)
        val queued = Repo(repo1, view.copy(waiting = Waiting(listOf(WaitingItem(7, "대기열에서 고칠 글")))))
        val s2 = session(queued)
        assertTrue(s2.recallLast())
        runBlocking { kotlinx.coroutines.delay(50) }
        assertEquals("cancel_waiting", queued.ops.single().first)
        assertEquals("대기열에서 고칠 글", s2.text.text)
    }

    private companion object {
        const val W = 1100
        const val DESK = 900
        const val LEFT = 360
        const val H = 700
    }
}
