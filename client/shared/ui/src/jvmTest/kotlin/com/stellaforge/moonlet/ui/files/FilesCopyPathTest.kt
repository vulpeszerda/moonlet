package com.stellaforge.moonlet.ui.files

import androidx.compose.ui.platform.ClipboardManager
import androidx.compose.ui.text.AnnotatedString
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull

/**
 * 파일 화면 [경로 복사](집주인 지시 LEADER-1016): 그 기기의 절대 경로를 그대로 복사한다.
 * 여러 개면 고른 순서대로 줄바꿈으로 잇고, 알림 글은 1개 "경로를 복사했어요" · N개 "경로 N개를 복사했어요".
 */
class FilesCopyPathTest {
    private class FakeClipboard : ClipboardManager {
        var text: String? = null
        override fun getText(): AnnotatedString? = text?.let(::AnnotatedString)
        override fun setText(annotatedString: AnnotatedString) { text = annotatedString.text }
    }

    @Test
    fun copiesOneAbsolutePath() {
        val cb = FakeClipboard()
        assertEquals("경로를 복사했어요", copyPathsTo(cb, listOf("/Users/stella/workspace/foo.kt")))
        assertEquals("/Users/stella/workspace/foo.kt", cb.text)
        // Windows 경로도 그대로(기기 이름·상대 경로로 바꾸지 않음)
        assertEquals("경로를 복사했어요", copyPathsTo(cb, listOf("C:\\Users\\stella\\foo.txt")))
        assertEquals("C:\\Users\\stella\\foo.txt", cb.text)
    }

    @Test
    fun joinsSeveralInPickedOrder() {
        val cb = FakeClipboard()
        val picked = listOf("/Users/stella/Downloads/메모.txt", "/Users/stella/Downloads/사진")
        assertEquals("경로 2개를 복사했어요", copyPathsTo(cb, picked))
        assertEquals("/Users/stella/Downloads/메모.txt\n/Users/stella/Downloads/사진", cb.text)
    }

    @Test
    fun nothingPickedDoesNothing() {
        val cb = FakeClipboard().also { it.text = "그대로" }
        assertNull(copyPathsTo(cb, emptyList()))
        assertEquals("그대로", cb.text)
    }
}
