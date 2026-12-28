package com.stellaforge.moonlet.ui.reader

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.width
import androidx.compose.material3.Surface
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.InternalComposeUiApi
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.input.key.Key
import androidx.compose.ui.input.key.KeyEvent
import androidx.compose.ui.input.key.KeyEventType
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import com.russhwolf.settings.PropertiesSettings
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.ui.common.LocalExtraInsets
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import org.jetbrains.skia.Bitmap
import org.jetbrains.skia.EncodedImageFormat
import org.jetbrains.skia.Image
import java.io.File
import java.util.Properties
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull
import kotlin.test.assertTrue

/** 서재 글 뷰어와 데스크톱 제목 줄(issue #1194, UP-457): 글은 창 버튼 아래에서 시작하고, 창 버튼 색은 창 위끝의 실제 바탕을 따른다. */
@OptIn(ExperimentalComposeUiApi::class, InternalComposeUiApi::class)
class TextReaderTitleBarTest {
    private val text = (1..200).joinToString("\n") { "$it 번째 줄. 등대의 불이 꺼지자 바다는 조용해졌다. 노인은 성냥을 찾아 주머니를 더듬었다." }

    @Test
    fun textStartsBelowTheTitleBarButThePaperReachesTheTop() {
        for (scroll in listOf(false, true)) {
            val prefs = prefs("paper", scroll)
            val paper = prefs.colors(dark = false).second
            val phone = firstInk(shot(W, H, 0, prefs), paper)
            for (title in listOf(28, 32)) {
                val image = shot(W, H, title, prefs)
                assertEquals(paper, Color(Bitmap.makeFromImage(image).getColor(1, 1)), "바탕은 창 위끝까지")
                val first = firstInk(image, paper)
                assertTrue(first > title, "scroll=$scroll 첫 줄 $first > 제목 줄 $title")
                assertEquals(phone + title, first, "scroll=$scroll 0dp(휴대폰) 자리에서 제목 줄만큼만 내려간다")
            }
        }
    }

    /** 제목 줄 32dp가 있는 창은 그만큼 낮은 창과 쪽이 똑같이 나뉘고 똑같이 그려진다 — 마지막 줄이 잘리거나 다음 쪽과 겹치지 않는다. */
    @Test
    fun pagesBreakExactlyLikeAWindowShorterByTheTitleBar() {
        val plain = pages(H, 0)
        val titled = pages(H + TITLE, TITLE)
        assertEquals(plain.map { it.first }, titled.map { it.first }, "쪽이 시작하는 자리")
        assertTrue(plain.map { it.first }.distinct().size == PAGES, "쪽이 실제로 넘어갔다")
        for ((a, b) in plain.zip(titled)) {
            val x = Bitmap.makeFromImage(a.second)
            val y = Bitmap.makeFromImage(b.second)
            for (row in 0 until H) for (col in 0 until W) assertEquals(x.getColor(col, row), y.getColor(col, row + TITLE), "쪽 ${a.first} $col,$row")
        }
    }

    /** 휴대폰 시스템 바(위·아래)와 가로 화면의 옆 자리(issue #1202): 바탕은 네 끝까지, 글·맨 아래 줄은 그만큼 작은 창과 똑같이 그 안쪽에. */
    @Test
    fun paperFillsTheSystemBarsAndTheTextStaysInside() {
        val (left, top, right, bottom) = listOf(40, 48, 20, 24)
        for (scroll in listOf(false, true)) {
            val prefs = prefs("paper", scroll)
            val paper = prefs.colors(dark = false).second
            val x = Bitmap.makeFromImage(shot(W, H, 0, prefs))
            val s = scene(W + left + right, H + top + bottom, 0, prefs, insets = WindowInsets(left.dp, top.dp, right.dp, bottom.dp))
            val y = Bitmap.makeFromImage(try { frames(s, 10); clock += 16_000_000L; s.render(clock) } finally { s.close() })
            for (row in 0 until y.height) for (col in 0 until y.width) {
                val inside = col - left in 0 until W && row - top in 0 until H
                assertEquals(if (inside) Color(x.getColor(col - left, row - top)) else paper, Color(y.getColor(col, row)), "scroll=$scroll $col,$row")
            }
        }
    }

    @Test
    fun windowButtonsFollowTheRealBackdrop() {
        // 읽는 중: 본문 바탕 · 앱 따라가기: 앱 테마
        for ((mode, theme, dark) in listOf(
            Triple(ThemeMode.LIGHT, "black", true), Triple(ThemeMode.DARK, "white", false),
            Triple(ThemeMode.LIGHT, TextPrefs.THEME_APP, false), Triple(ThemeMode.DARK, TextPrefs.THEME_APP, true),
        )) {
            val desktop = DesktopViewer()
            val s = scene(W, H, TITLE, prefs(theme), mode, desktop)
            try {
                frames(s, 10)
                assertEquals(dark, desktop.darkBackdrop, "$mode $theme")
                tap(s)
                assertEquals(mode == ThemeMode.DARK, desktop.darkBackdrop, "$mode $theme 막대를 연 동안은 앱 바탕")
                tap(s)
                assertEquals(dark, desktop.darkBackdrop, "$mode $theme 막대를 닫으면 다시 본문 바탕")
            } finally { s.close() }
        }
    }

    @Test
    fun windowButtonsFollowAColorChangeAndGoBackWhenClosed() {
        val desktop = DesktopViewer()
        val prefs = prefs("white")
        var open by mutableStateOf(true)
        val s = scene(W, H, TITLE, prefs, ThemeMode.LIGHT, desktop) { open }
        try {
            frames(s, 10)
            assertEquals(false, desktop.darkBackdrop)
            prefs.theme("black"); frames(s, 4)
            assertEquals(true, desktop.darkBackdrop, "색을 바꾸면 곧바로")
            open = false; frames(s, 4)
            assertNull(desktop.darkBackdrop, "닫으면 앱 테마로")
        } finally { s.close() }
    }

    /** 좁힌 창 두 벌: Windows 900dp(버튼 오른쪽 138dp)·Mac 800dp(신호등 왼쪽 78dp). 회색 칸 = OS 버튼 자리. */
    @Test
    fun drawNarrowDesktopWindows() {
        val out = File(System.getenv("MOONLET_UI_SNAPSHOT_DIR") ?: return, "png").apply { mkdirs() }
        for ((os, w, title) in listOf(Triple("windows", 900, 32), Triple("mac", 800, 28))) for (scroll in listOf(false, true))
            for (mode in listOf(ThemeMode.LIGHT, ThemeMode.DARK)) {
                val name = "reader-text-title-$os${if (scroll) "-scroll" else ""}${if (mode == ThemeMode.DARK) ".dark" else ""}.desktop.png"
                File(out, name).writeBytes(shot(w, 720, title, prefs(TextPrefs.THEME_APP, scroll), mode, buttons = os).encodeToData(EncodedImageFormat.PNG)!!.bytes)
            }
    }

    // ---- 도구 ----

    private var clock = 0L
    private fun prefs(theme: String, scroll: Boolean = false) = TextPrefs(PropertiesSettings(Properties())).also { it.theme(theme); it.scroll(scroll) }
    private fun frames(s: ImageComposeScene, n: Int) = repeat(n) { clock += 16_000_000L; s.render(clock) }

    private fun scene(
        w: Int, h: Int, title: Int, prefs: TextPrefs, mode: ThemeMode = ThemeMode.LIGHT, desktop: DesktopViewer = DesktopViewer(),
        buttons: String? = null, insets: WindowInsets = WindowInsets(top = title.dp), onRecord: (ReadingRecord) -> Unit = {}, open: () -> Boolean = { true },
    ) = ImageComposeScene(w, h, Density(1f)) {
        MoonletTheme(mode, 1f) {
            Surface(Modifier.fillMaxSize(), color = MoonletTheme.colors.bg) {
                CompositionLocalProvider(LocalExtraInsets provides insets,LocalDesktopViewer provides desktop) {
                    Box(Modifier.fillMaxSize()) {
                        if (open()) TextReader("등대.txt", text, ENC_UTF8, ENC_UTF8,
                            ReadingRecord("local", "이 PC", "/글/등대.txt", 1000, "등대.txt", KIND_TEXT, "/", pos = 0, total = text.length),
                            prefs, onRecord, {}, {}, {}, now = { 1_795_200_000_000L })
                        if (buttons != null) Box(Modifier.align(if (buttons == "mac") Alignment.TopStart else Alignment.TopEnd)
                            .width(if (buttons == "mac") 78.dp else 138.dp).height(title.dp).background(Color.Gray))
                    }
                }
            }
        }
    }

    private fun shot(w: Int, h: Int, title: Int, prefs: TextPrefs, mode: ThemeMode = ThemeMode.LIGHT, buttons: String? = null): Image {
        val s = scene(w, h, title, prefs, mode, buttons = buttons)
        return try { frames(s, 10); clock += 16_000_000L; s.render(clock) } finally { s.close() }
    }

    /** 바탕이 아닌 점이 처음 나오는 줄 = 첫 글줄의 위끝. */
    private fun firstInk(image: Image, paper: Color): Int {
        val b = Bitmap.makeFromImage(image)
        return (0 until image.height).first { y -> (0 until image.width).any { x -> Color(b.getColor(x, y)) != paper } }
    }

    /** 처음 [PAGES]쪽: (쪽이 시작하는 자리, 그림). */
    private fun pages(h: Int, title: Int): List<Pair<Int, Image>> {
        var pos = 0
        val s = scene(W, h, title, prefs("white"), onRecord = { pos = it.pos })
        return try {
            frames(s, 10)
            List(PAGES) { i ->
                if (i > 0) s.sendKeyEvent(KeyEvent(Key.DirectionRight, KeyEventType.KeyDown))
                // 자리는 멈춘 뒤 0.4초(실제 시간)에 남는다
                frames(s, 4); Thread.sleep(600); frames(s, 4)
                clock += 16_000_000L
                pos to s.render(clock)
            }
        } finally { s.close() }
    }

    /** 가운데 누르기 = 막대 열고 닫기. */
    private fun tap(s: ImageComposeScene) {
        val at = Offset(W / 2f, H / 2f)
        val t = clock / 1_000_000
        s.sendPointerEvent(PointerEventType.Move, at, timeMillis = t)
        s.sendPointerEvent(PointerEventType.Press, at, timeMillis = t + 5)
        frames(s, 1)
        s.sendPointerEvent(PointerEventType.Release, at, timeMillis = t + 40)
        frames(s, 40)
    }

    private companion object {
        const val W = 600
        const val H = 640
        const val TITLE = 32
        const val PAGES = 4
    }
}
