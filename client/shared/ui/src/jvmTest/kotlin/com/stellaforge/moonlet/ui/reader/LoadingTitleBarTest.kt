package com.stellaforge.moonlet.ui.reader

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.width
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.Alignment
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.input.pointer.PointerType
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.ui.common.LocalExtraInsets
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import org.jetbrains.skia.Bitmap
import org.jetbrains.skia.EncodedImageFormat
import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals

/** 책을 여는 중·열기 실패 화면과 데스크톱 제목 줄(issue #1197, UP-460): ←는 창 버튼 아래, 바탕은 창 위끝까지. */
@OptIn(ExperimentalComposeUiApi::class)
class LoadingTitleBarTest {
    private val errors = listOf(null, "묶음을 열 수 없어요")

    @Test
    fun backStartsBelowTheTitleBar() {
        for (error in errors) for (title in listOf(28, 32))
            assertEquals(title + 4, backTop(title, error, windowed = false), "제목 줄 $title, 오류 $error")
    }

    @Test
    fun phoneKeepsItsPlace() {
        for (error in errors) assertEquals(4, backTop(0, error, windowed = false), "오류 $error")
    }

    /** 소설 읽기 창: 전부터 있던 여백이 두 번 들어가지 않는다. */
    @Test
    fun novelWindowIsPaddedOnlyOnce() {
        for (error in errors) for (title in listOf(28, 32))
            assertEquals(title + 4, backTop(title, error, windowed = true), "제목 줄 $title, 오류 $error")
    }

    @Test
    fun backdropReachesTheTop() {
        for (mode in listOf(ThemeMode.LIGHT, ThemeMode.DARK)) for (error in errors) {
            var bg = Color.Unspecified
            val s = scene(W, H, 28, error, false, mode, onBg = { bg = it }) {}
            try {
                val image = Bitmap.makeFromImage(s.render(16_000_000L))
                for (y in 0 until 28) for (x in 0 until W) assertEquals(bg, Color(image.getColor(x, y)), "$mode $x,$y")
            } finally { s.close() }
        }
    }

    /** Mac 800dp 창(신호등 왼쪽 78dp). 회색 칸 = OS 버튼 자리. */
    @Test
    fun drawMacWindow() {
        val out = File(System.getenv("MOONLET_UI_SNAPSHOT_DIR") ?: return, "png").apply { mkdirs() }
        for (error in errors) for (mode in listOf(ThemeMode.LIGHT, ThemeMode.DARK)) {
            val name = "reader-${if (error == null) "loading" else "error"}-title-mac${if (mode == ThemeMode.DARK) ".dark" else ""}.desktop.png"
            val s = scene(800, 720, 28, error, false, mode, buttons = true) {}
            try {
                s.render(0)
                File(out, name).writeBytes(s.render(500_000_000L).encodeToData(EncodedImageFormat.PNG)!!.bytes)
            } finally { s.close() }
        }
    }

    // ---- 도구 ----

    /** 위에서부터 1dp씩 손가락으로 눌러 처음 닫히는 줄 = ← 누르는 칸의 위끝. */
    private fun backTop(title: Int, error: String?, windowed: Boolean): Int {
        var closed = false
        val s = scene(W, H, title, error, windowed) { closed = true }
        try {
            s.render(0)
            for (y in 0 until 100) {
                val t = (y + 1) * 1_000L
                val at = Offset(28f, y + 0.5f)
                s.sendPointerEvent(PointerEventType.Press, at, timeMillis = t, type = PointerType.Touch)
                s.render((t + 16) * 1_000_000L)
                s.sendPointerEvent(PointerEventType.Release, at, timeMillis = t + 60, type = PointerType.Touch)
                s.render((t + 80) * 1_000_000L)
                if (closed) return y
            }
            throw AssertionError("←를 못 눌렀다")
        } finally { s.close() }
    }

    private fun scene(
        w: Int, h: Int, title: Int, error: String?, windowed: Boolean, mode: ThemeMode = ThemeMode.LIGHT, buttons: Boolean = false,
        onBg: (Color) -> Unit = {}, onClose: () -> Unit,
    ) = ImageComposeScene(w, h, Density(1f)) {
        MoonletTheme(mode, 1f) {
            onBg(MoonletTheme.colors.bg)
            CompositionLocalProvider(LocalExtraInsets provides WindowInsets(top = title.dp), LocalDesktopViewer provides if (title > 0) DesktopViewer() else null) {
                Box(Modifier.fillMaxSize()) {
                    Loading("등대.zip", null, error, onRetry = {}, onClose = onClose, windowed = windowed)
                    if (buttons) Box(Modifier.align(Alignment.TopStart).width(78.dp).height(title.dp).background(Color.Gray))
                }
            }
        }
    }

    private companion object {
        const val W = 400
        const val H = 640
    }
}
