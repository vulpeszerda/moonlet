package com.stellaforge.moonlet.ui.chat

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.VerticalDivider
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.text.TextRange
import androidx.compose.ui.text.input.TextFieldValue
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.core.chat.ChatItem
import com.stellaforge.moonlet.core.chat.ChatList
import com.stellaforge.moonlet.core.chat.ChatNew
import com.stellaforge.moonlet.core.chat.ChatPage
import com.stellaforge.moonlet.core.chat.ChatRepository
import com.stellaforge.moonlet.core.chat.ChatView
import com.stellaforge.moonlet.core.chat.DocBlock
import com.stellaforge.moonlet.core.chat.LiveStatus
import com.stellaforge.moonlet.core.chat.LiveTurn
import com.stellaforge.moonlet.core.chat.OpResult
import com.stellaforge.moonlet.core.chat.RepoGit
import com.stellaforge.moonlet.core.griffin.GriffinData
import com.stellaforge.moonlet.core.griffin.GriffinState
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.ui.common.FrameSnackbar
import com.stellaforge.moonlet.ui.common.LocalSnackbar
import com.stellaforge.moonlet.ui.common.LocalTopBar
import com.stellaforge.moonlet.ui.common.MoonletTopBar
import com.stellaforge.moonlet.ui.common.SnackbarSpot
import com.stellaforge.moonlet.ui.common.TopBarState
import com.stellaforge.moonlet.ui.griffin.RepoAddSheet
import com.stellaforge.moonlet.ui.griffin.RepoPickSheet
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import java.io.File
import kotlin.test.Test
import kotlin.test.assertTrue
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.awaitCancellation
import kotlinx.coroutines.flow.emptyFlow
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.builtins.ListSerializer
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.jetbrains.skia.Bitmap
import org.jetbrains.skia.EncodedImageFormat
import org.jetbrains.skia.Image

/**
 * 네이티브 그리핀 대화(LEADER-704) 그림. 서버 test_ui_snapshot.py가 그리핀 대화 장면마다 쓴 데이터(<dir>/griffin/<이름>.json)를
 * 같은 이름의 SDUI 그림(ScreenSnapshotTest의 <이름>.phone.png) 옆에 둘 그림으로 그린다. MOONLET_UI_SNAPSHOT_DIR이 없으면 아무것도 안 한다.
 *   <dir>/png/<이름>.native.phone.png · .native.dark.phone.png · .native.desktop.png(900dp 폭) · .native.dark.tall.png(긴 대화)
 * 목록·보관함(<dir>/griffin/list/<이름>.json, DV-804)·새 세션(<dir>/griffin/new/<이름>.json)은 .native.phone.png · .native.dark.phone.png.
 * 홈(admin-cc)은 더해 .repos.native(레포 탭) · .repo-add.native(레포 추가 시트) · .repo-add.ime.native(키보드 열림),
 * 레포 줄이 있는 새 세션은 .repo-sheet.native(레포 고르기 시트) — LEADER-791, DV-915.
 */
class ChatSnapshotTest {
    private val json = Json { ignoreUnknownKeys = true }

    @Test
    fun drawNativeScreens() {
        val dir = System.getenv("MOONLET_UI_SNAPSHOT_DIR")?.let(::File) ?: return
        val files = File(dir, "griffin").listFiles { f -> f.extension == "json" }.orEmpty().sortedBy { it.name }
        assertTrue(files.isNotEmpty(), "그리핀 데이터가 없어요: $dir/griffin")
        val out = File(dir, "png").apply { mkdirs() }
        for (file in files) {
            val view = json.decodeFromString(ChatView.serializer(), file.readText())
            val name = file.nameWithoutExtension
            val session = { ChatSession(FixedRepo(view), view.id, CoroutineScope(Dispatchers.Unconfined)).also { runBlocking { it.load() } } }
            val screen: @Composable () -> Unit = { Phone { SessionScreen(remember { session() }) } }
            File(out, "$name.native.phone.png").writeBytes(png(draw(screen, WIDTH, PHONE_HEIGHT)))
            File(out, "$name.native.dark.phone.png").writeBytes(png(draw(screen, WIDTH, PHONE_HEIGHT, ThemeMode.DARK)))
            File(out, "$name.native.desktop.png").writeBytes(png(draw(screen, DESKTOP_WIDTH, DESKTOP_HEIGHT)))
            File(out, "$name.native.dark.tall.png").writeBytes(png(draw(screen, WIDTH, TALL_HEIGHT, ThemeMode.DARK)))
            // 띄운 면(LEADER-802): 왼쪽 위 tf 진행 버튼을 눌러 연 드롭다운 · 대화 위에 뜬 스낵바(다크·라이트)
            if (name == "admin-cc-tf-band") {
                val toast: @Composable () -> Unit = { Phone(snackbar = TOAST) { SessionScreen(remember { session() }) } }
                for ((suffix, mode) in listOf("dark." to ThemeMode.DARK, "" to ThemeMode.LIGHT)) {
                    File(out, "$name.menu.native.${suffix}phone.png").writeBytes(png(draw(screen, WIDTH, PHONE_HEIGHT, mode, tap = TF_BAND)))
                    File(out, "$name.snackbar.native.${suffix}phone.png").writeBytes(png(draw(toast, WIDTH, PHONE_HEIGHT, mode)))
                }
            }
            if (name == "roleplay-chat") {
                drawRoleplayComposer(name, session, out)
                drawRoleplayEdit(name, session, out)
            }
        }
        // 목록·보관함(griffin/list/<이름>.json — 서버 GET /api/cc/list, DV-804): SDUI 그림 <이름>.phone.png 옆에
        for (file in File(dir, "griffin/list").listFiles { f -> f.extension == "json" }.orEmpty().sortedBy { it.name }) {
            val list = json.decodeFromString(ChatList.serializer(), file.readText())
            val name = file.nameWithoutExtension
            // 레포 목록(admin-cc)만 params 없음 — 세션 목록·보관함은 앱처럼 params가 있어야 거르기 버튼이 나온다
            val params = if (name == "admin-cc") emptyMap() else mapOf("r" to name)
            // 홈·세션 목록은 새 앱 길로(DV-928): 같은 순간의 저장소 데이터(griffin/store/)로 앱이 줄 글을 만든다 — 그림이 서버 목록 데이터로 그린 것과 같아야 한다
            val stored = File(dir, "griffin/store/$name.json").takeIf { it.exists() }?.let { json.parseToJsonElement(it.readText()).jsonObject }
            val state = {
                if (stored == null) ChatListState(FixedRepo(list = list), params, CoroutineScope(Dispatchers.Unconfined)).also { runBlocking { it.load() } }
                else {
                    val st = json.decodeFromJsonElement(GriffinState.serializer(), stored["state"]!!)
                    val repo = FixedRepo(list = list, state = st)
                    val at = stored["now"]!!.jsonPrimitive.content.toDouble()
                    val where = stored["params"]!!.jsonObject.mapValues { it.value.jsonPrimitive.content }
                    ChatListState(repo, where, CoroutineScope(Dispatchers.Unconfined), store = GriffinData(repo), now = { at }).also { runBlocking { it.load() } }
                }
            }
            val screen: @Composable () -> Unit = {
                Phone { ChatListScreen(remember { state() }, emptyFlow(), remember { LazyListState() }, title = null, onBack = {}, onOpen = { _, _ -> }, live = false) }
            }
            File(out, "$name.native.phone.png").writeBytes(png(draw(screen, WIDTH, PHONE_HEIGHT)))
            File(out, "$name.native.dark.phone.png").writeBytes(png(draw(screen, WIDTH, PHONE_HEIGHT, ThemeMode.DARK)))
            if (name != "admin-cc") continue
            // 홈 레포 탭(줄마다 [⋮])과 그 위 레포 추가 시트 — 키보드 열림은 키보드 위에 보이는 높이(LEADER-791, DV-915)
            val repos = { state().also { it.tab = HOME_REPOS } }
            val reposTab: @Composable () -> Unit = {
                Phone { ChatListScreen(remember { repos() }, emptyFlow(), remember { LazyListState() }, title = null, onBack = {}, onOpen = { _, _ -> }, live = false) }
            }
            val adding: @Composable () -> Unit = { reposTab(); RepoAddSheet({ _, _ -> null to "" }, onClose = {}) { _, _ -> } }
            File(out, "$name.repos.native.phone.png").writeBytes(png(draw(reposTab, WIDTH, PHONE_HEIGHT)))
            File(out, "$name.repos.native.dark.phone.png").writeBytes(png(draw(reposTab, WIDTH, PHONE_HEIGHT, ThemeMode.DARK)))
            File(out, "$name.repo-add.native.phone.png").writeBytes(png(draw(adding, WIDTH, PHONE_HEIGHT)))
            File(out, "$name.repo-add.ime.native.phone.png").writeBytes(png(draw(adding, WIDTH, IME_HEIGHT)))
        }
        drawAppScenes(dir, out)
        drawChatUiScene(out)
        // 새 세션(griffin/new/<이름>.json — 서버 GET /api/cc/new, DV-804): SDUI 그림 <이름>.phone.png 옆에
        for (file in File(dir, "griffin/new").listFiles { f -> f.extension == "json" }.orEmpty().sortedBy { it.name }) {
            val data = json.decodeFromString(ChatNew.serializer(), file.readText())
            val name = file.nameWithoutExtension
            val state = {
                ChatNewState(FixedRepo(new = data), emptyMap(), CoroutineScope(Dispatchers.Unconfined), { _, _, _ -> emptyList() }, {})
                    .also { runBlocking { it.load() } }
            }
            val screen: @Composable () -> Unit = {
                Phone { ChatNewScreen(remember { state() }, emptyFlow(), remember { LazyListState() }, onBack = {}, onOpenLink = {}, live = false) }
            }
            File(out, "$name.native.phone.png").writeBytes(png(draw(screen, WIDTH, PHONE_HEIGHT)))
            File(out, "$name.native.dark.phone.png").writeBytes(png(draw(screen, WIDTH, PHONE_HEIGHT, ThemeMode.DARK)))
            // 레포 줄을 누르면 뜨는 레포 고르기 시트(LEADER-791, DV-915)
            data.repoLine?.let { line ->
                File(out, "$name.repo-sheet.native.phone.png").writeBytes(png(draw({ screen(); RepoPickSheet(line, onClose = {}) {} }, WIDTH, PHONE_HEIGHT)))
            }
            // 첫 메시지를 보낸 뒤(LEADER-741): 보내기 직후(말풍선이 입력창 위) → 다 올라간 뒤 → 세션이 열린 대화의 첫 프레임(서버 데이터 전).
            // 뒤 둘이 같은 자리·같은 모양이어야 전환 없이 이어진다. 넓은 창은 두 칸(왼쪽 세션 목록)으로.
            val sending = {
                ChatNewState(FixedRepo(new = data), emptyMap(), CoroutineScope(Dispatchers.Unconfined), { _, _, _ -> awaitCancellation() }, {})
                    .also { s -> runBlocking { s.load() }; s.text = TextFieldValue(SENT_TEXT); s.focused = true; s.send() }
            }
            val opened = { ChatSession(FixedRepo(), 5, CoroutineScope(Dispatchers.Unconfined)).apply { seed(sending().handoff()!!) } }
            val sent: @Composable () -> Unit = {
                Phone { ChatNewScreen(remember { sending() }, emptyFlow(), remember { LazyListState() }, onBack = {}, onOpenLink = {}, live = false) }
            }
            val handoff: @Composable () -> Unit = { Phone { SessionScreen(remember { opened() }) } }
            File(out, "$name.sending.native.phone.png").writeBytes(png(draw(sent, WIDTH, PHONE_HEIGHT, frames = 1)))
            File(out, "$name.sent.native.phone.png").writeBytes(png(draw(sent, WIDTH, PHONE_HEIGHT)))
            File(out, "$name.opened.native.phone.png").writeBytes(png(draw(handoff, WIDTH, PHONE_HEIGHT)))
            // 견줄 것: 넘겨받지 않은 대화의 첫 프레임(바꾸기 전 — 뼈대)
            val bare: @Composable () -> Unit = { Phone { SessionScreen(remember { ChatSession(FixedRepo(), 5, CoroutineScope(Dispatchers.Unconfined)) }) } }
            File(out, "$name.unseeded.native.phone.png").writeBytes(png(draw(bare, WIDTH, PHONE_HEIGHT)))
            val list = File(dir, "griffin/list").listFiles { f -> f.extension == "json" && f.nameWithoutExtension != "admin-cc" }.orEmpty().minByOrNull { it.name }
                ?.let { json.decodeFromString(ChatList.serializer(), it.readText()) }
            if (list != null) {
                val left: @Composable () -> Unit = {
                    ChatListScreen(remember { ChatListState(FixedRepo(list = list), mapOf("r" to "1"), CoroutineScope(Dispatchers.Unconfined)).also { runBlocking { it.load() } } },
                        emptyFlow(), remember { LazyListState() }, title = null, onBack = null, onOpen = { _, _ -> }, live = false)
                }
                File(out, "$name.sent.native.wide.png").writeBytes(png(draw({ Wide(left, sent) }, WIDE_WIDTH, DESKTOP_HEIGHT)))
                File(out, "$name.opened.native.wide.png").writeBytes(png(draw({ Wide(left, handoff) }, WIDE_WIDTH, DESKTOP_HEIGHT)))
            }
        }
        // 작은 화면(griffin/page/<이름>.json — 서버 GET /api/cc/page + 그 route, DV-804): SDUI 그림 <이름>.phone.png 옆에
        for (file in File(dir, "griffin/page").listFiles { f -> f.extension == "json" }.orEmpty().sortedBy { it.name }) {
            val text = file.readText()
            val data = json.decodeFromString(ChatPage.serializer(), text)
            val route = json.parseToJsonElement(text).jsonObject["route"]!!.jsonPrimitive.content
            val name = file.nameWithoutExtension
            val state = {
                ChatPageState(FixedRepo(page = data), route, emptyMap(), CoroutineScope(Dispatchers.Unconfined), { _, _, _ -> emptyList() }, {})
                    .also { runBlocking { it.load() } }
            }
            val screen: @Composable () -> Unit = {
                Phone { ChatPageScreen(remember { state() }, emptyFlow(), remember { LazyListState() }, onBack = {}, live = false) }
            }
            File(out, "$name.native.phone.png").writeBytes(png(draw(screen, WIDTH, PHONE_HEIGHT)))
            File(out, "$name.native.dark.phone.png").writeBytes(png(draw(screen, WIDTH, PHONE_HEIGHT, ThemeMode.DARK)))
        }
    }

    /** [tap]이 있으면 그린 뒤 그 자리(dp)를 눌렀다 떼고 30프레임 더 그린다(메뉴가 다 열린 뒤). */
    private fun draw(content: @Composable () -> Unit, widthDp: Int, heightDp: Int, mode: ThemeMode = ThemeMode.LIGHT, frames: Int = 60, tap: Offset? = null): Image {
        val scene = ImageComposeScene(widthDp * DENSITY, heightDp * DENSITY, Density(DENSITY.toFloat())) {
            MoonletTheme(mode) { content() }
        }
        try {
            for (frame in 0 until frames) scene.render(frame * FRAME_NANOS)
            if (tap != null) {
                scene.sendPointerEvent(PointerEventType.Press, tap * DENSITY.toFloat())
                scene.sendPointerEvent(PointerEventType.Release, tap * DENSITY.toFloat())
                for (frame in frames until frames + 30) scene.render(frame * FRAME_NANOS)
                return scene.render((frames + 30) * FRAME_NANOS)
            }
            return scene.render(frames * FRAME_NANOS)
        } finally {
            scene.close()
        }
    }

    /**
     * 롤플레이 입력창 펼침(PR #975 OOC 칩·지시 칸, UX-373 → LEADER-1227): 대사와 지시 글을 채운 대화에서
     *   <이름>.ooc-on.native.{phone,dark.phone}.png — 지시 칸을 눌러 커서가 지시 칸(OOC 칩 켜짐)
     *   <이름>.ooc-off.native.{phone,dark.phone}.png — 대사 칸을 눌러 커서가 대사 칸(칩 꺼짐, 지시 글이 남아 칸이 보임)
     * 누를 자리는 그린 그림에서 찾는다: 맨 아래 `track` 면(지시 칸)의 가운데, 그 아래 대사 칸.
     */
    private fun drawRoleplayComposer(name: String, session: () -> ChatSession, out: File) {
        val filled = {
            session().also {
                it.text = TextFieldValue(RP_LINE, TextRange(RP_LINE.length))
                it.ooc = TextFieldValue(RP_OOC, TextRange(RP_OOC.length))
                it.oocOpen = true
            }
        }
        for ((suffix, mode) in listOf("" to ThemeMode.LIGHT, "dark." to ThemeMode.DARK)) {
            for ((scene, onOoc) in listOf("ooc-on" to true, "ooc-off" to false)) {
                var track = 0
                val image = drawTapped(mode, {
                    track = MoonletTheme.colors.track.toArgb()
                    Phone { SessionScreen(remember { filled() }) }
                }) { bmp ->
                    val box = checkNotNull(oocBox(bmp, track)) { "지시 칸이 그려져야 해요($name $scene $mode)" }
                    Offset(bmp.width / 2f, if (onOoc) (box.first + box.last) / 2f else box.last + RP_BELOW_OOC * DENSITY.toFloat())
                }
                val after = Bitmap.makeFromImage(image)
                assertTrue(oocBox(after, track) != null, "누른 뒤에도 지시 칸이 보여야 해요($name $scene $mode)")
                File(out, "$name.$scene.native.${suffix}phone.png").writeBytes(png(image))
            }
        }
    }

    /**
     * 내 말 [✎ 수정](LEADER-1228·UX-374 안 C) — 답이 달린 둘째 내 말(대사 + OOC 지시)을 고른다:
     *   <이름>.edit-pick.native.{phone,dark.phone}.png — 말풍선을 눌러 아래 [✎ 수정]이 뜬 모습
     *   <이름>.edit-on.native.{phone,dark.phone}.png — [✎ 수정]을 누른 뒤: 입력창에 원문(대사·지시 칸), 위 띠, 고치는 말 테두리, 아래 대화 흐림
     */
    private fun drawRoleplayEdit(name: String, session: () -> ChatSession, out: File) {
        fun target(s: ChatSession) = s.view!!.items.filter { it.type == "user" }.let { it.getOrNull(1) ?: it.last() }
        val picked = { session().also { s -> s.pick(target(s).key) } }
        val editing = { session().also { s -> s.startEdit(target(s)) } }
        for ((suffix, mode) in listOf("" to ThemeMode.LIGHT, "dark." to ThemeMode.DARK)) {
            File(out, "$name.edit-pick.native.${suffix}phone.png")
                .writeBytes(png(draw({ Phone { SessionScreen(remember { picked() }) } }, WIDTH, PHONE_HEIGHT, mode)))
            File(out, "$name.edit-on.native.${suffix}phone.png")
                .writeBytes(png(draw({ Phone { SessionScreen(remember { editing() }) } }, WIDTH, PHONE_HEIGHT, mode)))
        }
    }

    /** 그림 아래쪽 절반에서 [track] 색 화소가 이어진 맨 아래 덩어리의 세로 범위(px) — 지시 칸. 글자가 끊는 틈(줄 사이)은 잇는다. */
    private fun oocBox(bmp: Bitmap, track: Int): IntRange? {
        val x = bmp.width / 2
        val ys = (bmp.height / 2 until bmp.height).filter { y -> (0 until bmp.width / 4).any { bmp.getColor(x - bmp.width / 8 + it, y) == track } }
        if (ys.isEmpty()) return null
        var top = ys.last()
        for (y in ys.reversed()) if (top - y <= 12 * DENSITY) top = y else break
        return top..ys.last()
    }

    /** 폰 화면을 그리고, [where]가 그 그림에서 고른 자리(px)를 눌렀다 떼고 30프레임 더 그린다. */
    private fun drawTapped(mode: ThemeMode, content: @Composable () -> Unit, where: (Bitmap) -> Offset): Image {
        val scene = ImageComposeScene(WIDTH * DENSITY, PHONE_HEIGHT * DENSITY, Density(DENSITY.toFloat())) {
            MoonletTheme(mode) { content() }
        }
        try {
            for (frame in 0 until 60) scene.render(frame * FRAME_NANOS)
            val at = where(Bitmap.makeFromImage(scene.render(60 * FRAME_NANOS)))
            scene.sendPointerEvent(PointerEventType.Move, at)
            scene.sendPointerEvent(PointerEventType.Press, at)
            scene.sendPointerEvent(PointerEventType.Release, at)
            for (frame in 61 until 91) scene.render(frame * FRAME_NANOS)
            return scene.render(91 * FRAME_NANOS)
        } finally {
            scene.close()
        }
    }

    /** 넓은 창 두 칸: 왼쪽 목록(360dp) | 오른쪽 화면 — 각 칸이 제 상단 바를 그린다. */
    @Composable
    private fun Wide(left: @Composable () -> Unit, right: @Composable () -> Unit) {
        Row(Modifier.fillMaxSize()) {
            Box(Modifier.width(360.dp).fillMaxHeight()) { Phone(content = left) }
            VerticalDivider()
            Box(Modifier.weight(1f).fillMaxHeight()) { right() }
        }
    }

    /**
     * 앱 Shell의 폰 배치: 상단 바(뒤로 가기·제목) 아래에 실제 화면과 같은 네이티브 화면.
     * [snackbar]가 있으면 Shell처럼 화면 틀의 스낵바([FrameSnackbar])를 입력창 위에 두고 그 글을 띄운다.
     */
    @Composable
    private fun Phone(snackbar: String? = null, content: @Composable () -> Unit) {
        val topBar = remember { TopBarState() }
        val spot = remember { SnackbarSpot() }
        Surface(Modifier.fillMaxSize(), color = MaterialTheme.colorScheme.background) {
            Box {
                Column {
                    MoonletTopBar(topBar)
                    CompositionLocalProvider(LocalTopBar provides topBar, LocalSnackbar provides spot.takeIf { snackbar != null }) { content() }
                }
                if (snackbar != null) {
                    FrameSnackbar(spot, spot.composerHeight, Modifier.align(Alignment.BottomCenter))
                    LaunchedEffect(Unit) { spot.host.showSnackbar(snackbar, withDismissAction = true) }
                }
            }
        }
    }

    @Composable
    private fun SessionScreen(session: ChatSession) =
        ChatSessionScreen(session, emptyFlow(), remember { LazyListState() }, "", onBack = {}, onOpen = { _, _ -> }, onOpenUrl = {}, onLeave = {}, live = false)

    private fun png(image: Image): ByteArray = image.encodeToData(EncodedImageFormat.PNG)!!.bytes

    private class FixedRepo(
        private val view: ChatView? = null,
        private val list: ChatList? = null,
        private val new: ChatNew? = null,
        private val page: ChatPage? = null,
        private val state: GriffinState? = null,
    ) : ChatRepository {
        override suspend fun state() = state
        override suspend fun page(route: String, params: Map<String, String>) = page!!
        override suspend fun view(sid: Int, pages: Int, since: Int?) = view!!
        override suspend fun op(sid: Int, name: String, args: JsonObject) = OpResult()
        override suspend fun list(params: Map<String, String>, q: String) = list!!
        override suspend fun newSession(params: Map<String, String>) = new!!
    }

    /** 새 앱 길(DV-924)의 서버 데이터 한 장면: 저장소(`/api/cc/state`) · 고른 레포 브랜치 칩(`/repos/{id}/git`). [held]면 git 응답을 붙잡는다. */
    private class AppScene(val params: Map<String, String>, val state: GriffinState, val git: RepoGit?)

    private fun appScene(text: String): AppScene {
        val o = json.parseToJsonElement(text).jsonObject
        return AppScene(o.getValue("params").jsonObject.mapValues { it.value.jsonPrimitive.content },
            json.decodeFromJsonElement(GriffinState.serializer(), o.getValue("state")),
            (o["git"] as? JsonObject)?.let { json.decodeFromJsonElement(RepoGit.serializer(), it) })
    }

    private class AppRepo(private val scene: AppScene, private val held: Boolean) : ChatRepository {
        override suspend fun view(sid: Int, pages: Int, since: Int?): ChatView = error("안 부름")
        override suspend fun op(sid: Int, name: String, args: JsonObject) = OpResult()
        override suspend fun state() = scene.state
        override suspend fun repoGit(rid: String): RepoGit = if (held) awaitCancellation() else scene.git ?: RepoGit()
    }

    /** 새 앱 길 새 세션: 저장소가 찬 채로 열어 첫 프레임부터(UX-173). .app = git 응답 뒤, .app-branch-wait = git 응답 전(브랜치 칩만 흐림). */
    private fun drawAppScenes(dir: File, out: File) {
        for (file in File(dir, "griffin/app").listFiles { f -> f.extension == "json" }.orEmpty().sortedBy { it.name }) {
            val scene = appScene(file.readText())
            val name = file.nameWithoutExtension
            for ((suffix, held) in listOf("app" to false, "app-branch-wait" to true)) {
                val state = {
                    val repo = AppRepo(scene, held)
                    val store = GriffinData(repo).also { runBlocking { it.refresh() } }
                    ChatNewState(repo, scene.params, CoroutineScope(Dispatchers.Unconfined), { _, _, _ -> emptyList() }, {}, store = store)
                }
                val screen: @Composable () -> Unit = {
                    Phone { ChatNewScreen(remember { state() }, emptyFlow(), remember { LazyListState() }, onBack = {}, onOpenLink = {}, live = false) }
                }
                File(out, "$name.$suffix.native.phone.png").writeBytes(png(draw(screen, WIDTH, PHONE_HEIGHT)))
                File(out, "$name.$suffix.native.dark.phone.png").writeBytes(png(draw(screen, WIDTH, PHONE_HEIGHT, ThemeMode.DARK)))
            }
        }
    }

    /**
     * 그리핀 대화 답 안 UI 블록(PR #792, 렌더러 35 — DV-1654·UX-294): 서버 markdown.doc()가 낸 고정본(resources/griffin/chat-ui-doc.json,
     * 템플릿 stats·steps·card·actions·gallery)을 실제 대화 화면의 답으로 그린다.
     *   griffin-chat-ui.native.phone.png · .native.dark.phone.png(폰 한 화면) · .native.tall.png · .native.dark.tall.png(답 전체)
     *   griffin-chat-ui-live.native.phone.png(답이 흘러오는 중 — 끝에 아직 안 닫힌 블록 ui_wait 자리)
     *   griffin-chat-ui-more.native.{phone,dark.phone,tall,dark.tall}.png(고정본 "more" — 카드 둘 줄·진행 막대 카드·넘친 블록 안내, DV-1662)
     */
    private fun drawChatUiScene(out: File) {
        val fixture = json.parseToJsonElement(javaClass.getResource("/griffin/chat-ui-doc.json")!!.readText()).jsonObject
        fun doc(key: String) = json.decodeFromJsonElement(ListSerializer(DocBlock.serializer()), fixture.getValue(key))
        val user = ChatItem("ev:1", "user", text = CHAT_UI_ASK)
        val done = ChatView(id = 1, title = "그리핀", items = listOf(user, ChatItem("ev:2", "answer", doc = doc("done"))))
        val live = ChatView(id = 1, title = "그리핀", items = listOf(user), live = LiveTurn(doc = doc("live"), status = LiveStatus("답을 쓰는 중", working = true)))
        fun screen(view: ChatView): @Composable () -> Unit = {
            Phone { SessionScreen(remember { ChatSession(FixedRepo(view), view.id, CoroutineScope(Dispatchers.Unconfined)).also { runBlocking { it.load() } } }) }
        }
        val name = "griffin-chat-ui"
        File(out, "$name.native.phone.png").writeBytes(png(draw(screen(done), WIDTH, PHONE_HEIGHT)))
        File(out, "$name.native.dark.phone.png").writeBytes(png(draw(screen(done), WIDTH, PHONE_HEIGHT, ThemeMode.DARK)))
        File(out, "$name.native.tall.png").writeBytes(png(draw(screen(done), WIDTH, CHAT_UI_TALL)))
        File(out, "$name.native.dark.tall.png").writeBytes(png(draw(screen(done), WIDTH, CHAT_UI_TALL, ThemeMode.DARK)))
        File(out, "$name-live.native.phone.png").writeBytes(png(draw(screen(live), WIDTH, PHONE_HEIGHT)))
        // DV-1662: 가로 줄 안 카드 둘(높이 맞춤) · 진행 막대 + "80%" 카드 · 블록 6개(넘친 6번째 위 안내 한 줄)
        val more = ChatView(id = 1, title = "그리핀", items = listOf(user, ChatItem("ev:2", "answer", doc = doc("more"))))
        File(out, "$name-more.native.phone.png").writeBytes(png(draw(screen(more), WIDTH, PHONE_HEIGHT)))
        File(out, "$name-more.native.dark.phone.png").writeBytes(png(draw(screen(more), WIDTH, PHONE_HEIGHT, ThemeMode.DARK)))
        File(out, "$name-more.native.tall.png").writeBytes(png(draw(screen(more), WIDTH, CHAT_UI_TALL)))
        File(out, "$name-more.native.dark.tall.png").writeBytes(png(draw(screen(more), WIDTH, CHAT_UI_TALL, ThemeMode.DARK)))
    }

    private companion object {
        const val CHAT_UI_ASK = "이번 주 이사 준비 정리해 줘"
        /** 롤플레이 입력창 펼침 장면의 대사·지시 글(ComposerOocTest와 같은 글). */
        const val RP_LINE = "\"여기… 자리 있어요?\""
        const val RP_OOC = "다음 장면은 비가 그친 새벽으로"
        /** 지시 칸 아래 끝에서 대사 칸까지(dp) — 대사 칸 첫 줄 안. */
        const val RP_BELOW_OOC = 20
        /** 답 전체(템플릿 다섯 개)가 한 장에 들어가는 높이 — ChatUiTest.drawAt360(1500dp)에 상단 바·내 말·입력창을 더한 만큼. */
        const val CHAT_UI_TALL = 1900
        const val WIDTH = 360
        const val PHONE_HEIGHT = 780
        const val TALL_HEIGHT = 1300
        const val IME_HEIGHT = PHONE_HEIGHT - 300 // ScreenSnapshotTest와 같다: 키보드가 열렸을 때 보이는 위쪽
        const val DESKTOP_WIDTH = 900
        const val WIDE_WIDTH = 1100
        /** 진행 띠 버튼 가운데(dp): 상단 바 64 + 위 여백 8 + 버튼 반 20, 왼쪽 여백 16 + 버튼 반 20. */
        val TF_BAND = Offset(36f, 92f)
        const val TOAST = "LEADER-802를 tf에 보냈어요"
        const val SENT_TEXT = "로그인 화면에서 비밀번호를 틀리면 오류 문구가 안 보여요. 원인을 찾아서 고쳐 줘"
        const val DESKTOP_HEIGHT = 640
        const val DENSITY = 2
        const val FRAME_NANOS = 16_000_000L
    }
}
