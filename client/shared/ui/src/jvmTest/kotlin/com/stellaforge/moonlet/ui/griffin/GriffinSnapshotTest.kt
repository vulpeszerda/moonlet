package com.stellaforge.moonlet.ui.griffin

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
import androidx.compose.ui.text.input.TextFieldValue
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.awaitCancellation
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.Density
import com.stellaforge.moonlet.core.griffin.GriffinData
import com.stellaforge.moonlet.core.griffin.GriffinList
import com.stellaforge.moonlet.core.griffin.GriffinNew
import com.stellaforge.moonlet.core.griffin.GriffinPage
import com.stellaforge.moonlet.core.griffin.GriffinRepository
import com.stellaforge.moonlet.core.griffin.GriffinState
import com.stellaforge.moonlet.core.griffin.GriffinView
import com.stellaforge.moonlet.core.griffin.OpResult
import com.stellaforge.moonlet.core.griffin.RepoGit
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.ui.common.FrameSnackbar
import com.stellaforge.moonlet.ui.common.LocalSnackbar
import com.stellaforge.moonlet.ui.common.LocalTopBar
import com.stellaforge.moonlet.ui.common.SnackbarSpot
import com.stellaforge.moonlet.ui.common.MoonletTopBar
import com.stellaforge.moonlet.ui.common.TopBarState
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import java.io.File
import kotlin.test.Test
import kotlin.test.assertTrue
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.emptyFlow
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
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
class GriffinSnapshotTest {
    private val json = Json { ignoreUnknownKeys = true }

    @Test
    fun drawNativeScreens() {
        val dir = System.getenv("MOONLET_UI_SNAPSHOT_DIR")?.let(::File) ?: return
        val files = File(dir, "griffin").listFiles { f -> f.extension == "json" }.orEmpty().sortedBy { it.name }
        assertTrue(files.isNotEmpty(), "그리핀 데이터가 없어요: $dir/griffin")
        val out = File(dir, "png").apply { mkdirs() }
        for (file in files) {
            val view = json.decodeFromString(GriffinView.serializer(), file.readText())
            val name = file.nameWithoutExtension
            val session = { GriffinSession(FixedRepo(view), view.id, CoroutineScope(Dispatchers.Unconfined)).also { runBlocking { it.load() } } }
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
        }
        // 목록·보관함(griffin/list/<이름>.json — 서버 GET /api/cc/list, DV-804): SDUI 그림 <이름>.phone.png 옆에
        for (file in File(dir, "griffin/list").listFiles { f -> f.extension == "json" }.orEmpty().sortedBy { it.name }) {
            val list = json.decodeFromString(GriffinList.serializer(), file.readText())
            val name = file.nameWithoutExtension
            // 레포 목록(admin-cc)만 params 없음 — 세션 목록·보관함은 앱처럼 params가 있어야 거르기 버튼이 나온다
            val params = if (name == "admin-cc") emptyMap() else mapOf("r" to name)
            // 홈·세션 목록은 새 앱 길로(DV-928): 같은 순간의 저장소 데이터(griffin/store/)로 앱이 줄 글을 만든다 — 그림이 서버 목록 데이터로 그린 것과 같아야 한다
            val stored = File(dir, "griffin/store/$name.json").takeIf { it.exists() }?.let { json.parseToJsonElement(it.readText()).jsonObject }
            val state = {
                if (stored == null) GriffinListState(FixedRepo(list = list), params, CoroutineScope(Dispatchers.Unconfined)).also { runBlocking { it.load() } }
                else {
                    val st = json.decodeFromJsonElement(GriffinState.serializer(), stored["state"]!!)
                    val repo = FixedRepo(list = list, state = st)
                    val at = stored["now"]!!.jsonPrimitive.content.toDouble()
                    val where = stored["params"]!!.jsonObject.mapValues { it.value.jsonPrimitive.content }
                    GriffinListState(repo, where, CoroutineScope(Dispatchers.Unconfined), store = GriffinData(repo), now = { at }).also { runBlocking { it.load() } }
                }
            }
            val screen: @Composable () -> Unit = {
                Phone { GriffinListScreen(remember { state() }, emptyFlow(), remember { LazyListState() }, title = null, onBack = {}, onOpen = { _, _ -> }, live = false) }
            }
            File(out, "$name.native.phone.png").writeBytes(png(draw(screen, WIDTH, PHONE_HEIGHT)))
            File(out, "$name.native.dark.phone.png").writeBytes(png(draw(screen, WIDTH, PHONE_HEIGHT, ThemeMode.DARK)))
            if (name != "admin-cc") continue
            // 홈 레포 탭(줄마다 [⋮])과 그 위 레포 추가 시트 — 키보드 열림은 키보드 위에 보이는 높이(LEADER-791, DV-915)
            val repos = { state().also { it.tab = HOME_REPOS } }
            val reposTab: @Composable () -> Unit = {
                Phone { GriffinListScreen(remember { repos() }, emptyFlow(), remember { LazyListState() }, title = null, onBack = {}, onOpen = { _, _ -> }, live = false) }
            }
            val adding: @Composable () -> Unit = { reposTab(); RepoAddSheet({ _, _ -> null to "" }, onClose = {}) { _, _ -> } }
            File(out, "$name.repos.native.phone.png").writeBytes(png(draw(reposTab, WIDTH, PHONE_HEIGHT)))
            File(out, "$name.repos.native.dark.phone.png").writeBytes(png(draw(reposTab, WIDTH, PHONE_HEIGHT, ThemeMode.DARK)))
            File(out, "$name.repo-add.native.phone.png").writeBytes(png(draw(adding, WIDTH, PHONE_HEIGHT)))
            File(out, "$name.repo-add.ime.native.phone.png").writeBytes(png(draw(adding, WIDTH, IME_HEIGHT)))
        }
        drawAppScenes(dir, out)
        // 새 세션(griffin/new/<이름>.json — 서버 GET /api/cc/new, DV-804): SDUI 그림 <이름>.phone.png 옆에
        for (file in File(dir, "griffin/new").listFiles { f -> f.extension == "json" }.orEmpty().sortedBy { it.name }) {
            val data = json.decodeFromString(GriffinNew.serializer(), file.readText())
            val name = file.nameWithoutExtension
            val state = {
                GriffinNewState(FixedRepo(new = data), emptyMap(), CoroutineScope(Dispatchers.Unconfined), { _, _, _ -> emptyList() }, {})
                    .also { runBlocking { it.load() } }
            }
            val screen: @Composable () -> Unit = {
                Phone { GriffinNewScreen(remember { state() }, emptyFlow(), remember { LazyListState() }, onBack = {}, onOpenLink = {}, live = false) }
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
                GriffinNewState(FixedRepo(new = data), emptyMap(), CoroutineScope(Dispatchers.Unconfined), { _, _, _ -> awaitCancellation() }, {})
                    .also { s -> runBlocking { s.load() }; s.text = TextFieldValue(SENT_TEXT); s.focused = true; s.send() }
            }
            val opened = { GriffinSession(FixedRepo(), 5, CoroutineScope(Dispatchers.Unconfined)).apply { seed(sending().handoff()!!) } }
            val sent: @Composable () -> Unit = {
                Phone { GriffinNewScreen(remember { sending() }, emptyFlow(), remember { LazyListState() }, onBack = {}, onOpenLink = {}, live = false) }
            }
            val handoff: @Composable () -> Unit = { Phone { SessionScreen(remember { opened() }) } }
            File(out, "$name.sending.native.phone.png").writeBytes(png(draw(sent, WIDTH, PHONE_HEIGHT, frames = 1)))
            File(out, "$name.sent.native.phone.png").writeBytes(png(draw(sent, WIDTH, PHONE_HEIGHT)))
            File(out, "$name.opened.native.phone.png").writeBytes(png(draw(handoff, WIDTH, PHONE_HEIGHT)))
            // 견줄 것: 넘겨받지 않은 대화의 첫 프레임(바꾸기 전 — 뼈대)
            val bare: @Composable () -> Unit = { Phone { SessionScreen(remember { GriffinSession(FixedRepo(), 5, CoroutineScope(Dispatchers.Unconfined)) }) } }
            File(out, "$name.unseeded.native.phone.png").writeBytes(png(draw(bare, WIDTH, PHONE_HEIGHT)))
            val list = File(dir, "griffin/list").listFiles { f -> f.extension == "json" && f.nameWithoutExtension != "admin-cc" }.orEmpty().minByOrNull { it.name }
                ?.let { json.decodeFromString(GriffinList.serializer(), it.readText()) }
            if (list != null) {
                val left: @Composable () -> Unit = {
                    GriffinListScreen(remember { GriffinListState(FixedRepo(list = list), mapOf("r" to "1"), CoroutineScope(Dispatchers.Unconfined)).also { runBlocking { it.load() } } },
                        emptyFlow(), remember { LazyListState() }, title = null, onBack = null, onOpen = { _, _ -> }, live = false)
                }
                File(out, "$name.sent.native.wide.png").writeBytes(png(draw({ Wide(left, sent) }, WIDE_WIDTH, DESKTOP_HEIGHT)))
                File(out, "$name.opened.native.wide.png").writeBytes(png(draw({ Wide(left, handoff) }, WIDE_WIDTH, DESKTOP_HEIGHT)))
            }
        }
        // 작은 화면(griffin/page/<이름>.json — 서버 GET /api/cc/page + 그 route, DV-804): SDUI 그림 <이름>.phone.png 옆에
        for (file in File(dir, "griffin/page").listFiles { f -> f.extension == "json" }.orEmpty().sortedBy { it.name }) {
            val text = file.readText()
            val data = json.decodeFromString(GriffinPage.serializer(), text)
            val route = json.parseToJsonElement(text).jsonObject["route"]!!.jsonPrimitive.content
            val name = file.nameWithoutExtension
            val state = {
                GriffinPageState(FixedRepo(page = data), route, emptyMap(), CoroutineScope(Dispatchers.Unconfined), { _, _, _ -> emptyList() }, {})
                    .also { runBlocking { it.load() } }
            }
            val screen: @Composable () -> Unit = {
                Phone { GriffinPageScreen(remember { state() }, emptyFlow(), remember { LazyListState() }, onBack = {}, live = false) }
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
    private fun SessionScreen(session: GriffinSession) =
        GriffinSessionScreen(session, emptyFlow(), remember { LazyListState() }, "", onBack = {}, onOpen = { _, _ -> }, onOpenUrl = {}, onLeave = {}, live = false)

    private fun png(image: Image): ByteArray = image.encodeToData(EncodedImageFormat.PNG)!!.bytes

    private class FixedRepo(
        private val view: GriffinView? = null,
        private val list: GriffinList? = null,
        private val new: GriffinNew? = null,
        private val page: GriffinPage? = null,
        private val state: GriffinState? = null,
    ) : GriffinRepository {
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

    private class AppRepo(private val scene: AppScene, private val held: Boolean) : GriffinRepository {
        override suspend fun view(sid: Int, pages: Int, since: Int?): GriffinView = error("안 부름")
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
                    GriffinNewState(repo, scene.params, CoroutineScope(Dispatchers.Unconfined), { _, _, _ -> emptyList() }, {}, store = store)
                }
                val screen: @Composable () -> Unit = {
                    Phone { GriffinNewScreen(remember { state() }, emptyFlow(), remember { LazyListState() }, onBack = {}, onOpenLink = {}, live = false) }
                }
                File(out, "$name.$suffix.native.phone.png").writeBytes(png(draw(screen, WIDTH, PHONE_HEIGHT)))
                File(out, "$name.$suffix.native.dark.phone.png").writeBytes(png(draw(screen, WIDTH, PHONE_HEIGHT, ThemeMode.DARK)))
            }
        }
    }

    private companion object {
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
