package com.stellaforge.moonlet.ui.files

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.lazy.grid.rememberLazyGridState
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.material3.Surface
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import com.russhwolf.settings.PropertiesSettings
import com.stellaforge.moonlet.core.files.FileEntry
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.ui.common.LocalBottomBarInset
import com.stellaforge.moonlet.ui.common.LocalExtraInsets
import com.stellaforge.moonlet.ui.common.ScreenSide
import androidx.compose.foundation.layout.padding
import com.stellaforge.moonlet.ui.components.BottomFadeAbove
import com.stellaforge.moonlet.ui.components.FloatingHeight
import com.stellaforge.moonlet.ui.sdui.searchBottom
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.theme.Space
import org.jetbrains.skia.Bitmap
import java.util.Properties
import kotlin.math.abs
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/**
 * 파일 폴더 화면 [+]·여백(LEADER-971, DV-1427): [+]는 🔍와 같은 56dp 원이고 같은 아래 끝에 뜬다.
 * 끝까지 내리면 마지막 줄 아래 끝이 버튼 위 끝보다 [BottomFadeAbove](16dp) 이상 위 — 목록·격자, 제스처 막대 24·48dp,
 * 탭 바 없음(barInset = 제스처 막대, 앱 Shell과 같음)·barInset 0(Shell 밖) 모두.
 */
class FilesFloatingTest {
    private val d = 2f
    private val w = 360
    private val h = 780

    private val entries = (1..40).map { FileEntry("파일-$it.txt", "/tmp/파일-$it.txt", "file", size = 1_000L * it, mtime = 1_795_200_000_000L) }

    private class Measured(val buttonsBottom: Dp, val accent: Int, val gapPx: Int, val bmp: Bitmap)

    private fun measure(grid: Boolean, safe: Dp, barInset: Dp, dock: Dp = 0.dp): Measured {
        var buttonsBottom = 0.dp
        var accent = 0
        var gap = -1
        val list = androidx.compose.runtime.mutableStateOf<androidx.compose.foundation.lazy.LazyListState?>(null)
        val gridS = androidx.compose.runtime.mutableStateOf<androidx.compose.foundation.lazy.grid.LazyGridState?>(null)
        val scene = ImageComposeScene(w * d.toInt(), h * d.toInt(), Density(d)) {
            CompositionLocalProvider(LocalExtraInsets provides WindowInsets(bottom = safe)) {
                MoonletTheme(ThemeMode.LIGHT, 1f) {
                    Surface(Modifier.fillMaxSize(), color = MoonletTheme.colors.bg) {
                        CompositionLocalProvider(LocalBottomBarInset provides barInset, LocalFilesDock provides dock) {
                            buttonsBottom = searchBottom(barInset)
                            accent = MoonletTheme.colors.accentFill.toArgb()
                            // 끝까지 내린 상태로 시작(넘친 위치는 lazy 목록이 끝에 맞춰 되돌린다)
                            val ls = rememberLazyListState(initialFirstVisibleItemIndex = 10_000).also { list.value = it }
                            val gs = rememberLazyGridState(initialFirstVisibleItemIndex = 10_000).also { gridS.value = it }
                            val s = DirState("server", "맥미니", "/tmp", "/", "/").also { it.entries = entries; it.total = entries.size }
                            val p = FileViewPrefs(PropertiesSettings(Properties())).also { it.grid(grid) }
                            // 앱 화면 틀처럼 좌우 ScreenSide를 들인다 — 폴더 화면은 bleed(ScreenSide)로 화면 끝까지 넓힌다
                            Box(Modifier.fillMaxSize().padding(horizontal = ScreenSide)) {
                                FolderBody(s, ls, p.arrange(entries, ""), false, p, { _, _, _ -> }, {}, {}, null, {}, {}, {}, {}, {}, {}, gridState = gs)
                            }
                        }
                    }
                }
            }
        }
        try {
            scene.render(0)
            scene.render(16_000_000L)
            val img = scene.render(1_000_000_000L)
            gap = if (grid) {
                val info = gridS.value!!.layoutInfo
                val last = info.visibleItemsInfo.last()
                assertEquals(info.totalItemsCount - 1, last.index, "격자가 끝까지 내려가야 함")
                info.viewportEndOffset - (last.offset.y + last.size.height)
            } else {
                val info = list.value!!.layoutInfo
                val last = info.visibleItemsInfo.last()
                assertEquals(info.totalItemsCount - 1, last.index, "목록이 끝까지 내려가야 함")
                info.viewportEndOffset - (last.offset + last.size)
            }
            return Measured(buttonsBottom, accent, gap, Bitmap.makeFromImage(img))
        } finally {
            scene.close()
        }
    }

    /** 오른쪽 아래 절반에서 키 컬러(accentFill) 점의 상자 → (left, top, right, bottom) px. */
    private fun accentBox(m: Measured): IntArray {
        var l = Int.MAX_VALUE; var t = Int.MAX_VALUE; var r = -1; var b = -1
        for (y in m.bmp.height / 2 until m.bmp.height) for (x in m.bmp.width / 2 until m.bmp.width) {
            if (m.bmp.getColor(x, y) == m.accent) { l = minOf(l, x); t = minOf(t, y); r = maxOf(r, x); b = maxOf(b, y) }
        }
        assertTrue(r >= 0, "[+] 버튼(키 컬러)을 못 찾음")
        return intArrayOf(l, t, r + 1, b + 1)
    }

    @Test
    fun addButtonIs56dpCircleOnSearchLine() {
        for (safe in listOf(24.dp, 48.dp)) {
            val m = measure(grid = false, safe = safe, barInset = safe)
            val (l, t, r, b) = accentBox(m).toList()
            val size = (FloatingHeight.value * d).toInt()
            // 둥근 가장자리 안티에일리어싱으로 바깥 1~2px은 키 컬러가 아닐 수 있다
            assertTrue(abs((r - l) - size) <= 3, "[+] 폭 ${(r - l) / d}dp — 56dp여야 함(safe=$safe)")
            assertTrue(abs((b - t) - size) <= 3, "[+] 높이 ${(b - t) / d}dp — 56dp여야 함(safe=$safe)")
            // 아래 끝 = 🔍와 같은 searchBottom
            val expectBottom = m.bmp.height - (m.buttonsBottom.value * d).toInt()
            assertTrue(abs(b - expectBottom) <= 2, "[+] 아래 끝 $b px, 🔍 아래 끝 $expectBottom px(safe=$safe)")
            // 오른쪽 끝에서 Inset.PAGE(16dp)
            assertTrue(abs((m.bmp.width - r) - (16 * d).toInt()) <= 2, "[+] 오른쪽 여백 ${(m.bmp.width - r) / d}dp")
        }
    }

    @Test
    fun lastRowClearsButtonsAtEnd() {
        for (grid in listOf(false, true)) for (safe in listOf(24.dp, 48.dp)) for (bar in listOf(safe, 0.dp)) {
            val m = measure(grid = grid, safe = safe, barInset = bar)
            val buttonTopPx = ((m.buttonsBottom + FloatingHeight).value * d).toInt()
            val need = buttonTopPx + (BottomFadeAbove.value * d).toInt()
            assertTrue(m.gapPx >= need - 1, "grid=$grid safe=$safe bar=$bar: 마지막 줄 아래 끝이 화면 아래에서 ${m.gapPx / d}dp, 버튼 위 끝 + 16dp = ${need / d}dp 이상이어야 함")
        }
    }

    @Test
    fun transferDockLiftsListEnd() {
        // 전송 띠(높이 48dp로 둠)가 보이면 여백이 띠 위 끝 + 16dp까지 올라간다
        val dock = 48.dp
        for (grid in listOf(false, true)) {
            val m = measure(grid = grid, safe = 24.dp, barInset = 24.dp, dock = dock)
            val dockTopPx = ((m.buttonsBottom + FloatingHeight + Space.SM + dock).value * d).toInt()
            val need = dockTopPx + (BottomFadeAbove.value * d).toInt()
            assertTrue(m.gapPx >= need - 1, "grid=$grid: 마지막 줄 ${m.gapPx / d}dp, 띠 위 끝 + 16dp = ${need / d}dp 이상이어야 함")
        }
        assertEquals(96.dp, floatingTopOf(40.dp, 0.dp))  // 40 + 56
        assertEquals(40.dp + 56.dp + 48.dp + 8.dp, floatingTopOf(40.dp, 48.dp))
    }
}
