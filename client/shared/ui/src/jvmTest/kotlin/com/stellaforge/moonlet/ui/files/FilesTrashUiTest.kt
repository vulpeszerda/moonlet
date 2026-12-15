package com.stellaforge.moonlet.ui.files

import androidx.compose.foundation.layout.Column
import androidx.compose.material3.SnackbarDuration
import androidx.compose.material3.SnackbarHostState
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.input.pointer.PointerButton
import androidx.compose.ui.input.pointer.PointerButtons
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.unit.Density
import com.stellaforge.moonlet.core.files.FileTarget
import com.stellaforge.moonlet.core.files.TrashEntry
import com.stellaforge.moonlet.core.network.ApiException
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/** 휴지통·되돌리기(LEADER-1361 9번, UX-434 #9, UP-416 = C): 글 · 스낵바 [되돌리기] · 카드 "휴지통" 줄 · [되살리기] 누르기. */
@OptIn(ExperimentalComposeUiApi::class)
class FilesTrashUiTest {
    private val now = 1_795_200_000_000L  // 2026-11-20T18:40:00Z

    @Test
    fun messages() {
        assertEquals("휴지통으로 옮겼어요", trashedMessage(1))
        assertEquals("3개를 휴지통으로 옮겼어요", trashedMessage(3))
        assertEquals("노바가 14개를 바꿨어요", novaChangedMessage(14))
        assertEquals("문서/가족으로 되살렸어요", restoredMessage("/Users/stella/문서/가족/a.txt"))
        assertEquals("stella\\Documents로 되살렸어요", restoredMessage("C:\\Users\\stella\\Documents\\a.txt"))  // 경로 끝은 즐겨찾기 줄과 같은 꼴(pathTail)
        val e = TrashEntry(1, "server", "setup.exe", "/Users/stella/Downloads/setup.exe", "nova", "2026-11-17T18:40:00Z")
        assertEquals("stella/Downloads · 3일 전 · 노바", trashSupporting(e, now))
        assertEquals("stella/Downloads · 2시간 전", trashSupporting(e.copy(by = "owner", trashedAt = "2026-11-20T16:40:00Z"), now))
    }

    @Test
    fun undoActionRunsUndoThenReloads() = runBlocking {
        val snackbar = SnackbarHostState()
        val did = mutableListOf<String>()
        val job = launch { showUndo(snackbar, UndoNotice(trashedMessage(2)) { did += "undo" }) { did += "reload" } }
        while (snackbar.currentSnackbarData == null) delay(5)
        val data = snackbar.currentSnackbarData!!
        assertEquals(Triple("2개를 휴지통으로 옮겼어요", "되돌리기", SnackbarDuration.Short),
            Triple(data.visuals.message, data.visuals.actionLabel, data.visuals.duration))
        data.performAction()
        job.join()
        assertEquals(listOf("undo", "reload"), did)

        // 되돌리기가 실패하면 그 이유를 스낵바로(목록은 그래도 다시 읽는다)
        val failed = launch { showUndo(snackbar, UndoNotice("이름을 바꿨어요") { throw ApiException(409, "같은 이름이 이미 있어요", "exists") }) { did += "reload2" } }
        while (snackbar.currentSnackbarData == null) delay(5)
        snackbar.currentSnackbarData!!.performAction()
        while (snackbar.currentSnackbarData?.visuals?.message != "같은 이름이 이미 있어요") delay(5)
        snackbar.currentSnackbarData!!.dismiss()
        failed.join()
        assertEquals("reload2", did.last())
    }

    private fun click(scene: ImageComposeScene, at: Offset) {
        scene.sendPointerEvent(PointerEventType.Move, at, timeMillis = 1_000)
        scene.sendPointerEvent(PointerEventType.Press, at, timeMillis = 1_010, buttons = PointerButtons(isPrimaryPressed = true), button = PointerButton.Primary)
        scene.render(16_000_000L)
        scene.sendPointerEvent(PointerEventType.Release, at, timeMillis = 1_060, buttons = PointerButtons(), button = PointerButton.Primary)
        scene.render(500_000_000L)
    }

    @Test
    fun deviceCardTrashRowOnlyWhenSomethingIsThereAndOpensTrash() {
        val t = FileTarget("server", "맥미니", "server", "macos", online = true, ready = true)
        var opened = 0
        for (count in listOf(0, 3)) {
            val scene = ImageComposeScene(360, 200, Density(1f)) {
                MoonletTheme { Column { DeviceCard(TargetCard(t, null, emptyList(), null), null, {}, null, nowMillis = now, trash = count, onTrash = { opened++ }) } }
            }
            try {
                scene.render(0)
                click(scene, Offset(150f, 90f))  // 머리 아래 첫 줄 = "휴지통"
            } finally {
                scene.close()
            }
        }
        assertEquals(1, opened)  // 0개일 때는 줄이 없다
    }

    @Test
    fun restoreButtonRestoresThatRow() {
        val rows = listOf(
            TrashEntry(7, "server", "a.txt", "/Users/stella/Documents/a.txt", "owner", "2026-11-20T18:00:00Z"),
            TrashEntry(8, "server", "b.txt", "/Users/stella/Documents/b.txt", "owner", "2026-11-20T17:00:00Z"),
        )
        val restored = mutableListOf<Long>()
        val scene = ImageComposeScene(360, 400, Density(1f)) {
            MoonletTheme { TrashBody(rows, emptySet(), { restored += it.id }, nowMillis = now) }
        }
        try {
            scene.render(0)
            click(scene, Offset(300f, 68f))  // 첫 줄 끝 [되살리기]
        } finally {
            scene.close()
        }
        assertEquals(listOf(7L), restored)
        assertTrue(TRASH_NOTE.startsWith("Moonlet에서 지운 것만"))
    }
}
