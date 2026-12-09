package com.stellaforge.moonlet.ui.files

import com.stellaforge.moonlet.core.files.FileTarget
import kotlin.test.Test
import kotlin.test.assertFalse
import kotlin.test.assertTrue

/**
 * '파일'·'서재' 첫 화면의 기기 상태 다시 보기(LEADER-1293) — 처음 연 순간 PC가 꺼져 있었으면
 * 그 "꺼져 있음"이 앱을 다시 켤 때까지 남았다. 다시 물어 준비 상태가 바뀌었을 때만 카드를 다시 만든다.
 */
class FilesTargetsRecheckTest {
    private val mini = FileTarget("server", "맥미니", "server", "macos", online = true, ready = true)
    // 운영 `GET /api/files/targets`의 Windows 데스크톱 모양(꺼짐 → 켜짐)
    private val pcOff = FileTarget("280458f4", "DESKTOP-P6RCEVE", "desktop", "windows", online = false, ready = false,
        reason = "offline", detail = "기기가 꺼져 있어요")
    private val pcOn = pcOff.copy(online = true, ready = true, reason = null, detail = null)

    @Test
    fun pcComingOnlineRebuildsCards() {
        assertTrue(targetsChanged(listOf(mini, pcOff), listOf(mini, pcOn)))
        assertTrue(targetsChanged(listOf(mini, pcOn), listOf(mini, pcOff)))
    }

    @Test
    fun sameStateKeepsCards() {
        // 같은 상태면 기기에 폴더를 다시 묻지 않는다(15초마다 카드 전체를 다시 만들지 않게)
        assertFalse(targetsChanged(listOf(mini, pcOn), listOf(mini, pcOn.copy(name = "DESKTOP-P6RCEVE"))))
    }

    @Test
    fun allowSwitchAndNewDeviceCount() {
        assertTrue(targetsChanged(listOf(mini, pcOn), listOf(mini, pcOn.copy(ready = false, reason = "disabled"))))
        assertTrue(targetsChanged(listOf(mini), listOf(mini, pcOn)))
        // 첫 조회가 실패해 아직 목록이 없으면 다시 만든다
        assertTrue(targetsChanged(null, listOf(mini)))
    }
}
