package com.stellaforge.moonlet.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.material3.Icon
import androidx.compose.material3.Surface
import androidx.compose.runtime.Composable
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.ui.components.FileTile
import com.stellaforge.moonlet.ui.components.RoundCheck
import com.stellaforge.moonlet.ui.components.Segmented
import com.stellaforge.moonlet.ui.sdui.AttachmentRow
import com.stellaforge.moonlet.ui.sdui.ComposerFile
import com.stellaforge.moonlet.ui.shell.SidebarItem
import com.stellaforge.moonlet.ui.theme.MoonletIcons
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.core.settings.ThemeMode
import org.jetbrains.skia.Bitmap
import org.jetbrains.skia.EncodedImageFormat
import org.jetbrains.skia.Image
import java.io.File
import kotlin.test.Test
import kotlin.test.assertTrue

/**
 * 둥근 면을 누르거나(폰) 마우스를 올리면(데스크톱) 리플·hover 면이 그 모양 안에서만 보인다(moonlet #813).
 * 손대기 전 그림과 누른(또는 올린) 그림의 다른 곳을 모아 그 둘레 네모를 잡고, 네모의 네 모서리 점이 바뀌었는지 본다.
 * 둥글게 잘렸으면 모서리 점은 모양 밖이라 그대로고, 네모로 퍼지면 모서리까지 칠해진다.
 * 그림은 build/ripple-press/<테마>-<이름>-<idle|press|hover>.png (전·후 비교용).
 */
@OptIn(ExperimentalComposeUiApi::class)
class RipplePressSnapshotTest {
    private val out = File("build/ripple-press").apply { mkdirs() }
    private val density = 2f
    private var clock = 0L

    private class Case(val name: String, val at: Offset, val content: @Composable () -> Unit)

    // 자리는 dp(밀도 곱하기 전). 각 면은 (16, 16)dp에서 시작한다
    private val cases = listOf(
        Case("1-sidebar-item", Offset(120f, 38f)) {
            Box(Modifier.background(MoonletTheme.colors.nav).padding(16.dp).width(240.dp)) {
                SidebarItem("홈", selected = false, count = 0, tone = "accent", mark = false) {}
            }
        },
        Case("3-segmented", Offset(60f, 40f)) {
            Box(Modifier.padding(16.dp)) {
                Segmented(listOf("a" to "하루", "b" to "주", "c" to "달"), "b", {}, Modifier.width(240.dp))
            }
        },
        Case("6-attachment-remove", Offset(16f + 188f, 16f + 12f)) {
            Box(Modifier.padding(16.dp)) {
                AttachmentRow(listOf(ComposerFile("k", "가족-여행-일정표-최종-수정본-2026-정말-최종-마지막.pdf", "application/pdf")), {})
            }
        },
        Case("8-file-tile", Offset(68f, 70f)) {
            Box(Modifier.padding(16.dp)) {
                FileTile("여행 사진 모음.zip", selected = false, onClick = {}, onLongClick = {}) {
                    Icon(MoonletIcons.File, contentDescription = null)
                }
            }
        },
        Case("10-round-check", Offset(40f, 40f)) {
            Box(Modifier.padding(16.dp)) { RoundCheck(false, {}) }
        },
    )

    @Test
    fun pressRippleStaysInsideRoundShape() {
        val bad = mutableListOf<String>()
        for (mode in listOf(ThemeMode.LIGHT, ThemeMode.DARK)) for (c in cases) {
            val name = "${mode.name.lowercase()}-${c.name}"
            bad += check(name, mode, c, hoverOnly = false)
        }
        assertTrue(bad.isEmpty(), "리플이 둥근 모서리 밖까지 칠해짐: $bad")
    }

    @Test
    fun desktopHoverStaysInsideRoundShape() {
        val bad = mutableListOf<String>()
        for (mode in listOf(ThemeMode.LIGHT, ThemeMode.DARK)) for (c in cases.filter { it.name.startsWith("1-") || it.name.startsWith("3-") }) {
            bad += check("${mode.name.lowercase()}-${c.name}", mode, c, hoverOnly = true)
        }
        assertTrue(bad.isEmpty(), "hover 면이 둥근 모서리 밖까지 칠해짐: $bad")
    }

    /** 문제가 있으면 "이름: 이유" 하나, 없으면 빈 목록. */
    private fun check(name: String, mode: ThemeMode, c: Case, hoverOnly: Boolean): List<String> {
        val s = ImageComposeScene(320 * density.toInt(), 160 * density.toInt(), Density(density)) {
            // 앱 화면처럼 Surface 안에 — 리플 색(LocalContentColor)이 테마 글자색이 되게
            MoonletTheme(mode) { Surface(Modifier.fillMaxSize()) { Box { c.content() } } }  // Box: Surface가 자식을 꽉 늘리지 않게
        }
        try {
            frames(s, 3)
            val idle = s.render(clock)
            save(idle, "$name-idle")
            val at = Offset(c.at.x * density, c.at.y * density)
            s.sendPointerEvent(PointerEventType.Move, at)
            if (!hoverOnly) s.sendPointerEvent(PointerEventType.Press, at)
            frames(s, 20) // 약 320ms — 리플이 다 퍼지고, 길게 누르기(400ms)는 아직
            val shot = s.render(clock)
            val kind = if (hoverOnly) "hover" else "press"
            save(shot, "$name-$kind")
            if (!hoverOnly) s.sendPointerEvent(PointerEventType.Release, at)
            return cornerLeak(name, idle, shot)
        } finally {
            s.close()
        }
    }

    private fun cornerLeak(name: String, a: Image, b: Image): List<String> {
        val ba = Bitmap.makeFromImage(a)
        val bb = Bitmap.makeFromImage(b)
        var x0 = Int.MAX_VALUE; var y0 = Int.MAX_VALUE; var x1 = -1; var y1 = -1
        for (y in 0 until ba.height) for (x in 0 until ba.width) {
            if (differs(ba.getColor(x, y), bb.getColor(x, y))) {
                if (x < x0) x0 = x; if (y < y0) y0 = y; if (x > x1) x1 = x; if (y > y1) y1 = y
            }
        }
        if (x1 < 0) return listOf("$name: 누른 표시가 안 보임")
        val corners = listOf(x0 to y0, x1 to y0, x0 to y1, x1 to y1)
        val leaked = corners.filter { (x, y) -> differs(ba.getColor(x, y), bb.getColor(x, y)) }
        println("ripple $name: 바뀐 둘레 ($x0,$y0)-($x1,$y1) px, 모서리 점 바뀜 ${leaked.size}/4")
        return if (leaked.isEmpty()) emptyList() else listOf("$name: 모서리 점 ${leaked.size}/4 바뀜")
    }

    private fun differs(p: Int, q: Int): Boolean =
        (0..24 step 8).any { sh -> kotlin.math.abs(((p shr sh) and 0xFF) - ((q shr sh) and 0xFF)) > 0 }  // 어두운 면 위 어두운 리플은 1~2만 달라 0보다 크면 바뀐 것으로

    private fun frames(s: ImageComposeScene, n: Int) = repeat(n) { clock += 16_000_000L; s.render(clock) }

    private fun save(img: Image, name: String) {
        img.encodeToData(EncodedImageFormat.PNG)?.let { File(out, "$name.png").writeBytes(it.bytes) }
    }
}
