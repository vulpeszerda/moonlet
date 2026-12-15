package com.stellaforge.moonlet.ui.files

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue

/** 파일 노바 쓰기(LEADER-1361 3번): 노바를 다녀와 폴더로 돌아오면 목록을 다시 읽는다 — 노바가 이름 바꾸기·옮기기·휴지통을 했을 수 있어서. */
class FilesNovaReloadTest {
    private class Counting : DirState("server", "맥미니", "/Users/s/Downloads", "/", "/") {
        var loads = 0
        override fun load() {
            loads++
            entries = emptyList()
        }
    }

    @Test
    fun reloadsOnlyAfterNovaWasOpened() {
        val dir = Counting()
        assertTrue(dir.loadIfStale())  // 처음 그릴 때
        assertFalse(dir.loadIfStale())  // 하위 폴더·미리보기에서 돌아올 때는 그대로(지금 동작)
        val pushed = mutableListOf<String>()
        FilesNova.open { route, params -> pushed += "$route ${params["target"]}" }("chat/new", mapOf("target" to "files:dir:server:/Users/s/Downloads"))
        assertEquals(listOf("chat/new files:dir:server:/Users/s/Downloads"), pushed)  // 노바는 그대로 열린다
        assertTrue(dir.loadIfStale())  // 노바를 다녀와 돌아오면 다시 읽는다
        assertFalse(dir.loadIfStale())
        assertEquals(2, dir.loads)
    }
}
