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

    /** 데스크톱 기사 화면의 칸(LEADER-1101): 피드를 폈나(처음은 접힘) · 노바를 폈나(처음은 폄) · 노바 칸 폭(dp, 바꾸기 전이면 null). */
    var articleFeedOpen: Boolean
        get() = runCatching { settings.getBoolean(ARTICLE_FEED, false) }.getOrDefault(false)
        set(value) {
            runCatching { settings.putBoolean(ARTICLE_FEED, value) }
        }
    var articleNovaOpen: Boolean
        get() = runCatching { settings.getBoolean(ARTICLE_NOVA, true) }.getOrDefault(true)
        set(value) {
            runCatching { settings.putBoolean(ARTICLE_NOVA, value) }
        }
    var articleNovaWidth: Float?
        get() = runCatching { settings.getFloatOrNull(ARTICLE_NOVA_WIDTH) }.getOrNull()
        set(value) {
            runCatching { if (value == null) settings.remove(ARTICLE_NOVA_WIDTH) else settings.putFloat(ARTICLE_NOVA_WIDTH, value) }
        }

    /** 데스크톱 읽기 창의 마지막 크기·위치·최대화(LEADER-1518). 꼴은 데스크톱 앱이 정한다. 띄운 적이 없으면 null. */
    var readerWindow: String?
        get() = runCatching { settings.getStringOrNull(READER_WINDOW) }.getOrNull()
        set(value) {
            runCatching { if (value == null) settings.remove(READER_WINDOW) else settings.putString(READER_WINDOW, value) }
        }

    private companion object {
        const val READER_WINDOW = "moonlet.layout.readerWindow"
        const val SIDEBAR = "moonlet.layout.sidebarCollapsed"
        const val LIST_PANE = "moonlet.layout.listPaneWidth"
        const val ARTICLE_FEED = "moonlet.layout.articleFeedOpen"
        const val ARTICLE_NOVA = "moonlet.layout.articleNovaOpen"
        const val ARTICLE_NOVA_WIDTH = "moonlet.layout.articleNovaWidth"
    }
}
