package com.stellaforge.moonlet.ui.news

import androidx.compose.runtime.Stable
import androidx.compose.runtime.compositionLocalOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.core.ui.LayoutStore

/*
 * 데스크톱 기사 화면의 칸(집주인 지시 LEADER-1101, UX-321 2절, 결정 UP-338 A): 피드(왼쪽 칸) · 기사 · 노바.
 * 처음은 피드 접힘 · 기사 · 노바 360dp. 자리가 모자라면 피드, 노바 순으로 저절로 접고(기억에 쓰지 않는다) 넓어지면 되돌린다.
 * 다른 메뉴의 왼쪽 칸 접기(leftCollapsed)는 쓰지도 바꾸지도 않는다 — 기사에서 나가면 사람이 두던 그대로다(LEADER-691).
 */

/** 기사의 최소 폭(시안 480 → 440: 창 1440에서 세 칸이 들게). */
internal val ARTICLE_MIN = 440.dp

/** 노바 칸의 최소 폭. 기본은 [NOVA_PANEL]. */
internal val NOVA_MIN = 300.dp

/** 두 칸 사이 선(PaneStrip). */
private val LINE = 1.dp

/** 칸이 설 모습: 피드를 폈나 · 노바를 옆에 두나(폭) · 노바가 옆에 들 자리가 있나(없으면 [노바]가 기사 자리를 덮는다). */
internal data class ArticlePlan(val feed: Boolean, val nova: Dp?)

@Stable
internal class ArticleLayout(private val store: LayoutStore) {
    var feedOpen by mutableStateOf(store.articleFeedOpen)
        private set
    var novaOpen by mutableStateOf(store.articleNovaOpen)
        private set
    var novaWidth by mutableStateOf(store.articleNovaWidth?.dp ?: NOVA_PANEL)
        private set

    /** 자리가 모자란데 사람이 피드를 폈다 — 피드 대신 노바를 접는다. */
    private var feedFirst by mutableStateOf(false)

    /** 이 기사에 노바 칸이 있나(노바를 못 여는 사람이면 거짓). */
    var novaAllowed by mutableStateOf(true)

    fun plan(total: Dp, list: Dp): ArticlePlan {
        val wantNova = novaOpen && novaAllowed
        val rest = total - list - LINE
        val both = rest - NOVA_MIN >= ARTICLE_MIN
        val feed = feedOpen && rest >= ARTICLE_MIN && (!wantNova || both || feedFirst)
        val room = if (feed) rest else total
        return ArticlePlan(feed, sideNova(room))
    }

    /** 기사와 노바가 함께 쓸 [room] 안에서 노바가 옆에 설 폭. 접었거나 자리가 모자라면 null. */
    fun sideNova(room: Dp): Dp? = novaWidth.coerceAtMost(room - ARTICLE_MIN).takeIf { novaOpen && novaAllowed && room - NOVA_MIN >= ARTICLE_MIN }

    /** 창에 기사와 노바가 나란히 들 자리가 있나(피드를 접으면). */
    fun novaFits(total: Dp): Boolean = total - NOVA_MIN >= ARTICLE_MIN

    fun openFeed() {
        feedOpen = true
        feedFirst = true
        store.articleFeedOpen = true
    }

    fun foldFeed() {
        feedOpen = false
        feedFirst = false
        store.articleFeedOpen = false
    }

    /** [노바]: 옆 칸을 접고 편다. 펼 때 자리가 모자라면 피드가 저절로 접힌다. */
    fun toggleNova(shown: Boolean) {
        novaOpen = !shown
        if (novaOpen) feedFirst = false
        store.articleNovaOpen = novaOpen
    }

    /** 경계를 끈다: 300dp부터 기사 440dp가 남는 데까지([room] = 기사 + 노바). */
    fun resizeNova(width: Dp, room: Dp) {
        novaWidth = width.coerceIn(NOVA_MIN, maxOf(NOVA_MIN, room - ARTICLE_MIN))
    }

    fun resized() {
        store.articleNovaWidth = novaWidth.value
    }
}

/** 화면 틀(ServerScreen)이 기사 화면에 내려 주는 칸 상태. 폰 틀이면 null. */
internal val LocalArticleLayout = staticCompositionLocalOf<ArticleLayout?> { null }

/** 두 칸을 더한 본문 자리의 폭. */
internal val LocalArticleArea = compositionLocalOf { 0.dp }
