package com.stellaforge.moonlet.core.ui

import com.russhwolf.settings.Settings

/**
 * 넓은 창 화면 틀의 사람이 고른 모양(집주인 지시 LEADER-692): 사이드바를 아이콘 줄로 접었는지, 두 칸의 왼쪽 칸 폭.
 * 기기마다 두고 서버에는 올리지 않는다. 기기 저장소 문제로 화면이 깨지지 않게 실패는 "기억 없음"으로 친다.
 */
class LayoutStore(private val settings: Settings = Settings()) {
    var sidebarCollapsed: Boolean
        get() = runCatching { settings.getBoolean(SIDEBAR, false) }.getOrDefault(false)
        set(value) {
            runCatching { settings.putBoolean(SIDEBAR, value) }
        }

    /** 두 칸의 왼쪽 칸 폭(dp). 사람이 경계를 끌어 바꾸기 전이면 null. */
    var listPaneWidth: Float?
        get() = runCatching { settings.getFloatOrNull(LIST_PANE) }.getOrNull()
        set(value) {
            runCatching { if (value == null) settings.remove(LIST_PANE) else settings.putFloat(LIST_PANE, value) }
        }

    private companion object {
        const val SIDEBAR = "moonlet.layout.sidebarCollapsed"
        const val LIST_PANE = "moonlet.layout.listPaneWidth"
    }
}
