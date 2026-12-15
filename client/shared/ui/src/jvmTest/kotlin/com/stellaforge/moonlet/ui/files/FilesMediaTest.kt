package com.stellaforge.moonlet.ui.files

import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.unit.Density
import com.stellaforge.moonlet.core.files.FileEntry
import com.stellaforge.moonlet.core.files.LOCAL_TARGET
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue

/**
 * 파일 미리보기 PDF·동영상(LEADER-1361 6번, UX-434 — 결정 UP-413 C): 어떤 파일이 그림을 부르나, 큰 그림을 누르면 앱 안 보기로 가나,
 * 버튼 이름, 큰 동영상 물음 문구, PDF 지금 쪽.
 */
@OptIn(ExperimentalComposeUiApi::class)
class FilesMediaTest {
    private val pdf = FileEntry("보고서.pdf", "/Users/stella/Documents/보고서.pdf", "file", size = 1_258_291, mime = "application/pdf")
    private val video = FileEntry("여행.MOV", "/Users/stella/Movies/여행.MOV", "file", size = 1_288_490_189)
    private val photo = FileEntry("a.jpg", "/a.jpg", "file", mime = "image/jpeg")
    private val zip = FileEntry("a.zip", "/a.zip", "file")

    @Test
    fun picturesAndInAppKinds() {
        assertTrue(pdf.isPdf && pdf.hasPicture && !pdf.isVideo)
        assertTrue(video.isVideo && video.hasPicture, "대문자 확장자도 동영상")
        assertTrue(photo.hasPicture && !zip.hasPicture)
        // PDF는 서버 쪽 그림이라 늘, 동영상은 재생기가 있을 때만(iOS·웹은 [받아서 열기]만), 이 기기 파일은 앱 안 보기 없음
        assertTrue(opensInApp(pdf, "server", hasPlayer = false))
        assertTrue(opensInApp(video, "pc-1", hasPlayer = true))
        assertFalse(opensInApp(video, "server", hasPlayer = false))
        assertFalse(opensInApp(pdf, LOCAL_TARGET, hasPlayer = true))
        assertFalse(opensInApp(photo, "server", hasPlayer = true))
    }

    @Test
    fun bigVideoQuestionAndCurrentPage() {
        assertEquals("큰 동영상이에요(1.2GB). 데이터로 재생할까요?", bigVideoQuestion(video.size))
        assertTrue(video.size > ASK_VIDEO_BYTES && pdf.size < ASK_VIDEO_BYTES)
        assertEquals(1, currentPage(0, 0, 500))
        assertEquals(3, currentPage(2, 100, 500))  // 3쪽이 위에 조금 걸침
        assertEquals(4, currentPage(2, 300, 500))  // 3쪽이 반 넘게 지나감
    }

    /** 미리보기 그림 자리(그림이 아직 없으면 아이콘 자리 160dp)를 한 번 누른다. 부른 횟수와 그린 글자를 돌려준다. */
    private fun tapPicture(e: FileEntry, inApp: Boolean): Int {
        var opened = 0
        val scene = ImageComposeScene(360, 600, Density(1f)) {
            MoonletTheme { PreviewBody(e, "server", "맥미니", null, null, inApp, onOpen = { opened++ }, onDownload = {}) }
        }
        try {
            scene.render(0)
            val at = Offset(180f, 80f)
            scene.sendPointerEvent(PointerEventType.Move, at, timeMillis = 1_000)
            scene.sendPointerEvent(PointerEventType.Press, at, timeMillis = 1_010)
            scene.render(16_000_000L)
            scene.sendPointerEvent(PointerEventType.Release, at, timeMillis = 1_060)
            scene.render(500_000_000L)
        } finally {
            scene.close()
        }
        return opened
    }

    @Test
    fun tappingPictureOpensInAppOnlyWhenItCan() {
        assertEquals(1, tapPicture(pdf, inApp = true), "PDF 그림을 눌러도 쪽 보기로 안 간다")
        assertEquals(1, tapPicture(video, inApp = true), "그림 없는 동영상(PC — 장면 그림 없음)도 눌러 재생")
        assertEquals(0, tapPicture(video, inApp = false), "재생기가 없는 플랫폼은 누를 것이 없다")
    }
}
