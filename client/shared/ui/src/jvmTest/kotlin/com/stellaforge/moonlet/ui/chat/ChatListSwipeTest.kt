package com.stellaforge.moonlet.ui.chat

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.material3.Surface
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.Alignment
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.input.pointer.PointerButton
import androidx.compose.ui.input.pointer.PointerButtons
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.core.chat.ChatDo
import com.stellaforge.moonlet.core.chat.ChatList
import com.stellaforge.moonlet.core.chat.ChatRepository
import com.stellaforge.moonlet.core.chat.ChatView
import com.stellaforge.moonlet.core.chat.OpResult
import com.stellaforge.moonlet.core.chat.SessionRow
import com.stellaforge.moonlet.core.chat.Undo
import com.stellaforge.moonlet.core.network.ApiException
import com.stellaforge.moonlet.ui.common.FrameSnackbar
import com.stellaforge.moonlet.ui.common.LocalBottomBarInset
import com.stellaforge.moonlet.ui.common.LocalSnackbar
import com.stellaforge.moonlet.ui.common.LocalTopBar
import com.stellaforge.moonlet.ui.common.MoonletTopBar
import com.stellaforge.moonlet.ui.common.SnackbarSpot
import com.stellaforge.moonlet.ui.common.TopBarState
import com.stellaforge.moonlet.ui.sdui.PaneStrip
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.core.settings.ThemeMode
import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNotNull
import kotlin.test.assertTrue
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.emptyFlow
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.int
import kotlinx.serialization.json.jsonPrimitive
import org.jetbrains.skia.Bitmap
import org.jetbrains.skia.EncodedImageFormat
import org.jetbrains.skia.Image

/**
 * 그리핀 네이티브 세션 목록의 밀어서 보관·줄 단위 애니메이션(집주인 지시 LEADER-771, 명세 UX-151 → DV-877).
 * - 서버가 swipe를 실은 줄만 왼쪽으로 밀린다(SDUI DV-484와 같은 규칙 — 답을 만드는 중·보관함 줄은 안 밀림).
 * - 끝까지 밀면 응답을 기다리지 않고 그 줄이 빠지고 아래 줄이 올라온다 → 알림 "보관했어요 [되돌리기]" → 되돌리면 그 자리에 다시.
 * - 실패하면 줄이 제자리로 돌아오고 에러 알림. 데스크톱은 줄 우클릭 메뉴 [보관].
 * - 같은 데이터를 다시 받으면 아무것도 움직이지 않는다.
 * 데이터는 서버가 가짜 엔진으로 낸 세션 목록(resources/griffin/list-repo1.json·list-archive.json)에 밀리는 줄 둘을 더한 것.
 * 그림은 build/griffin-swipe/(PR·결과 첨부용 연속 그림).
 */
@OptIn(ExperimentalComposeUiApi::class)
class ChatListSwipeTest {
    private val out = File("build/griffin-swipe").apply { mkdirs() }
    private val json = Json { ignoreUnknownKeys = true }
    private fun res(name: String) = json.decodeFromString(ChatList.serializer(), javaClass.getResource("/griffin/$name.json")!!.readText())
    private val repo1 = res("list-repo1")
    private val archive = res("list-archive")

    // 서버 목록: 답을 만드는 중(swipe 없음) · 새 답(swipe 있음). 밀린 줄 아래 줄이 올라오는 것을 보려고 밀리는 줄 둘을 더한다
    private val running = repo1.sessions.first { it.state == "running" }
    private val swipeable = repo1.sessions.first { it.swipe != null }
    private val rows = listOf(running, swipeable) + listOf(21 to "설정 화면 글자 크기 맞춰 줘", 22 to "로그인 오류 원인 찾아 줘").map { (id, t) ->
        swipeable.copy(id = id, title = t, state = "done", action = ChatDo("admin.cc/session", mapOf("s" to "$id")))
    }

    private class Repo(start: List<SessionRow>, val base: ChatList) : ChatRepository {
        var sessions = start
        val calls = mutableListOf<String>()
        var fail = false
        var hold: CompletableDeferred<Unit>? = null
        private val all = start.toList()
        override suspend fun view(sid: Int, pages: Int, since: Int?): ChatView = error("안 부름")
        override suspend fun list(params: Map<String, String>, q: String) = base.copy(sessions = sessions)
        override suspend fun op(sid: Int, name: String, args: JsonObject): OpResult {
            calls += "$name:$sid"
            hold?.await()
            if (fail) throw ApiException(500, "보관하지 못했어요")
            return when (name) {
                "archive" -> {
                    sessions = sessions.filter { it.id != sid }
                    OpResult("보관했어요", Undo(action = ChatDo(op = "reopen", args = JsonObject(mapOf("s" to JsonPrimitive(sid))))))
                }
                "reopen" -> {
                    val back = args["s"]!!.jsonPrimitive.int
                    sessions = all.filter { r -> r.id == back || sessions.any { it.id == r.id } }
                    OpResult("보관을 되돌렸어요")
                }
                else -> OpResult()
            }
        }
    }

    private fun state(repo: Repo, params: Map<String, String> = mapOf("r" to "1")) =
        ChatListState(repo, params, CoroutineScope(Dispatchers.Unconfined)).also { runBlocking { it.load() } }

    private inner class Scene(val w: Int, val h: Int, val d: Int, val mode: ThemeMode = ThemeMode.LIGHT, content: @Composable () -> Unit) : AutoCloseable {
        var soft = 0
        var bg = 0
        var undoInk = 0
        val spot = SnackbarSpot()
        private var t = 0L
        val scene = ImageComposeScene(w * d, h * d, Density(d.toFloat())) {
            MoonletTheme(mode, 1f) {
                soft = MoonletTheme.colors.accentSoft.toArgb()
                bg = MoonletTheme.colors.bg.toArgb()
                // 스낵바 [되돌리기] 글자색(M3 Snackbar 기본 actionColor = inversePrimary)
                undoInk = androidx.compose.material3.SnackbarDefaults.actionColor.toArgb()
                CompositionLocalProvider(LocalBottomBarInset provides 0.dp, LocalSnackbar provides spot) {
                    Surface(Modifier.fillMaxSize(), color = MoonletTheme.colors.bg) {
                        Box(Modifier.fillMaxSize()) {
                            content()
                            FrameSnackbar(spot, 0.dp, Modifier.align(Alignment.BottomCenter))
                        }
                    }
                }
            }
        }

        init { frames() }

        fun frames(n: Int = 30) = repeat(n) { scene.render(t); t += 16_000_000L }
        fun image(): Image = scene.render(t)
        fun save(name: String) = File(out, "$name.png").writeBytes(image().encodeToData(EncodedImageFormat.PNG)!!.bytes)
        fun pixel(xDp: Float, yDp: Float): Int = Bitmap.makeFromImage(image()).getColor((xDp * d).toInt(), (yDp * d).toInt())
        fun pixels(): IntArray = Bitmap.makeFromImage(image()).let { b -> IntArray(b.width * b.height) { b.getColor(it % b.width, it / b.width) } }

        /** [y0, y1) dp 띠(왼쪽 [x1] dp까지)의 accent_soft 픽셀 수 — 민 자리 뒤 "보관" 면. */
        fun softIn(y0: Float, y1: Float, x1: Int = w): Int {
            val b = Bitmap.makeFromImage(image())
            return ((y0 * d).toInt() until (y1 * d).toInt().coerceAtMost(b.height)).sumOf { y -> (0 until x1 * d step 2).count { x -> b.getColor(x, y) == soft } }
        }

        /**
         * 손가락 이벤트 시각은 장면 시계([t])로 준다. 빼면 실제 시계가 쓰여, 기계가 바쁠 때 이벤트 사이가 벌어져
         * 밀기 속도·판정이 달라지고 줄이 제자리로 돌아왔다(#651).
         */
        fun send(type: PointerEventType, at: Offset, buttons: PointerButtons? = null, button: PointerButton? = null) =
            scene.sendPointerEvent(type, at, timeMillis = t / 1_000_000L, buttons = buttons, button = button)

        /** 아래 [fromBottomDp] dp 띠에서 [color] 픽셀이 모인 곳의 가운데(dp). 없으면 null. */
        fun inkCenter(color: Int, fromBottomDp: Int = 120): Offset? {
            val b = Bitmap.makeFromImage(image())
            var n = 0; var sx = 0L; var sy = 0L
            for (y in (h - fromBottomDp) * d until h * d) for (x in 0 until w * d) if (b.getColor(x, y) == color) { n++; sx += x; sy += y }
            return if (n == 0) null else Offset(sx.toFloat() / n / d, sy.toFloat() / n / d)
        }

        fun tap(xDp: Float, yDp: Float) {
            val at = Offset(xDp * d, yDp * d)
            send(PointerEventType.Move, at)
            send(PointerEventType.Press, at)
            frames(3)
            send(PointerEventType.Release, at)
            frames(20)
        }

        /** [yDp] 줄을 [fromDp]에서 [toDp]까지 끈다. [release]가 거짓이면 누른 채 둔다(반쯤 민 모습). */
        fun drag(yDp: Float, fromDp: Float, toDp: Float, release: Boolean = true, press: Boolean = true) {
            val y = yDp * d
            if (press) {
                send(PointerEventType.Move, Offset(fromDp * d, y))
                send(PointerEventType.Press, Offset(fromDp * d, y))
            }
            repeat(20) { i -> send(PointerEventType.Move, Offset((fromDp + (toDp - fromDp) * (i + 1) / 20) * d, y)); frames(1) }
            if (release) send(PointerEventType.Release, Offset(toDp * d, y))
        }

        fun rightClick(xDp: Float, yDp: Float) {
            val at = Offset(xDp * d, yDp * d)
            send(PointerEventType.Move, at)
            send(PointerEventType.Press, at, buttons = PointerButtons(isSecondaryPressed = true), button = PointerButton.Secondary)
            send(PointerEventType.Release, at, buttons = PointerButtons(), button = PointerButton.Secondary)
            frames(25)
        }

        override fun close() = scene.close()
    }

    /** 목록 줄 key → 화면 위 가운데 y(dp). LazyColumn이 화면 아래 끝까지 닿으니 그 위치는 화면 높이 − 목록 높이. */
    private fun rowsY(list: LazyListState, s: Scene): Map<String, Float> {
        val info = list.layoutInfo
        val top = s.h * s.d - info.viewportSize.height - info.viewportStartOffset
        return info.visibleItemsInfo.associate { it.key.toString() to (top + it.offset + it.size / 2f) / s.d }
    }

    private fun phone(state: ChatListState, list: LazyListState, opened: MutableList<String> = mutableListOf(), mode: ThemeMode = ThemeMode.LIGHT) =
        Scene(PHONE_W, PHONE_H, 2, mode) {
        val topBar = androidx.compose.runtime.remember { TopBarState() }
        Column {
            MoonletTopBar(topBar)
            CompositionLocalProvider(LocalTopBar provides topBar) {
                ChatListScreen(state, emptyFlow(), list, title = null, onBack = {}, onOpen = { _, p -> opened += p["s"].orEmpty() }, live = false)
            }
        }
    }

    @Test
    fun phoneSwipeArchivesRowGoesAwayAndUndoBringsItBack() {
        val repo = Repo(rows, repo1)
        val st = state(repo)
        val list = LazyListState()
        val opened = mutableListOf<String>()
        phone(st, list, opened).use { s ->
            s.frames(20)
            s.save("phone-0-list")
            val y = rowsY(list, s)
            val target = "s:${swipeable.id}"
            // 자리 맞추기: 그 줄을 누르면 그 세션이 열린다
            s.tap(120f, y.getValue(target))
            assertEquals(listOf("${swipeable.id}"), opened, "줄 위치(${y}) 계산이 맞다")
            val belowBefore = y.getValue("s:21")

            // 1. 반쯤 민 모습 — 뒤에 accent_soft "보관" 면
            s.drag(y.getValue(target), PHONE_W - 20f, PHONE_W / 2f, release = false)
            s.save("phone-1-half")
            assertTrue(s.softIn(y.getValue(target) - 20, y.getValue(target) + 20) > 2_000, "민 자리 뒤에 '보관' 면(accent_soft)")
            // 2. 끝까지 밀어 놓음 — 응답을 기다리는 동안에도 줄은 이미 빠진다(hold)
            repo.hold = CompletableDeferred()
            // 화면 30% 자리에서 놓고 한 장면씩(16ms): 줄이 스스로 끝까지 밀려 나가고 → 아래 줄이 올라온다
            val drawn = s.pixels()
            s.drag(y.getValue(target), PHONE_W / 2f, PHONE_W * 0.3f, release = false, press = false)
            s.frames(10)
            assertTrue(repo.calls.isEmpty(), "반을 넘겨도 손을 떼기 전(줄이 끝까지 나가기 전)에는 보관하지 않는다")
            s.send(PointerEventType.Release, Offset(PHONE_W * 0.3f * s.d, y.getValue(target) * s.d))
            repeat(48) { i -> s.frames(1); if (i % 2 == 0) s.save("phone-2-leaving-%02d".format(i)) }
            assertFalse(drawn.contentEquals(s.pixels()))
            assertEquals(listOf("archive:${swipeable.id}"), repo.calls, "확인 없이 바로 보관")
            s.frames(40)
            val gone = rowsY(list, s)
            assertFalse(target in gone, "응답 전에 줄이 빠진다")
            assertEquals(y.getValue(target), gone.getValue("s:21"), 1f, "아래 줄이 그 자리로 올라온다(전 $belowBefore)")
            // 3. 응답 → 알림 "보관했어요 [되돌리기]"
            repo.hold!!.complete(Unit)
            repo.hold = null
            s.frames(30)
            s.save("phone-3-toast")
            assertEquals("보관했어요", s.spot.host.currentSnackbarData?.visuals?.message)
            assertEquals("되돌리기", s.spot.host.currentSnackbarData?.visuals?.actionLabel)
            // 4. [되돌리기] → 다시 열기, 그 자리에 다시 나타난다
            // [되돌리기]는 글자색으로 자리를 찾아 한 번만 누른다. 알림은 실제 시계 5초 뒤 사라지는데(showUndo),
            // 예전처럼 격자를 여러 번 눌러 찾으면 전체 묶음에서 기계가 바쁠 때 그 사이 5초가 지나 실패했다(#1048)
            val undoAt = assertNotNull(s.inkCenter(s.undoInk), "알림에 [되돌리기] 글자가 보인다")
            s.tap(undoAt.x, undoAt.y)
            assertTrue("reopen:${swipeable.id}" in repo.calls, "알림의 [되돌리기]는 다시 열기")
            s.frames(5)
            s.save("phone-4-undo-appearing")
            s.frames(40)
            s.save("phone-4-undone")
            val back = rowsY(list, s)
            assertEquals(listOf("archive:${swipeable.id}", "reopen:${swipeable.id}"), repo.calls, "되살아난 줄이 다시 보관되지 않는다")
            assertEquals(y.getValue(target), back[target] ?: -1f, 1f, "되돌리면 같은 자리에 다시")
            assertEquals(belowBefore, back.getValue("s:21"), 1f)
        }
    }

    @Test
    fun runningAndArchivedRowsDoNotSwipe() {
        val repo = Repo(rows, repo1)
        val list = LazyListState()
        phone(state(repo), list).use { s ->
            s.frames(20)
            val y = rowsY(list, s).getValue("s:${running.id}")
            s.drag(y, PHONE_W - 20f, PHONE_W / 2f, release = false)
            s.save("phone-5-running-held")
            assertEquals(0, s.softIn(y - 20, y + 20), "답을 만드는 중인 줄은 밀리지 않는다(뒤 면이 안 보인다)")
            s.send(PointerEventType.Release, Offset(PHONE_W / 2f * s.d, y * s.d))
            s.frames(40)
            assertTrue(repo.calls.none { it.startsWith("archive") })
            assertTrue("s:${running.id}" in rowsY(list, s))
        }
        assertTrue(archive.sessions.isNotEmpty() && archive.sessions.all { it.swipe == null }, "서버가 보관함 줄에는 swipe를 싣지 않는다")
        val arch = Repo(archive.sessions, archive)
        val alist = LazyListState()
        phone(state(arch, mapOf("archive" to "1")), alist).use { s ->
            s.frames(20)
            val y = rowsY(alist, s).getValue("s:${archive.sessions.first().id}")
            s.drag(y, PHONE_W - 20f, PHONE_W / 2f, release = false)
            s.save("phone-6-archive-held")
            assertEquals(0, s.softIn(y - 20, y + 20), "보관함 줄은 밀리지 않는다")
            s.send(PointerEventType.Release, Offset(PHONE_W / 2f * s.d, y * s.d))
            s.frames(40)
            assertTrue(arch.calls.isEmpty())
        }
    }

    @Test
    fun darkRestingSwipeRowKeepsScreenBackground() {
        // #554: 줄 내용 뒤를 surface로 칠해 다크에서 밀 수 있는 줄만 밝은 띠로 보였다. 쉬는 모습은 밀 수 없는 줄과 같은 화면 바탕이어야 한다
        val repo = Repo(rows, repo1)
        val list = LazyListState()
        phone(state(repo), list, mode = ThemeMode.DARK).use { s ->
            s.frames(20)
            s.save("phone-8-dark-rest")
            val y = rowsY(list, s)
            // 줄 왼쪽 안쪽 여백(글이 시작하기 전) 자리
            for (key in listOf("s:${running.id}", "s:${swipeable.id}", "s:21", "s:22")) {
                assertEquals(s.bg, s.pixel(4f, y.getValue(key)), "$key 줄 바탕 = 화면 바탕($y)")
            }
            // 밀면 드러난 자리에만 '보관' 면 — 밀린 줄 내용 아래로는 비치지 않는다
            val t = y.getValue("s:${swipeable.id}")
            s.drag(t, PHONE_W - 20f, PHONE_W / 2f, release = false)
            s.save("phone-9-dark-half")
            assertTrue(s.softIn(t - 20, t + 20) > 2_000, "민 자리 뒤에 '보관' 면(accent_soft)")
            assertEquals(0, s.softIn(t - 20, t + 20, PHONE_W / 2 - 40), "밀린 줄 내용 아래로 '보관' 면이 비치지 않는다")
        }
    }

    @Test
    fun failedArchivePutsRowBackWithError() {
        val repo = Repo(rows, repo1).apply { fail = true }
        val list = LazyListState()
        phone(state(repo), list).use { s ->
            s.frames(20)
            val y = rowsY(list, s)
            s.drag(y.getValue("s:${swipeable.id}"), PHONE_W - 20f, 4f)
            s.frames(60)
            s.save("phone-7-failed")
            // 한 번 흔들렸다(DV-887, 전체 시험 중 한 번 — 그때 어느 줄이 틀렸는지 남지 않았다). 다음에 틀리면 그 상태를 한꺼번에 보게 한다(DV-899)
            val target = y.getValue("s:${swipeable.id}")
            val seen = "calls=${repo.calls} · 줄 전=$y 후=${rowsY(list, s)} · 알림=${s.spot.host.currentSnackbarData?.visuals?.message} · " +
                "뒤 면 픽셀=${s.softIn(target - 20, target + 20)}"
            assertEquals(listOf("archive:${swipeable.id}"), repo.calls, seen)
            assertEquals(y, rowsY(list, s), "실패하면 줄이 모두 제자리 — $seen")
            assertEquals("보관하지 못했어요", s.spot.host.currentSnackbarData?.visuals?.message, seen)
            assertEquals(0, s.softIn(target - 20, target + 20), "민 줄도 제자리(뒤 면이 안 보인다) — $seen")
        }
    }

    @Test
    fun sameDataReloadMovesNothing() {
        // 답을 만드는 중 표시(초록 점)는 늘 깜빡이니 뺀다
        val repo = Repo(rows.filter { it.state != "running" }, repo1)
        val st = state(repo)
        val list = LazyListState()
        phone(st, list).use { s ->
            s.frames(20)
            val before = s.pixels()
            runBlocking { st.load() } // 같은 데이터를 다시 받는다(웹소켓 알림 뒤와 같다)
            repeat(10) { s.frames(1); assertTrue(s.pixels().contentEquals(before), "다시 받아도 깜빡이거나 움직이지 않는다") }
        }
    }

    @Test
    fun desktopRightClickMenuArchivesAndSwipeWorksInLeftPane() {
        val repo = Repo(rows, repo1)
        val st = state(repo)
        val list = LazyListState()
        Scene(DESK_W, DESK_H, 1) {
            PaneStrip(listOf("list", "right")) { item, _ ->
                if (item == "list") ChatListScreen(st, emptyFlow(), list, title = null, onBack = {}, onOpen = { _, _ -> }, onFold = {}, live = false)
            }
        }.use { s ->
            s.frames(40)
            s.save("desk-0-two-pane")
            val y = rowsY(list, s)
            val target = "s:${swipeable.id}"
            s.rightClick(150f, y.getValue(target))
            s.save("desk-1-right-click-menu")
            // 메뉴 [보관]은 그 줄 바로 아래 왼쪽에 뜬다(SDUI 목록과 같은 자리). 메뉴 밖을 누르면 닫히니 한 번만 누른다
            s.tap(50f, y.getValue(target) + 68f)
            assertEquals(listOf("archive:${swipeable.id}"), repo.calls, "우클릭 메뉴 [보관] = 밀어서 보관과 같은 동작")
            s.frames(40)
            s.save("desk-2-archived-toast")
            assertFalse(target in rowsY(list, s))
            assertNotNull(s.spot.host.currentSnackbarData)
            // 왼쪽 칸에서도 끌어 밀 수 있다(트랙패드·터치 화면)
            val next = rowsY(list, s).getValue("s:21")
            s.drag(next, LEFT - 20f, LEFT / 2f, release = false)
            s.save("desk-3-half")
            assertTrue(s.softIn(next - 20, next + 20, LEFT) > 1_000)
            s.drag(next, LEFT / 2f, 4f, press = false)
            s.frames(40)
            assertEquals("archive:21", repo.calls.last())
        }
    }

    private companion object {
        const val PHONE_W = 360
        const val PHONE_H = 640
        const val DESK_W = 1100
        const val DESK_H = 700
        const val LEFT = 360
    }
}
