package com.stellaforge.moonlet.ui.shell

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.Surface
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.SnackbarDuration
import androidx.compose.material3.Text
import androidx.compose.runtime.LaunchedEffect
import com.stellaforge.moonlet.ui.common.SnackbarSpot
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.input.nestedscroll.NestedScrollSource
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.stellaforge.moonlet.core.messaging.InboxMessage
import com.stellaforge.moonlet.core.model.Me
import com.stellaforge.moonlet.core.model.Menu
import com.stellaforge.moonlet.core.model.MenuBadges
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.core.ui.UiScreen
import com.stellaforge.moonlet.ui.common.ChromeVisibility
import com.stellaforge.moonlet.ui.common.LocalChromeVisibility
import com.stellaforge.moonlet.ui.common.LocalExtraInsets
import com.stellaforge.moonlet.ui.common.LocalTopBar
import com.stellaforge.moonlet.ui.common.MoonletTopBar
import com.stellaforge.moonlet.ui.common.TopBarState
import com.stellaforge.moonlet.ui.messages.MessagesContent
import com.stellaforge.moonlet.ui.messages.noticeTarget
import androidx.compose.foundation.layout.BoxWithConstraints
import com.stellaforge.moonlet.ui.common.LocalFrameBackground
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import com.stellaforge.moonlet.ui.sdui.LIST_PANE
import com.stellaforge.moonlet.ui.sdui.LocalOpenedLink
import com.stellaforge.moonlet.ui.sdui.PaneHeader
import com.stellaforge.moonlet.ui.sdui.PaneRole
import com.stellaforge.moonlet.ui.sdui.PaneStrip
import com.stellaforge.moonlet.ui.sdui.paneHeader
import com.stellaforge.moonlet.ui.sdui.RenderScope
import com.stellaforge.moonlet.ui.sdui.ServerScreenContent
import com.stellaforge.moonlet.ui.sdui.TWO_PANE_MIN
import com.stellaforge.moonlet.ui.sdui.UiEntry
import com.stellaforge.moonlet.ui.sdui.linkTarget
import com.stellaforge.moonlet.ui.theme.MoonletIcons
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.theme.Space
import kotlinx.coroutines.CoroutineExceptionHandler
import kotlinx.coroutines.asCoroutineDispatcher
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.jetbrains.skia.EncodedImageFormat
import org.jetbrains.skia.Image
import org.jetbrains.skia.Rect
import org.jetbrains.skia.Surface as SkSurface
import java.io.File
import kotlin.test.Test

/**
 * 폰 하단 막대(메뉴 3안)를 실제 서버 응답으로 그린다: <dir>/me/<누구>.json(/api/me) + <dir>/json/<화면>.json(서버 화면).
 * scripts/ui-snapshot.sh가 부르고, MOONLET_UI_SNAPSHOT_DIR이 없으면 아무것도 하지 않는다.
 *   <dir>/png/shell-<장면>.phone.png · <dir>/png/shell-route.png(할 일 → 전체 → VPN을 나란히)
 */
class ShellSnapshotTest {
    private val json = Json { ignoreUnknownKeys = true }
    private val lists = mutableMapOf<String, LazyListState>()

    private class Shot(
        val name: String,
        val who: Who,
        val selected: String,
        val screen: UiScreen?,
        val title: String? = null,
        val scrollToEnd: Boolean = false,
        // 목록을 이만큼(px) 내린 채 그린다. 내용이 상단 바 바로 아래까지 닿는지 보려고(#172).
        val scrollPx: Int = 0,
        val native: (@Composable () -> Unit)? = null,
        val dark: Boolean = false,
        // 그린 뒤 목록을 맨 위로 올린다(stick_bottom 화면은 열면 맨 아래로 따라가므로 그 뒤에 올려야 한다, #242).
        val scrollUp: Boolean = false,
        // 상단 바·탭 바를 이만큼 숨긴 채 그린다(0=다 보임~1=다 숨음, #266). null이면 숨김 없는 틀.
        val hidden: Float? = null,
        // 이 글로 스낵바를 띄운 채 그린다(DV-444 — 스낵바가 탭 바를 따라 움직이는지, 입력창을 가리지 않는지).
        val snack: String? = null,
        // 넓은 화면 틀(사이드바, 하단 탭 바 없음)로 그린다.
        val wide: Boolean = false,
        // 가짜 시스템 바(상태 표시줄 위 24dp·내비게이션 바 아래 24dp)를 넣어 그린다(LEADER-521 — JVM에는 OS 바가 없어 edge-to-edge가 안 보임).
        val bars: Boolean = false,
        // 키보드가 열린 채 그린다: 앱 뿌리가 본문을 키보드 위에서 끝내므로 화면 높이를 줄이고 탭 바를 치운다.
        val keyboard: Boolean = false,
        // 탭 안의 하위 화면(티켓 상세·세션 대화)으로 그린다: 상단 바에 뒤로 가기가 있고 하단 탭 바는 숨는다(LEADER-580).
        val sub: Boolean = false,
        // 넓은 화면의 창 폭(dp). 본문 칸(창 - 사이드바 260)이 840 이상이면 목록-상세 두 칸이 된다(DV-655).
        val wideWidth: Int = WIDE_WIDTH,
        val wideHeight: Int = WIDE_HEIGHT,
        // 두 칸의 오른쪽 칸에 연 화면. 목록에서 그 화면을 여는 첫 줄을 칠한다.
        val detail: UiScreen? = null,
        // 두 칸의 왼쪽 칸을 접은 채 그린다(LEADER-691 → 띠 없음 LEADER-692).
        val collapsed: Boolean = false,
        // 사이드바를 아이콘 줄로 접은 채 그린다(LEADER-692).
        val rail: Boolean = false,
        // 경계를 끌어 바꾼 왼쪽 칸 폭(dp, LEADER-692). null이면 기본 폭.
        val listWidth: Int? = null,
        // 왼쪽 칸 아래에 숨은 화면(B | C의 A, LEADER-696). 있으면 보이는 칸 중 가장 왼쪽 칸 머리 줄에 ←가 선다.
        val under: UiScreen? = null,
    )

    private class Who(val me: Me, val badges: Map<String, Int>, val quiet: Map<String, Int> = emptyMap(), val marks: Set<String> = emptySet())

    @Test
    fun drawPhoneBar() {
        val dir = System.getenv("MOONLET_UI_SNAPSHOT_DIR")?.let(::File) ?: return
        val owner = who(dir, "owner") ?: return
        val family = who(dir, "family") ?: return
        val out = File(dir, "png").apply { mkdirs() }
        val shots = listOf(
            Shot("home", owner, Menu.HOME, screen(dir, "home")),
            Shot("todo", owner, Menu.CHECKLIST, screen(dir, "checklist")),
            Shot("all", owner, ALL, screen(dir, "all")),
            Shot("all-end", owner, ALL, screen(dir, "all"), scrollToEnd = true),
            Shot("vpn", owner, Menu.VPN, null, title = "VPN"),
            Shot("tf", owner, "tf", screen(dir, "tf")),
            // 티켓 상세를 조금 내린 상태: 내용이 상단 바 바로 아래·화면 아래까지 닿아야 한다(#172 — 스크롤 밖 빈 띠).
            // 탭 안의 하위 화면이라 하단 탭 바는 숨는다(LEADER-580).
            Shot("tf-ticket", owner, "tf", screen(dir, "tf-ticket"), scrollPx = 330 * DENSITY, sub = true),
            Shot("family-home", family, Menu.HOME, screen(dir, "home.family")),
            Shot("family-todo", family, Menu.CHECKLIST, screen(dir, "checklist")),
            Shot("family-all", family, ALL, screen(dir, "all.family")),
            // 앱 안 알림센터 '알림'(UP-90, 앱 전용 화면). 막대 이름·아이콘은 서버 메뉴 값. tf 알림은 tf를 볼 수 있는 사람에게만 남는다.
            Shot("notices", owner, Menu.MESSAGES, null, title = "알림", native = { Notices(owner, NOTICES) }),
            Shot("family-notices", family, Menu.MESSAGES, null, title = "알림", native = { Notices(family, NOTICES.filter { it.kind != "tf" }) }),
            // 회색 바탕 + 흰 카드 + 떠 있는 탭 바(안 D, #181): 다크, 목록 끝(마지막 줄·떠 있는 버튼이 탭 바 위), 스크롤된 앱 바
            Shot("home-dark", owner, Menu.HOME, screen(dir, "home"), dark = true),
            Shot("tf-dark", owner, "tf", screen(dir, "tf"), dark = true),
            Shot("todo-end", owner, Menu.CHECKLIST, screen(dir, "checklist"), scrollToEnd = true),
            Shot("tf-scrolled", owner, "tf", screen(dir, "tf"), scrollPx = 120 * DENSITY),
            Shot("tf-ticket-end", owner, "tf", screen(dir, "tf-ticket"), scrollToEnd = true, sub = true),
            // Claude Code 세션(렌더러 8, 설계 AR-30 11.2): 맨 아래 고정 입력창이 떠 있는 탭 바 위에 온다('그리핀' 탭에서 연 화면, LEADER-455)
            Shot("cc-session", owner, "admin.cc", screen(dir, "admin-cc-session")),
            // 지난 대화를 위로 올려 읽는 중: 입력창은 면·선 없이 떠 있다(LEADER-597)
            Shot("cc-session-up", owner, "admin.cc", screen(dir, "admin-cc-session"), scrollUp = true),
            // 첫 노드가 전폭 목록인 레포 세션 목록: 첫 줄이 상단 바 아래에서 다른 줄과 같은 높이로 시작한다(LEADER-640·699).
            // 보관함은 안내 글이 먼저라 그대로.
            Shot("cc-repo", owner, "admin.cc", screen(dir, "admin-cc-repo"), sub = true),
            Shot("cc-archive", owner, "admin.cc", screen(dir, "admin-cc-archive"), sub = true),
            // 스크롤로 상단 바·탭 바가 숨는 정도 0·0.5·1(#224·#266): 본문 위 여백이 바와 함께 줄어드는지
            Shot("tf-hidden-0", owner, "tf", screen(dir, "tf"), scrollPx = 120 * DENSITY, hidden = 0f),
            Shot("tf-hidden-50", owner, "tf", screen(dir, "tf"), scrollPx = 120 * DENSITY, hidden = 0.5f),
            Shot("tf-hidden-100", owner, "tf", screen(dir, "tf"), scrollPx = 120 * DENSITY, hidden = 1f),
            // 그리핀 대화도 같은 규칙으로 상단 바가 숨는다(DV-439). 탭 바는 대화 화면에서 치우고 입력창이 맨 아래(DV-411).
            Shot("cc-hidden-0", owner, "admin.cc", screen(dir, "admin-cc-session"), hidden = 0f),
            Shot("cc-hidden-50", owner, "admin.cc", screen(dir, "admin-cc-session"), hidden = 0.5f),
            Shot("cc-hidden-100", owner, "admin.cc", screen(dir, "admin-cc-session"), hidden = 1f),
            // 스낵바는 탭 바 바로 위에 뜨고, 탭 바가 숨는 만큼 같이 내려온다(DV-444). 대화 화면은 입력창 위.
            Shot("tf-snack-0", owner, "tf", screen(dir, "tf"), scrollPx = 120 * DENSITY, hidden = 0f, snack = SNACK),
            Shot("tf-snack-50", owner, "tf", screen(dir, "tf"), scrollPx = 120 * DENSITY, hidden = 0.5f, snack = SNACK),
            Shot("tf-snack-100", owner, "tf", screen(dir, "tf"), scrollPx = 120 * DENSITY, hidden = 1f, snack = SNACK),
            Shot("cc-snack-0", owner, "admin.cc", screen(dir, "admin-cc-session"), hidden = 0f, snack = SNACK),
            Shot("cc-snack-100", owner, "admin.cc", screen(dir, "admin-cc-session"), hidden = 1f, snack = SNACK),
            // 넓은 화면(사이드바): 탭 바가 없어 화면 아래, 대화 화면은 입력창 위.
            Shot("wide-tf-snack", owner, "tf", screen(dir, "tf"), snack = SNACK, wide = true),
            Shot("wide-cc-snack", owner, "admin.cc", screen(dir, "admin-cc-session"), snack = SNACK, wide = true),
            // 넓은 창(DV-655): 본문은 칸 폭을 다 쓴다. 본문 칸이 840dp 이상이면 목록-상세 두 칸(창 1440 · 전체 화면 1920×1080).
            Shot("wide-tf", owner, "tf", screen(dir, "tf"), wide = true),
            // 사이드바 묶음·순서는 폰 '전체'와 같다(LEADER-650) — 집주인·가족 계정 한 장씩
            Shot("wide-home", owner, Menu.HOME, screen(dir, "home"), wide = true, wideHeight = 900),
            Shot("wide-family-home", family, Menu.HOME, screen(dir, "home.family"), wide = true, wideHeight = 900),
            Shot("wide-cc", owner, "admin.cc", screen(dir, "admin-cc"), wide = true),
            Shot("wide-1440-cc", owner, "admin.cc", screen(dir, "admin-cc"), wide = true, wideWidth = 1440, wideHeight = 900),
            Shot("wide-1440-cc-session", owner, "admin.cc", screen(dir, "admin-cc"), wide = true, wideWidth = 1440, wideHeight = 900,
                detail = screen(dir, "admin-cc-session")),
            Shot("wide-1440-tf-ticket", owner, "tf", screen(dir, "tf"), wide = true, wideWidth = 1440, wideHeight = 900, detail = screen(dir, "tf-ticket")),
            // 한 칸씩 밀림(LEADER-691): 그리핀 목록 → 세션(A | B) → 세션에서 연 tf 티켓(B | C), 그리고 왼쪽 칸을 접은 B | C
            Shot("wide-1440-cc-session-ticket", owner, "admin.cc", screen(dir, "admin-cc-session"), wide = true, wideWidth = 1440, wideHeight = 900,
                detail = screen(dir, "tf-ticket"), under = screen(dir, "admin-cc")),
            Shot("wide-1440-cc-session-ticket-collapsed", owner, "admin.cc", screen(dir, "admin-cc-session"), wide = true, wideWidth = 1440, wideHeight = 900,
                detail = screen(dir, "tf-ticket"), collapsed = true, under = screen(dir, "admin-cc")),
            // 왼쪽 메뉴를 아이콘 줄로 접음 · 메뉴와 두 칸 왼쪽 칸을 함께 접음 · 경계를 끌어 왼쪽 칸 560dp(LEADER-692)
            Shot("wide-1440-rail", owner, "admin.cc", screen(dir, "admin-cc"), wide = true, wideWidth = 1440, wideHeight = 900,
                detail = screen(dir, "admin-cc-session"), rail = true),
            Shot("wide-1440-rail-collapsed", owner, "admin.cc", screen(dir, "admin-cc"), wide = true, wideWidth = 1440, wideHeight = 900,
                detail = screen(dir, "admin-cc-session"), rail = true, collapsed = true),
            Shot("wide-1440-resized", owner, "admin.cc", screen(dir, "admin-cc"), wide = true, wideWidth = 1440, wideHeight = 900,
                detail = screen(dir, "admin-cc-session"), listWidth = 560),
            // 탭 바에 없는 메뉴(관리 > 멤버)를 보는 중: 접힌 줄은 탭 바처럼 '전체' 칸이 고른 칸(LEADER-693)
            Shot("wide-1440-rail-admin", owner, Menu.ADMIN_MEMBERS, screen(dir, "home"), wide = true, wideWidth = 1440, wideHeight = 900, rail = true),
            Shot("wide-1100-rail-dark", owner, "tf", screen(dir, "tf"), wide = true, wideWidth = 1100, detail = screen(dir, "tf-ticket"), rail = true, dark = true),
            Shot("wide-1100-todo", owner, Menu.CHECKLIST, screen(dir, "checklist"), wide = true, wideWidth = 1100, detail = screen(dir, "checklist-item")),
            Shot("wide-full-cc-session", owner, "admin.cc", screen(dir, "admin-cc"), wide = true, wideWidth = 1920, wideHeight = 1080,
                detail = screen(dir, "admin-cc-session")),
            Shot("wide-full-cc-session-dark", owner, "admin.cc", screen(dir, "admin-cc"), wide = true, wideWidth = 1920, wideHeight = 1080,
                detail = screen(dir, "admin-cc-session"), dark = true),
        ) + edgeShots(dir, owner)
        val images = shots.associate { it.name to draw(it) }
        images.forEach { (name, image) -> File(out, "shell-$name.phone.png").writeBytes(png(image)) }
        File(out, "shell-route.png").writeBytes(png(sideBySide(listOf("home", "todo", "all", "vpn", "tf", "tf-ticket").map(images::getValue))))
        File(out, "shell-all.png").writeBytes(png(sideBySide(listOf("all", "all-end", "family-home", "family-all").map(images::getValue))))
        File(out, "shell-notices.png").writeBytes(png(sideBySide(listOf("notices", "family-notices").map(images::getValue))))
        File(out, "shell-hidden.png").writeBytes(png(sideBySide(listOf("tf-hidden-0", "tf-hidden-50", "tf-hidden-100").map(images::getValue))))
        File(out, "shell-cc-hidden.png").writeBytes(png(sideBySide(listOf("cc-hidden-0", "cc-hidden-50", "cc-hidden-100").map(images::getValue))))
        File(out, "shell-snack.png").writeBytes(
            png(sideBySide(listOf("tf-snack-0", "tf-snack-50", "tf-snack-100", "cc-snack-0", "cc-snack-100").map(images::getValue))),
        )
        File(out, "shell-wide-snack.png").writeBytes(png(sideBySide(listOf("wide-tf-snack", "wide-cc-snack").map(images::getValue))))
        File(out, "shell-wide-sidebar.png").writeBytes(png(sideBySide(listOf("wide-home", "wide-family-home").map(images::getValue))))
        File(out, "shell-wide-panes.png").writeBytes(png(sideBySide(listOf("wide-1440-cc", "wide-1440-cc-session", "wide-1440-tf-ticket").map(images::getValue))))
        File(out, "shell-wide-shift.png").writeBytes(png(sideBySide(
            listOf("wide-1440-cc-session", "wide-1440-cc-session-ticket", "wide-1440-cc-session-ticket-collapsed").map(images::getValue))))
        // 접힌 메뉴 줄과 폰 떠 있는 탭 바가 같은 칸인지 나란히(LEADER-693)
        File(out, "shell-rail-vs-tabs.png").writeBytes(png(sideBySide(listOf("wide-1440-rail", "home", "wide-1440-rail-admin").map(images::getValue))))
        File(out, "shell-wide-fold.png").writeBytes(png(sideBySide(
            listOf("wide-1440-rail", "wide-1440-cc-session-ticket-collapsed", "wide-1440-resized", "wide-1440-rail-collapsed").map(images::getValue))))
        for ((name, row) in EDGE_ROWS) File(out, "shell-edge-$name.png").writeBytes(png(sideBySide(row.map { images.getValue("edge-$it") })))
        File(out, "shell-layers.png").writeBytes(
            png(sideBySide(listOf("home", "home-dark", "tf", "tf-dark", "tf-scrolled", "todo-end", "tf-ticket-end", "cc-session", "cc-session-up").map(images::getValue))),
        )
    }

    /**
     * 가짜 시스템 바를 넣은 판(LEADER-521, 화면 틀 변경 뒤 동작 점검 UP-195): 홈·할 일·TF·그리핀 대화를 상단 바 숨김 0·50·100%로,
     * 그리핀 대화는 키보드 열림도. 화면 틀(상단 바·탭 바·입력창)이 상태 표시줄·내비게이션 바와 어떻게 만나는지 본다.
     */
    /**
     * 그리핀 화면 보기(LEADER-1029): 실제 서버 화면으로 '할 일'(폰)·'tf 티켓 두 칸'(넓은 창)을 보다가 그리핀 대화로 넘어간다.
     * grab-<이름>-sent.png = 앱이 서버에 보내는 직전 화면 사진(레이어에서 찍어 줄인 것), grab-<이름>-shown.png = 그때 화면에 보이는 그리핀.
     */
    @Test
    fun drawScreenGrab() {
        val dir = System.getenv("MOONLET_UI_SNAPSHOT_DIR")?.let(::File) ?: return
        val owner = who(dir, "owner") ?: return
        val out = File(dir, "png").apply { mkdirs() }
        val pairs = listOf(
            Shot("grab-todo", owner, Menu.CHECKLIST, screen(dir, "checklist")) to Shot("grab-cc", owner, Menu.GRIFFIN, screen(dir, "admin-cc-session")),
            Shot("grab-wide-tf", owner, "tf", screen(dir, "tf"), wide = true, wideWidth = 1440, wideHeight = 900, detail = screen(dir, "tf-ticket")) to
                Shot("grab-wide-cc", owner, Menu.GRIFFIN, screen(dir, "admin-cc"), wide = true, wideWidth = 1440, wideHeight = 900, detail = screen(dir, "admin-cc-session")),
        )
        for ((before, griffin) in pairs) {
            var shot by mutableStateOf(before)
            var grab: ScreenGrab? = null
            var entered = 0
            val width = if (before.wide) before.wideWidth else WIDTH
            val height = if (before.wide) before.wideHeight else HEIGHT
            val scene = ImageComposeScene(width * DENSITY, height * DENSITY, Density(DENSITY.toFloat())) {
                val layer = androidx.compose.ui.graphics.rememberGraphicsLayer()
                val g = remember(layer) { ScreenGrab(layer, griffin = { shot.selected == Menu.GRIFFIN }, onEnterGriffin = { entered++ }) }
                grab = g
                Box(with(g) { Modifier.fillMaxSize().grab() }) {
                    MoonletTheme(ThemeMode.LIGHT, 1f) {
                        androidx.compose.runtime.key(shot.name) { if (shot.wide) Wide(shot) else WithBars(shot) { Phone(shot) } }
                    }
                }
            }
            try {
                var frame = 0L
                repeat(SETTLE_FRAMES) { scene.render(frame++ * FRAME_NANOS) }
                shot = griffin
                var shown = scene.render(frame++ * FRAME_NANOS)
                repeat(SETTLE_FRAMES) { shown = scene.render(frame++ * FRAME_NANOS) }
                check(entered == 1) { "그리핀으로 넘어가는 프레임을 못 알아챔($entered)" }
                val sent = checkNotNull(runBlocking { grab!!.capture() }) { "못 찍음" }
                File(out, "${before.name}-sent.png").writeBytes(sent.png)
                File(out, "${before.name}-shown.png").writeBytes(png(shown))
                println("${before.name}: 보낸 사진 ${sent.w}x${sent.h} ${sent.png.size}바이트")
            } finally {
                scene.close()
            }
        }
    }

    private fun edgeShots(dir: File, owner: Who): List<Shot> {
        val shots = mutableListOf<Shot>()
        for ((name, menu, json) in listOf(
            Triple("home", Menu.HOME, "home"), Triple("todo", Menu.CHECKLIST, "checklist"), Triple("tf", "tf", "tf"),
            Triple("all", ALL, "all"), Triple("ticket", "tf", "tf-ticket"),
        )) {
            val sub = name == "ticket"
            for (h in HIDDEN) shots += Shot("edge-$name-$h", owner, menu, screen(dir, json), scrollPx = 120 * DENSITY, hidden = h / 100f, bars = true, sub = sub)
            shots += Shot("edge-$name-dark-0", owner, menu, screen(dir, json), scrollPx = 120 * DENSITY, hidden = 0f, dark = true, bars = true, sub = sub)
            shots += Shot("edge-$name-dark-100", owner, menu, screen(dir, json), scrollPx = 120 * DENSITY, hidden = 1f, dark = true, bars = true, sub = sub)
        }
        val cc = screen(dir, "admin-cc-session")
        // 그리핀 대화는 지난 대화를 올려 읽는 중(scrollUp, 맨 위에서 160dp 내림)으로 그린다 — 맨 아래면 입력창 뒤가 목록 끝 여백이라
        // 비칠 것이 없고, 맨 위면 앱 바 뒤가 빈다. 앱 바·상태 표시줄 뒤와 입력창·제스처 바 뒤로 대화가 비쳐야 한다(DV-494).
        val up = 160 * DENSITY
        for (h in HIDDEN) shots += Shot("edge-cc-$h", owner, "admin.cc", cc, hidden = h / 100f, bars = true, scrollUp = true, scrollPx = up)
        shots += Shot("edge-cc-dark-0", owner, "admin.cc", cc, hidden = 0f, dark = true, bars = true, scrollUp = true, scrollPx = up)
        shots += Shot("edge-cc-dark-100", owner, "admin.cc", cc, hidden = 1f, dark = true, bars = true, scrollUp = true, scrollPx = up)
        for (h in listOf(0, 100)) shots += Shot("edge-cc-ime-$h", owner, "admin.cc", cc, hidden = h / 100f, bars = true, keyboard = true, scrollUp = true, scrollPx = up)
        shots += Shot("edge-cc-ime-dark-0", owner, "admin.cc", cc, hidden = 0f, dark = true, bars = true, keyboard = true, scrollUp = true, scrollPx = up)
        // 탭 바가 숨는 만큼 떠 있는 버튼·거르기 버튼도 같이 내려가 내비게이션 바 위 16dp에서 멈춘다(LEADER-778)
        for (h in HIDDEN) shots += Shot("edge-fab-$h", owner, "admin.cc", screen(dir, "admin-cc-repo"), hidden = h / 100f, bars = true)
        // 앱 전용 화면(알림): 같은 틀·같은 목록 여백(ScreenContentPadding)
        val notices: @Composable () -> Unit = { Notices(owner, NOTICES + NOTICES.map { it.copy(id = it.id + "b") }) }
        for (h in listOf(0, 100)) shots += Shot("edge-notices-$h", owner, Menu.MESSAGES, null, title = "알림", native = notices, hidden = h / 100f, bars = true)
        shots += Shot("edge-notices-dark-0", owner, Menu.MESSAGES, null, title = "알림", native = notices, hidden = 0f, dark = true, bars = true)
        return shots
    }

    /** 앱 뿌리(MoonletApp)처럼 bg 면 위에 가짜 시스템 바를 [LocalExtraInsets]로 넣고, 그 자리를 알게 시각·홈 인디케이터를 얹는다. */
    @Composable
    private fun WithBars(shot: Shot, content: @Composable () -> Unit) {
        if (!shot.bars) return content()
        // 키보드가 열리면 내비게이션 바는 키보드 밑에 있다 — 앱 뿌리의 imePadding이 그 높이를 먹어 본문 아래 여백이 0이 된다.
        val bars = WindowInsets(top = STATUS.dp, bottom = if (shot.keyboard) 0.dp else NAV.dp)
        val c = MoonletTheme.colors
        Surface(Modifier.fillMaxSize(), color = c.bg) {
            CompositionLocalProvider(LocalExtraInsets provides bars) { content() }
            Box(Modifier.fillMaxSize()) {
                Text("9:41", color = c.text, fontSize = 12.sp, modifier = Modifier.align(Alignment.TopStart).padding(start = 20.dp, top = 4.dp))
                if (!shot.keyboard) Box(Modifier.align(Alignment.BottomCenter).padding(bottom = 9.dp).size(120.dp, 5.dp).background(c.text, CircleShape))
            }
        }
    }

    @Composable
    private fun Notices(who: Who, inbox: List<InboxMessage>) {
        val menus = who.me.menus.map { it.key }.toSet()
        Box(Modifier.padding(horizontal = 20.dp)) {
            MessagesContent(inbox) { m -> noticeTarget(m, menus)?.let { {} } }
        }
    }

    private fun who(dir: File, who: String): Who? {
        val me = File(dir, "me/$who.json").takeIf { it.exists() }?.let { json.decodeFromString<Me>(it.readText()) } ?: return null
        val badges = File(dir, "me/$who.badges.json").takeIf { it.exists() }?.let { json.decodeFromString<MenuBadges>(it.readText()) }
        return Who(me, badges?.badges.orEmpty(), badges?.quiet.orEmpty(), badges?.new.orEmpty().toSet())
    }

    private fun screen(dir: File, name: String): UiScreen = json.decodeFromString(File(dir, "json/$name.json").readText())

    private fun draw(shot: Shot): Image {
        val width = if (shot.wide) shot.wideWidth else WIDTH
        val height = if (shot.wide) shot.wideHeight else if (shot.keyboard) HEIGHT - KEYBOARD else HEIGHT
        val scene = ImageComposeScene(width * DENSITY, height * DENSITY, Density(DENSITY.toFloat())) {
            MoonletTheme(if (shot.dark) ThemeMode.DARK else ThemeMode.LIGHT, 1f) { if (shot.wide) Wide(shot) else WithBars(shot) { Phone(shot) } }
        }
        try {
            // 상단 바 색은 화면이 바탕(bg_grouped)·스크롤을 올린 뒤 바뀌며 움직인다(#181) — 프레임을 이어 그려 다 바뀐 뒤를 본다.
            for (frame in 0 until SETTLE_FRAMES) scene.render(frame * FRAME_NANOS)
            if (!shot.scrollUp) return scene.render(SETTLE_FRAMES * FRAME_NANOS)
            runBlocking { lists.getValue(shot.name).scrollToItem(0, shot.scrollPx) }
            for (frame in SETTLE_FRAMES until 2 * SETTLE_FRAMES) scene.render(frame * FRAME_NANOS)
            return scene.render(2 * SETTLE_FRAMES * FRAME_NANOS)
        } finally {
            scene.close()
        }
    }

    /** 앱 PhoneShell과 같은 틀(PhoneFrame): 상단 바 · 화면(떠 있는 탭 바 뒤까지) · 떠 있는 탭 바(PhoneBar). */
    @Composable
    private fun Phone(shot: Shot) {
        val c = MoonletTheme.colors
        val tabs = phoneTabs(shot.who.me, shot.who.badges, marks = shot.who.marks)
        val active = activeTab(tabs, shot.selected)
        val stacked = active != shot.selected
        val topBar = remember { TopBarState() }
        val chrome = remember { shot.hidden?.let(::chromeHidden) }
        val snackbar = remember { SnackbarSpot() }
        ShowSnack(shot, snackbar)
        PhoneFrame(
            topBar = { MoonletTopBar(topBar, fallbackTitle = shot.title, fallbackBack = if (stacked) ({}) else null) },
            bottomBar = { PhoneBar(tabs, active) {} },
            snackbar = snackbar,
            chrome = chrome,
            keyboardUp = shot.keyboard,
            background = topBar.background,
            tabHome = tabBarShown(!stacked, topBar.onBack != null),
        ) {
            val screen = shot.screen
            if (shot.native != null) {
                shot.native.invoke()
            } else if (screen == null) {
                Text("(VPN 화면 — 기기 VPN이 있어야 그려져 이 그림에서는 비워 둠)", color = c.textMuted, modifier = Modifier.padding(Space.XL))
            } else {
                val entry = remember { UiEntry(screen.route, screen.params).also { it.show(screen, keepEdits = false) } }
                val scope = remember { RenderScope(baseUrl = "", form = entry.form, onCommands = {}, onEdit = { _, _ -> }) }
                // 숨김 틀이 있으면 앱처럼 화면에도 내려 준다(대화 화면이 탭 바를 치우는 신호, DV-411).
                CompositionLocalProvider(LocalTopBar provides topBar, LocalChromeVisibility provides chrome) {
                    ServerScreenContent(
                        screen = screen,
                        title = screen.title,
                        scope = scope,
                        listState = remember { LazyListState(if (shot.scrollToEnd) 999 else 0, shot.scrollPx).also { lists[shot.name] = it } },
                        loading = false,
                        error = null,
                        onBack = if (shot.sub) ({}) else null,
                    )
                }
            }
        }
    }

    /** 앱 넓은 화면과 같은 틀(WideFrame): 고정 사이드바 · 화면. 탭 바가 없어 스낵바는 화면 아래(대화 화면은 입력창 위). */
    @Composable
    private fun Wide(shot: Shot) {
        val snackbar = remember { SnackbarSpot() }
        ShowSnack(shot, snackbar)
        WideFrame(sidebar = { Sidebar(shot.who.me, shot.selected, shot.rail, onToggle = {}, badges = shot.who.badges, quiet = shot.who.quiet, marks = shot.who.marks) {} }, snackbar = snackbar) {
            val list = shot.screen!!
            val detail = shot.detail
            // 앱 ServerScreen과 같은 판단: 본문 칸이 TWO_PANE_MIN 이상이면 두 칸(열린 상세가 있을 때)
            BoxWithConstraints {
                if (detail != null && maxWidth >= TWO_PANE_MIN) {
                    Strip(listOfNotNull(shot.under, list, detail), shot.collapsed, shot.listWidth?.dp ?: LIST_PANE)
                } else {
                    Pane(detail ?: list)
                }
            }
        }
    }

    /** 앱 ServerScreen의 넓은 창 띠와 같은 칸·머리 줄([paneHeader]). 왼쪽 칸은 오른쪽 칸에 연 줄을 칠한다. */
    @Composable
    private fun Strip(stack: List<UiScreen>, folded: Boolean, listWidth: androidx.compose.ui.unit.Dp = LIST_PANE) {
        PaneStrip(stack, folded = folded, listWidth = listWidth, onResize = {}) { screen, role ->
            val left = role == PaneRole.Left
            CompositionLocalProvider(
                LocalFrameBackground provides LocalFrameBackground.current.takeUnless { left },
                LocalOpenedLink provides if (left) screen.body.firstNotNullOfOrNull(::firstLink) else null,
            ) { Pane(screen, paneHeader(role, stack.indexOf(screen))) }
        }
    }

    @Composable
    private fun Pane(screen: UiScreen, header: PaneHeader = PaneHeader()) {
        val entry = remember { UiEntry(screen.route, screen.params).also { it.show(screen, keepEdits = false) } }
        val scope = remember { RenderScope(baseUrl = "", form = entry.form, onCommands = {}, onEdit = { _, _ -> }) }
        ServerScreenContent(
            screen = screen,
            title = screen.title,
            scope = scope,
            listState = remember { LazyListState() },
            loading = false,
            error = null,
            onBack = header.back?.let { {} },
            onClose = if (header.close) ({}) else null,
            onFold = if (header.fold) ({}) else null,
        )
    }

    /**
     * 넓은 창 칸 띠의 전환(집주인 지시 LEADER-696)을 실제 서버 화면으로 프레임마다 그린다: 그리핀 목록(A) · 세션(B) · 세션에서 연 tf 티켓(C).
     * 장면마다 전환 시작 · 약 1/3 · 약 2/3 · 끝을 나란히 <dir>/png/shell-strip-<장면>.png로.
     */
    @Test
    fun drawPaneTransitions() {
        val dir = System.getenv("MOONLET_UI_SNAPSHOT_DIR")?.let(::File) ?: return
        val owner = who(dir, "owner") ?: return
        val out = File(dir, "png").apply { mkdirs() }
        val a = screen(dir, "admin-cc")
        val b = screen(dir, "admin-cc-session")
        val c = screen(dir, "tf-ticket")
        // 장면: 이름, 시작 (스택, 접힘), 끝 (스택, 접힘)
        val scenes = listOf(
            Triple("open", listOf(a) to false, listOf(a, b) to false),
            Triple("close", listOf(a, b) to false, listOf(a) to false),
            Triple("shift", listOf(a, b) to false, listOf(a, b, c) to false),
            Triple("back", listOf(a, b, c) to false, listOf(a, b) to false),
            Triple("fold", listOf(a, b) to false, listOf(a, b) to true),
            Triple("unfold", listOf(a, b) to true, listOf(a, b) to false),
        )
        for ((name, from, to) in scenes) {
            var state by mutableStateOf(from)
            // 효과(LaunchedEffect)는 앱의 메인 스레드처럼 줄 세워 프레임 사이에 돌린다. 기본(Unconfined)은 배치 도중에 바로 돌려,
            // 칸 폭이 바뀌는 동안 대화 화면의 맨 아래 따라가기(stick_bottom)가 배치 안에서 스크롤해 효과가 모두 멈춘다(앱에는 없는 일).
            val tasks = java.util.concurrent.ConcurrentLinkedQueue<Runnable>()
            val main = java.util.concurrent.Executor { tasks.add(it) }.asCoroutineDispatcher()
            fun drain() {
                while (true) (tasks.poll() ?: break).run()
            }
            val errors = CoroutineExceptionHandler { _, e -> System.err.println("strip-effect-error $name: $e") }
            val scene = ImageComposeScene(STRIP_WIDTH * DENSITY, WIDE_HEIGHT * DENSITY, Density(DENSITY.toFloat()), main + errors) {
                MoonletTheme(ThemeMode.LIGHT, 1f) {
                    WideFrame(sidebar = { Sidebar(owner.me, "admin.cc", collapsed = false, onToggle = {}) {} }, snackbar = remember { SnackbarSpot() }) {
                        Strip(state.first, state.second)
                    }
                }
            }
            try {
                var t = 0L
                fun at(ms: Long): Image {
                    while (t < ms) {
                        drain()
                        scene.render(t * 1_000_000L)
                        t += 16
                    }
                    drain()
                    return scene.render(t * 1_000_000L)
                }
                val frames = mutableListOf(at(1_000))
                state = to
                val start = t
                frames += at(start + 80)
                frames += at(start + 160)
                frames += at(start + 1_000)
                File(out, "shell-strip-$name.png").writeBytes(png(sideBySide(frames)))
            } finally {
                scene.close()
            }
        }
    }

    /** 노드 안 첫 list_item이 여는 화면 — 두 칸 그림에서 그 줄을 '열린 줄'로 칠한다. */
    private fun firstLink(node: kotlinx.serialization.json.JsonElement): Pair<String, Map<String, String>>? = when (node) {
        is JsonObject -> if (node["type"]?.jsonPrimitive?.content == "list_item") {
            when (val action = node["action"]) {
                is JsonObject -> action.linkTarget()
                is kotlinx.serialization.json.JsonArray -> action.filterIsInstance<JsonObject>().firstNotNullOfOrNull { it.linkTarget() }
                else -> null
            }
        } else node.values.firstNotNullOfOrNull(::firstLink)
        is kotlinx.serialization.json.JsonArray -> node.firstNotNullOfOrNull(::firstLink)
        else -> null
    }

    @Composable
    private fun ShowSnack(shot: Shot, snackbar: SnackbarSpot) {
        shot.snack?.let { LaunchedEffect(it) { snackbar.host.showSnackbar(it, withDismissAction = true, duration = SnackbarDuration.Indefinite) } }
    }

    /** [hidden]만큼 숨은 [ChromeVisibility] — 목록이 그 비율만큼 전진 스크롤한 것으로 만든다. */
    private fun chromeHidden(hidden: Float) = ChromeVisibility(maxHidePx = 1f).also {
        if (hidden > 0f) it.connection.onPostScroll(Offset(0f, -hidden), Offset.Zero, NestedScrollSource.Drag)
    }

    private fun sideBySide(images: List<Image>): Image {
        val gap = 16 * DENSITY
        val surface = SkSurface.makeRasterN32Premul(images.sumOf { it.width } + gap * (images.size - 1), images.maxOf { it.height })
        surface.canvas.clear(0xFF333333.toInt())
        var x = 0f
        for (image in images) {
            surface.canvas.drawImageRect(image, Rect.makeXYWH(x, 0f, image.width.toFloat(), image.height.toFloat()))
            x += image.width + gap
        }
        return surface.makeImageSnapshot()
    }

    private fun png(image: Image): ByteArray = image.encodeToData(EncodedImageFormat.PNG)!!.bytes

    private companion object {
        // 실제 서버가 남기는 모양(tf.py ask_payload · app_updates.announce). 사람이 보낸 옛 메시지는 화면에서 빠진다.
        val NOTICES = listOf(
            // 열 화면이 붙은 tf 알림(issue #158 뒤)과 붙지 않은 옛 tf 알림. 목록 모양은 같다.
            InboxMessage(
                "n5", "tf", "의견이 필요해요 · moonlet", "알림을 누르면 그 티켓을 바로 열까요?", "2026-10-30T03:20:00Z",
                menu = "tf", route = "tf/ticket", params = """{"node": "moonlet:/", "t": "UP-153"}""",
            ),
            InboxMessage("n4", "tf", "의견이 필요해요 · moonlet", "'대화'를 알림센터로 바꿀까요?", "2026-10-30T02:12:00Z"),
            InboxMessage("n3", "app_update", "Moonlet 업데이트", "Android 0.1.18이 나왔어요", "2026-10-30T01:40:00Z"),
            InboxMessage("n2", "app_update", "Moonlet 업데이트", "Android 0.1.17이 나왔어요", "2026-10-29T01:00:00Z"),
            InboxMessage("m1", "message", "엄마: 장보기", "우유랑 계란 사 왔어요", "2026-10-28T08:05:00Z", senderId = 1, senderName = "엄마"),
        )
        const val SNACK = "할 일을 끝냈어요"
        // 가짜 시스템 바(EdgeToEdgeTest와 같은 값)와 키보드 높이(dp)
        const val STATUS = 24
        const val NAV = 24
        const val KEYBOARD = 300
        val HIDDEN = listOf(0, 50, 100)
        val EDGE_ROWS = listOf("home", "todo", "tf", "all", "ticket").map { name ->
            name to HIDDEN.map { "$name-$it" } + listOf("$name-dark-0", "$name-dark-100")
        } + listOf(
            "cc" to HIDDEN.map { "cc-$it" } + listOf("cc-dark-0", "cc-dark-100", "cc-ime-0", "cc-ime-100", "cc-ime-dark-0"),
            "notices" to listOf("notices-0", "notices-100", "notices-dark-0"),
            "fab" to HIDDEN.map { "fab-$it" },
        )
        const val WIDTH = 360
        const val HEIGHT = 780
        const val WIDE_WIDTH = 1024
        const val WIDE_HEIGHT = 700
        // 칸 띠 전환 그림의 창 폭: 사이드바 260 + 본문 칸 1040(두 칸)
        const val STRIP_WIDTH = 1300
        const val TOP_BAR = 64
        const val DENSITY = 2
        const val FRAME_NANOS = 16_000_000L
        const val SETTLE_FRAMES = 60
    }
}
