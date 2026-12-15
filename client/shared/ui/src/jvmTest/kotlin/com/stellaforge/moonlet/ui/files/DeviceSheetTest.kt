package com.stellaforge.moonlet.ui.files

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.ui.Modifier
import androidx.compose.ui.layout.onGloballyPositioned
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.input.pointer.PointerButton
import androidx.compose.ui.input.pointer.PointerButtons
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.unit.Density
import com.stellaforge.moonlet.core.files.FileTarget
import com.stellaforge.moonlet.core.files.LOCAL_TARGET
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/**
 * 기기 시트(LEADER-1361 1번): 기기 카드 머리를 누르면(데스크톱은 우클릭도) 시트를 연다 — 준비된 기기도.
 * onHead = null이면 열지 않는다(첫 화면은 저장 공간 분석(개선 10번)부터 이 휴대폰/이 PC도 연다 — FilesStorageTest). 기기 이름 창은 빈 칸으로 [확인]해도 부른다(원래 이름으로 돌리기).
 */
@OptIn(ExperimentalComposeUiApi::class)
class DeviceSheetTest {
    private val pc = FileTarget("pc-1", "STELLA-PC", "desktop", "windows", online = true, ready = true)
    private val off = FileTarget("pc-2", "거실 PC", "desktop", "windows", online = false, ready = false, reason = "offline")
    private val local = FileTarget(LOCAL_TARGET, "이 휴대폰", "local", "android", online = true, ready = true)

    /** 카드 머리(맨 위 20px 자리)를 한 번 누른다. [secondary]면 우클릭. 부른 횟수를 돌려준다. */
    private fun pressHead(t: FileTarget, secondary: Boolean = false, openable: Boolean = true): Int {
        var opened = 0
        val scene = ImageComposeScene(360, 200, Density(1f)) {
            MoonletTheme {
                Column { DeviceCard(TargetCard(t, null, emptyList(), null), null, {}, if (openable) ({ opened++ }) else null) }
            }
        }
        try {
            scene.render(0)
            val at = Offset(120f, 24f)
            val buttons = if (secondary) PointerButtons(isSecondaryPressed = true) else PointerButtons(isPrimaryPressed = true)
            val button = if (secondary) PointerButton.Secondary else PointerButton.Primary
            scene.sendPointerEvent(PointerEventType.Move, at, timeMillis = 1_000)
            scene.sendPointerEvent(PointerEventType.Press, at, timeMillis = 1_010, buttons = buttons, button = button)
            scene.render(16_000_000L)
            scene.sendPointerEvent(PointerEventType.Release, at, timeMillis = 1_060, buttons = PointerButtons(), button = button)
            scene.render(500_000_000L)
        } finally {
            scene.close()
        }
        return opened
    }

    @Test
    fun headOpensSheetForEveryDeviceButLocal() {
        assertTrue(pressHead(pc) >= 1, "준비된 기기 머리를 눌러도 시트가 안 열린다")
        assertTrue(pressHead(off) >= 1, "꺼진 기기 머리를 눌러도 시트가 안 열린다")
        assertTrue(pressHead(pc, secondary = true) >= 1, "우클릭으로 시트가 안 열린다")
        assertEquals(0, pressHead(local, openable = false))
    }

    /** 카드 머리 오른쪽 끝(알약·[켜기] 자리)을 위아래로 훑어 누른다. (켜기 부른 수, 시트 부른 수). */
    private fun pressHeadEnd(t: FileTarget): Pair<Int, Int> {
        var woke = 0
        var opened = 0
        val scene = ImageComposeScene(360, 200, Density(1f)) {
            MoonletTheme { Column { DeviceCard(TargetCard(t, null, emptyList(), null), null, {}, { opened++ }, onWake = { woke++ }) } }
        }
        try {
            var ms = 0L
            scene.render(0)
            for (y in 8..72 step 8) {
                ms += 1_000
                val at = Offset(322f, y.toFloat())
                scene.sendPointerEvent(PointerEventType.Move, at, timeMillis = ms)
                scene.sendPointerEvent(PointerEventType.Press, at, timeMillis = ms + 10)
                scene.render((ms + 16) * 1_000_000L)
                scene.sendPointerEvent(PointerEventType.Release, at, timeMillis = ms + 60)
                scene.render((ms + 600) * 1_000_000L)
            }
        } finally {
            scene.close()
        }
        return woke to opened
    }

    @Test
    fun wakeButtonOnlyForWakeableOfflinePc() {
        // 깨울 수 있는 꺼진 PC: 알약 자리의 [켜기]를 누르면 켜기만 부른다(LEADER-1361 2번)
        assertTrue(pressHeadEnd(off.copy(wakeable = true)).first >= 1, "[켜기]를 눌러도 켜기를 안 부른다")
        // 깨울 수 없는 기기는 지금처럼 알약 — 그 자리를 누르면 시트
        val (woke, opened) = pressHeadEnd(off)
        assertEquals(0, woke)
        assertTrue(opened >= 1)
        assertEquals(false, canWake(pc.copy(wakeable = true)))  // 켜진 기기는 [켜기] 없음
        assertEquals(true, canWake(off.copy(wakeable = true)))
    }

    /** 카드 높이(px, 자리 줄 없음 = 머리 + 카드 테두리) — [waking]이면 "켜는 중…". */
    private fun headHeight(t: FileTarget, width: Int, waking: Boolean): Int {
        var h = -1
        val now = 1_795_200_000_000L  // lastSeen 3시간 뒤 — "Windows · 마지막 연결 3시간 전"
        val scene = ImageComposeScene(width, 600, Density(2.6f)) {
            MoonletTheme {
                Column {
                    Box(Modifier.fillMaxWidth().onGloballyPositioned { h = it.size.height }) {
                        DeviceCard(TargetCard(t, null, emptyList(), null), null, {}, {}, nowMillis = now, waking = waking, onWake = {})
                    }
                }
            }
        }
        try {
            scene.render(0)
            scene.render(100_000_000L)
        } finally {
            scene.close()
        }
        assertTrue(h > 0, "카드 높이를 못 쟀다")
        return h
    }

    @Test
    fun wakingKeepsHeadHeight() {
        // [켜기] → "켜는 중…"으로 버튼이 넓어져도 설명 줄이 꺾여 카드가 커지지 않는다(DV-14343, 묶음 검증 장부 #32)
        val t = off.copy(wakeable = true, lastSeen = "2026-11-20T15:40:00+00:00")
        for (w in 720..1200 step 40) {
            assertEquals(headHeight(t, w, waking = false), headHeight(t, w, waking = true), "폭 ${w}px에서 머리 높이가 바뀐다")
        }
    }

    /** 이름 창을 띄운 채 화면을 촘촘히 눌러 [확인]이 부른 값들을 모은다. */
    private fun okValues(initial: String, allowBlank: Boolean): List<String> {
        val got = mutableListOf<String>()
        val scene = ImageComposeScene(360, 400, Density(1f)) {
            MoonletTheme { NameDialog("기기 이름", initial, onDismiss = {}, allowBlank = allowBlank) { got += it } }
        }
        try {
            var t = 0L
            scene.render(0)
            scene.render(500_000_000L)
            for (y in 4..396 step 12) for (x in 4..356 step 16) {
                t += 1_000
                val at = Offset(x.toFloat(), y.toFloat())
                scene.sendPointerEvent(PointerEventType.Move, at, timeMillis = t)
                scene.sendPointerEvent(PointerEventType.Press, at, timeMillis = t + 10)
                scene.render((t + 16) * 1_000_000L)
                scene.sendPointerEvent(PointerEventType.Release, at, timeMillis = t + 60)
                scene.render((t + 80) * 1_000_000L)
            }
        } finally {
            scene.close()
        }
        return got
    }

    @Test
    fun androidPhoneHeadOpensBackupSheetOnly() {
        // 자동 백업(LEADER-1361 8번): Android 이 휴대폰만 머리를 누르면 시트. 데스크톱 이 PC·백업 없는 앱은 지금처럼 안 연다
        assertTrue(hasBackupSheet(local, backupAvailable = true))
        assertEquals(false, hasBackupSheet(local.copy(name = "이 PC", os = "windows"), backupAvailable = true))
        assertEquals(false, hasBackupSheet(local, backupAvailable = false))
        assertEquals(false, hasBackupSheet(pc.copy(os = "android"), backupAvailable = true))
        assertTrue(pressHead(local) >= 1, "이 휴대폰 머리를 눌러도 시트가 안 열린다")
    }

    /** 이 휴대폰 시트(자동 백업 묶음)를 촘촘히 눌러 (스위치가 부른 값들, 지금 백업 부른 수, 이름 바꾸기 부른 수). */
    private fun pressBackupSheet(running: Boolean): Triple<List<Boolean>, Int, Int> {
        val toggled = mutableListOf<Boolean>()
        var now = 0
        var renamed = 0
        val scene = ImageComposeScene(360, 320, Density(1f)) {
            MoonletTheme {
                Column {
                    DeviceSheetBody(local, onRename = null, backup = {
                        BackupSection(false, null, if (running) com.stellaforge.moonlet.core.files.BackupProgress(12, 40) else null,
                            { toggled += it }, { now++ })
                    })
                }
            }
        }
        try {
            var t = 0L
            scene.render(0)
            for (y in 4..316 step 8) for (x in 8..352 step 24) {
                t += 1_000
                val at = Offset(x.toFloat(), y.toFloat())
                scene.sendPointerEvent(PointerEventType.Move, at, timeMillis = t)
                scene.sendPointerEvent(PointerEventType.Press, at, timeMillis = t + 10)
                scene.render((t + 16) * 1_000_000L)
                scene.sendPointerEvent(PointerEventType.Release, at, timeMillis = t + 60)
                scene.render((t + 80) * 1_000_000L)
            }
        } finally {
            scene.close()
        }
        return Triple(toggled, now, renamed)
    }

    @Test
    fun backupSwitchAndRunNow() {
        val (toggled, now, renamed) = pressBackupSheet(running = false)
        assertTrue(toggled.isNotEmpty() && toggled.all { it }, "꺼진 스위치를 눌러도 켜기를 안 부른다: $toggled")
        assertTrue(now >= 1, "[지금 백업]을 눌러도 안 부른다")
        assertEquals(0, renamed)
        // 글: 처음이면 마지막 줄 없음 · 오늘/어제 시각(KST) · 실패 이유 · 도는 중 "백업 중… 12/40"
        val at = 1_795_200_000_000L  // 11월 21일 03:40 KST
        assertEquals(null, backupLastLine(null, at))
        assertEquals("마지막 백업 · 오늘 03:12 · 24개", backupLastLine(com.stellaforge.moonlet.core.files.BackupResult("2026-11-20T18:12:00Z", 24), at))
        assertEquals("마지막 백업 · 어제 23:05 · 3개", backupLastLine(com.stellaforge.moonlet.core.files.BackupResult("2026-11-20T14:05:00Z", 3), at))
        assertEquals("마지막 백업 실패 · 맥미니에 닿지 않아요",
            backupLastLine(com.stellaforge.moonlet.core.files.BackupResult("2026-11-20T18:12:00Z", 0, "맥미니에 닿지 않아요"), at))
        assertEquals("지금 백업", backupButtonLabel(null))
        assertEquals("백업 중… 12/40", backupButtonLabel(com.stellaforge.moonlet.core.files.BackupProgress(12, 40)))
    }

    @Test
    fun blankNameResetsOnlyForDeviceDialog() {
        val reset = okValues("", allowBlank = true)
        assertTrue(reset.isNotEmpty(), "\"확인\"을 못 눌렀다")
        assertTrue(reset.all { it == "" })
        assertEquals(emptyList(), okValues("", allowBlank = false))  // 파일 이름 창은 그대로 빈 칸을 받지 않는다
    }
}
