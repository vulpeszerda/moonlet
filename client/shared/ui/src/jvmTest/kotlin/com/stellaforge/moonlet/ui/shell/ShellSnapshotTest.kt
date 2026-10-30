package com.stellaforge.moonlet.ui.shell

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.core.model.Me
import com.stellaforge.moonlet.core.model.Menu
import com.stellaforge.moonlet.core.model.MenuBadges
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.core.ui.UiScreen
import com.stellaforge.moonlet.ui.common.LocalTopBar
import com.stellaforge.moonlet.ui.common.MoonletTopBar
import com.stellaforge.moonlet.ui.common.TopBarState
import com.stellaforge.moonlet.ui.sdui.RenderScope
import com.stellaforge.moonlet.ui.sdui.ServerScreenContent
import com.stellaforge.moonlet.ui.sdui.UiEntry
import com.stellaforge.moonlet.ui.theme.MoonletIcons
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.theme.Space
import kotlinx.serialization.json.Json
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

    private class Shot(val name: String, val who: Who, val selected: String, val screen: UiScreen?, val title: String? = null, val scrollToEnd: Boolean = false)

    private class Who(val me: Me, val badges: Map<String, Int>)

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
            Shot("family-home", family, Menu.HOME, screen(dir, "home.family")),
            Shot("family-todo", family, Menu.CHECKLIST, screen(dir, "checklist")),
            Shot("family-all", family, ALL, screen(dir, "all.family")),
        )
        val images = shots.associate { it.name to draw(it) }
        images.forEach { (name, image) -> File(out, "shell-$name.phone.png").writeBytes(png(image)) }
        File(out, "shell-route.png").writeBytes(png(sideBySide(listOf("home", "todo", "all", "vpn", "tf").map(images::getValue))))
        File(out, "shell-all.png").writeBytes(png(sideBySide(listOf("all", "all-end", "family-home", "family-all").map(images::getValue))))
    }

    private fun who(dir: File, who: String): Who? {
        val me = File(dir, "me/$who.json").takeIf { it.exists() }?.let { json.decodeFromString<Me>(it.readText()) } ?: return null
        val badges = File(dir, "me/$who.badges.json").takeIf { it.exists() }?.let { json.decodeFromString<MenuBadges>(it.readText()).badges }
        return Who(me, badges.orEmpty())
    }

    private fun screen(dir: File, name: String): UiScreen = json.decodeFromString(File(dir, "json/$name.json").readText())

    private fun draw(shot: Shot): Image {
        val scene = ImageComposeScene(WIDTH * DENSITY, HEIGHT * DENSITY, Density(DENSITY.toFloat())) {
            MoonletTheme(ThemeMode.LIGHT, 1f) { Phone(shot) }
        }
        try {
            scene.render(0)
            return scene.render(FRAME_NANOS)
        } finally {
            scene.close()
        }
    }

    /** 앱 PhoneShell과 같은 배치: 상단 바 · 화면 · 하단 막대(PhoneBar). */
    @Composable
    private fun Phone(shot: Shot) {
        val c = MoonletTheme.colors
        val tabs = phoneTabs(shot.who.me, shot.who.badges)
        val active = activeTab(tabs, shot.selected)
        val stacked = active != shot.selected
        val topBar = remember { TopBarState() }
        Surface(Modifier.fillMaxSize(), color = c.bg) {
            Column {
                MoonletTopBar(topBar, fallbackTitle = shot.title, fallbackBack = if (stacked) ({}) else null)
                Box(Modifier.weight(1f)) {
                    val screen = shot.screen
                    if (screen == null) {
                        Text("(VPN 화면 — 기기 VPN이 있어야 그려져 이 그림에서는 비워 둠)", color = c.textMuted, modifier = Modifier.padding(Space.XL))
                    } else {
                        val entry = remember { UiEntry(screen.route, screen.params).also { it.show(screen, keepEdits = false) } }
                        val scope = remember { RenderScope(baseUrl = "", form = entry.form, onCommands = {}, onEdit = { _, _ -> }) }
                        CompositionLocalProvider(LocalTopBar provides topBar) {
                            ServerScreenContent(
                                screen = screen,
                                title = screen.title,
                                scope = scope,
                                listState = remember { LazyListState(if (shot.scrollToEnd) 999 else 0) },
                                loading = false,
                                error = null,
                                onRefresh = {},
                                onBack = null,
                            )
                        }
                    }
                }
                PhoneBar(tabs, active) {}
            }
        }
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
        const val WIDTH = 360
        const val HEIGHT = 780
        const val TOP_BAR = 64
        const val DENSITY = 2
        const val FRAME_NANOS = 16_000_000L
    }
}
