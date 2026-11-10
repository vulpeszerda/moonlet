package com.stellaforge.moonlet.ui.shell

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.layout.onGloballyPositioned
import androidx.compose.ui.layout.positionInRoot
import androidx.compose.ui.unit.Density
import com.stellaforge.moonlet.core.model.Me
import com.stellaforge.moonlet.core.model.Member
import com.stellaforge.moonlet.core.model.Menu
import com.stellaforge.moonlet.core.model.RoleRef
import com.stellaforge.moonlet.core.model.UserStatus
import com.stellaforge.moonlet.ui.common.SnackbarSpot
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/**
 * 왼쪽 메뉴 접기(집주인 지시 LEADER-692)를 실제로 눌러 본다: 사이드바 맨 위 줄의 버튼으로 아이콘 줄(72dp)로 접히고 본문이 그만큼 넓어지며,
 * 접힌 줄 맨 위 같은 버튼으로 다시 펼친다. 접힌 줄의 아이콘을 누르면 그 메뉴로 간다.
 */
@OptIn(ExperimentalComposeUiApi::class)
class SidebarRailTest {
    private val square = "M4,4h16v16H4z"
    private val me = Me(
        user = Member(1, "dad@example.com", "아빠", role = RoleRef("captain", "Captain"), status = UserStatus.ACTIVE, isOwner = true, createdAt = ""),
        permissions = emptyList(),
        // TF만 탭 바(pin) 메뉴 — 접힌 줄은 탭 바와 같이 홈 · TF · '전체'만(LEADER-693)
        menus = listOf(
            Menu(Menu.HOME, "홈", "home", 0, iconPath = square),
            Menu("tf", "TF", "work", 1, iconPath = square, pin = 1),
            Menu(Menu.CHECKLIST, "할 일", "work", 2, iconPath = square),
            Menu(Menu.VPN, "VPN", "admin", 3, iconPath = square),
        ),
    )

    private val W = 1000
    private val H = 600

    private fun ImageComposeScene.tap(at: Offset, t: Long) {
        sendPointerEvent(PointerEventType.Move, at, timeMillis = t)
        sendPointerEvent(PointerEventType.Press, at, timeMillis = t + 10)
        render((t + 16) * 1_000_000L)
        sendPointerEvent(PointerEventType.Release, at, timeMillis = t + 60)
        render((t + 80) * 1_000_000L)
    }

    @Test
    fun toggleFoldsToRailAndRailIconsNavigate() {
        var collapsed by mutableStateOf(false)
        var selected by mutableStateOf(Menu.HOME)
        var contentLeft = -1f
        val scene = ImageComposeScene(W, H, Density(1f)) {
            MoonletTheme {
                WideFrame(
                    sidebar = { Sidebar(me, selected, collapsed, onToggle = { collapsed = !collapsed }) { selected = it } },
                    snackbar = remember { SnackbarSpot() },
                ) {
                    Box(Modifier.fillMaxSize().onGloballyPositioned { contentLeft = it.positionInRoot().x })
                }
            }
        }
        var t = 1_000L
        fun settle() {
            repeat(10) { scene.render(t * 1_000_000L); t += 16 }
        }
        // 맨 위 줄에서 [xs] 자리를 위에서부터 눌러 접기/펼치기 버튼을 찾는다
        fun tapToggle(xs: List<Float>) {
            val before = collapsed
            for (y in listOf(30f, 38f, 46f, 54f, 62f)) for (x in xs) {
                if (collapsed == before) {
                    scene.tap(Offset(x, y), t)
                    t += 200
                }
            }
        }
        try {
            settle()
            assertEquals(SidebarWidth.value, contentLeft, "펼침: 본문은 사이드바 260 뒤")
            // 펼친 사이드바: 제목 줄 오른쪽 끝(사이드바 260 − 안쪽 여백 − 48dp 칸)
            tapToggle(listOf(200f, 212f, 224f))
            assertTrue(collapsed, "제목 줄 버튼 → 접힘")
            settle()
            assertEquals(SidebarRailWidth.value, contentLeft, "접힘: 본문이 아이콘 줄 72 뒤로 넓어짐")

            // 접힌 줄을 위에서 아래로 훑어 누르며 고른 메뉴를 차례로 모은다 = 탭 바 칸 순서(홈 · TF · '전체')
            val visited = mutableListOf<String>()
            var y = 100f
            while (y < H - 20) {
                scene.tap(Offset(SidebarRailWidth.value / 2, y), t)
                t += 200
                if (visited.lastOrNull() != selected) visited += selected
                y += 12f
            }
            assertEquals(phoneTabs(me).map { it.key }, visited, "접힌 줄 = 탭 바 칸(같은 함수 phoneTabs)")
            assertEquals(listOf(Menu.HOME, "tf", ALL), visited, "탭 바에 없는 할 일·VPN은 줄에 없음")
            assertTrue(collapsed, "메뉴를 옮겨도 접힌 채")

            tapToggle(listOf(SidebarRailWidth.value / 2))
            assertTrue(!collapsed, "접힌 줄 맨 위 같은 자리 버튼 → 펼침")
            settle()
            assertEquals(SidebarWidth.value, contentLeft)
        } finally {
            scene.close()
        }
    }
}
