package com.stellaforge.moonlet.ui.files

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.material3.Surface
import androidx.compose.runtime.mutableStateOf
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.unit.Density
import com.russhwolf.settings.PropertiesSettings
import com.stellaforge.moonlet.core.files.FileEntry
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.ui.common.ScreenSide
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import org.jetbrains.skia.Bitmap
import org.jetbrains.skia.EncodedImageFormat
import java.util.Properties
import kotlin.math.abs
import kotlin.test.Test
import kotlin.test.assertTrue

/**
 * 폴더 목록 선택 모드에서 고른 줄의 글자가 밀리지 않는다(DV-14528, PR #1066 뒤 회귀).
 * 고른 표시 칸은 고르기 전 앞 칸과 같은 폭 — 그림을 받았으면 40dp, 못 받아 아이콘이면 24dp.
 * 같은 종류(그림 없는 PDF·메모·그림 있는 PDF)끼리 고른 줄과 안 고른 줄의 제목 시작 x가 같아야 한다.
 */
class FilesSelectLeadTest {
    private val d = 2f
    private val w = 360
    private val h = 780
    private val t = 1_795_200_000_000L

    private fun pdf(name: String) = FileEntry(name, "/tmp/$name", "file", size = 2_048, mtime = t, mime = "application/pdf")
    private fun txt(name: String) = FileEntry(name, "/tmp/$name", "file", size = 2_048, mtime = t, mime = "text/plain")
    private fun mp4(name: String) = FileEntry(name, "/tmp/$name", "file", size = 2_048, mtime = t, mime = "video/mp4")

    // 이름 앞 글자를 같게 두어 줄마다 제목 첫 획이 같은 자리에 온다
    private val brokenOn = pdf("가가 1.pdf")
    private val brokenOff = pdf("가가 2.pdf")
    private val videoOn = mp4("가가 3.mp4")
    private val memoOn = txt("가가 4.txt")
    private val memoOff = txt("가가 5.txt")
    private val picOn = pdf("가가 6.pdf")
    private val picOff = pdf("가가 7.pdf")
    private val entries = listOf(brokenOn, brokenOff, videoOn, memoOn, memoOff, picOn, picOff)

    private val page: ByteArray by lazy {
        val surface = org.jetbrains.skia.Surface.makeRasterN32Premul(64, 64)
        surface.canvas.clear(0xFFFFFFFF.toInt())
        surface.makeImageSnapshot().encodeToData(EncodedImageFormat.PNG)!!.bytes
    }

    /** 줄 이름 → 그 줄 제목 글자색 점 중 가장 왼쪽 x(px). */
    private fun headlineStarts(): Map<String, Int> {
        val list = mutableStateOf<LazyListState?>(null)
        var textColor = 0
        val s = DirState("server", "맥미니", "/tmp", "/", "/").also { s ->
            s.entries = entries
            s.total = entries.size
            // 그림 못 받음(서버가 못 만듦) → 아이콘
            s.thumbs[brokenOn.path] = null
            s.thumbs[brokenOff.path] = null
            s.thumbs[videoOn.path] = null
            s.thumbs[picOn.path] = page
            s.thumbs[picOff.path] = page
            s.selected.addAll(listOf(brokenOn.path, videoOn.path, memoOn.path, picOn.path))
        }
        val scene = ImageComposeScene(w * d.toInt(), h * d.toInt(), Density(d)) {
            MoonletTheme(ThemeMode.LIGHT, 1f) {
                Surface(Modifier.fillMaxSize(), color = MoonletTheme.colors.bg) {
                    textColor = MoonletTheme.colors.text.toArgb()
                    val ls = rememberLazyListState().also { list.value = it }
                    // 앱처럼 목록 순서를 고정(정렬 없이 entries 순서)
                    Box(Modifier.fillMaxSize().padding(horizontal = ScreenSide)) {
                        FolderBody(s, ls, entries, false, FileViewPrefs(PropertiesSettings(Properties())),
                            { _, _, _ -> }, {}, {}, null, {}, {}, {}, {}, {}, {})
                    }
                }
            }
        }
        try {
            scene.render(0)
            scene.render(16_000_000L)
            val bmp = Bitmap.makeFromImage(scene.render(1_000_000_000L))
            val info = list.value!!.layoutInfo
            val byKey = entries.associateBy { it.path }
            return info.visibleItemsInfo.mapNotNull { item ->
                val e = byKey[item.key] ?: return@mapNotNull null
                // 제목은 줄 위쪽 절반에 있다(아래 줄은 흐린 색이라 제목 색과 다르다)
                val top = item.offset
                val bottom = item.offset + item.size / 2
                var left = Int.MAX_VALUE
                for (y in top until bottom) for (x in 0 until bmp.width / 2) {
                    if (bmp.getColor(x, y) == textColor) { left = minOf(left, x); break }
                }
                assertTrue(left != Int.MAX_VALUE, "${e.name} 줄 제목을 못 찾음")
                e.name to left
            }.toMap()
        } finally {
            scene.close()
        }
    }

    @Test
    fun selectedRowHeadlineDoesNotShift() {
        val x = headlineStarts()
        fun same(a: FileEntry, b: FileEntry, why: String) {
            val xa = x.getValue(a.name)
            val xb = x.getValue(b.name)
            assertTrue(abs(xa - xb) <= 2, "$why: 고른 줄 ${xa / d}dp, 안 고른 줄 ${xb / d}dp — 같아야 함")
        }
        same(brokenOn, brokenOff, "그림 없는 PDF")
        same(brokenOn, memoOff, "그림 없는 PDF(고름) ↔ 메모")
        same(videoOn, memoOff, "그림 없는 동영상(고름) ↔ 메모")
        same(memoOn, memoOff, "메모")
        same(picOn, picOff, "그림 있는 PDF")
        // 그림 있는 줄은 앞 칸이 40dp라 아이콘 줄보다 16dp 오른쪽
        val gap = (x.getValue(picOff.name) - x.getValue(memoOff.name)) / d
        assertTrue(abs(gap - 16f) <= 1f, "그림 줄과 아이콘 줄 차이 ${gap}dp — 16dp여야 함")
    }
}
