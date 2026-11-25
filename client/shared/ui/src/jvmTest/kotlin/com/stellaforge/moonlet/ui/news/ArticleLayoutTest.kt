package com.stellaforge.moonlet.ui.news

import androidx.compose.ui.unit.dp
import com.russhwolf.settings.PropertiesSettings
import com.stellaforge.moonlet.core.ui.LayoutStore
import com.stellaforge.moonlet.ui.sdui.LIST_PANE
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNull
import kotlin.test.assertTrue

/** 데스크톱 기사 화면의 칸(LEADER-1101, UX-321 2절, UP-338 A): 처음 배치 · 저절로 접기 · 기억 · 웹뷰 값 검사. */
class ArticleLayoutTest {
    private fun memory() = PropertiesSettings(java.util.Properties())
    private fun layout(settings: PropertiesSettings = memory()) = ArticleLayout(LayoutStore(settings))

    @Test
    fun startsWithArticleAndNovaAndFoldedFeed() {
        val l = layout()
        // 창 1440 − 사이드바 260 = 1180 → 기사 820 · 노바 360
        assertEquals(ArticlePlan(feed = false, nova = 360.dp), l.plan(1180.dp, LIST_PANE))
        assertEquals(ArticlePlan(feed = false, nova = 360.dp), l.plan(1800.dp, LIST_PANE))
        assertEquals(360.dp, l.plan(840.dp, LIST_PANE).nova, "840 − 360 = 기사 480")
        assertEquals(360.dp, l.sideNova(820.dp), "오른쪽 칸이 820이어도 나란히")
        assertNull(l.sideNova(739.dp), "440 + 300이 안 되면 나란히 못 선다")
        assertFalse(l.novaFits(739.dp))
    }

    @Test
    fun threePanesAndAutoFold() {
        val l = layout()
        l.openFeed()
        // 1180 − 360 − 1 = 819 → 노바 360, 기사 459(≥ 440): 세 칸
        assertEquals(ArticlePlan(feed = true, nova = 360.dp), l.plan(1180.dp, LIST_PANE))
        // 1100: 739 → 사람이 피드를 폈으니 노바를 접는다
        assertEquals(ArticlePlan(feed = true, nova = null), l.plan(1100.dp, LIST_PANE))
        // 다시 넓어지면 되돌아온다(저절로 접은 것은 기억에 쓰지 않았다)
        assertEquals(ArticlePlan(feed = true, nova = 360.dp), l.plan(1800.dp, LIST_PANE))
        // [노바]를 펴면 이번엔 피드가 저절로 접힌다
        l.toggleNova(shown = false)
        assertEquals(ArticlePlan(feed = false, nova = 360.dp), l.plan(1100.dp, LIST_PANE))
        assertEquals(ArticlePlan(feed = true, nova = 360.dp), l.plan(1800.dp, LIST_PANE))
        // 피드조차 못 들면 기사만
        assertEquals(ArticlePlan(feed = false, nova = null), l.plan(700.dp, LIST_PANE))
        // 노바를 접었으면 피드와 기사
        l.toggleNova(shown = true)
        assertEquals(ArticlePlan(feed = true, nova = null), l.plan(840.dp, LIST_PANE))
    }

    @Test
    fun feedStaysFoldedUntilOpenedAndNovaPeopleOnly() {
        val l = layout()
        l.novaAllowed = false
        assertEquals(ArticlePlan(feed = false, nova = null), l.plan(1180.dp, LIST_PANE), "노바를 못 여는 사람은 기사만")
        l.openFeed()
        assertTrue(l.plan(840.dp, LIST_PANE).feed)
    }

    @Test
    fun remembersOnThisDevice() {
        val s = memory()
        layout(s).apply {
            openFeed()
            resizeNova(500.dp, 1180.dp)
            resized()
            toggleNova(shown = true)
        }
        val again = layout(s)
        assertTrue(again.feedOpen)
        assertFalse(again.novaOpen)
        assertEquals(500.dp, again.novaWidth)
        again.foldFeed()
        assertFalse(layout(s).feedOpen)
        // 폭: 300부터 기사 440이 남는 데까지
        again.resizeNova(100.dp, 1180.dp)
        assertEquals(NOVA_MIN, again.novaWidth)
        again.resizeNova(2000.dp, 1180.dp)
        assertEquals(740.dp, again.novaWidth)
        // 기억한 폭이 좁은 창에서 넘치면 줄여 보이고, 기억은 그대로
        again.toggleNova(shown = false)
        assertEquals(400.dp, again.sideNova(840.dp))
        assertEquals(740.dp, again.novaWidth)
    }

    @Test
    fun tellsHowANewDocumentCame() {
        fun doc(origin: Double, entries: Int, active: Boolean = false, returned: Boolean = false) =
            Seen("complete", "https://a.example/$origin", origin, 0, 200, active, entries, returned)
        val t = Trail()
        val a = doc(1.0, 1)
        assertEquals(Trail.Move.Same, t.next(null, a, appBack = false, appOpen = false))
        // 사이트가 저절로 옮긴 것(bbc.co.uk → bbc.com)은 기록 수가 그대로라 옮겨 간 것이 아니다 — 늦게 옮겨도
        val b = doc(2.0, 1)
        assertEquals(Trail.Move.Same, t.next(a, b, appBack = false, appOpen = false))
        // 링크를 누르면 기록이 는다
        val c = doc(3.0, 2)
        assertEquals(Trail.Move.Forward, t.next(b, c, appBack = false, appOpen = false))
        // 노바 링크
        val d = doc(4.0, 3)
        assertEquals(Trail.Move.Forward, t.next(c, d, appBack = false, appOpen = true))
        assertEquals(2, t.depth)
        // 앱의 ←: 앞 문서가 되살아나거나(같은 시작 시각) 다시 열린다
        assertEquals(Trail.Move.Back, t.next(d, c, appBack = true, appOpen = false))
        assertEquals(Trail.Move.Back, t.next(c, doc(9.0, 3, returned = true), appBack = false, appOpen = false), "마우스 뒤로")
        assertEquals(0, t.depth)
        // 뒤로 간 뒤 다른 링크: 기록 수는 그대로여도 사람이 눌렀다
        assertEquals(Trail.Move.Forward, t.next(doc(9.0, 3, active = true), doc(10.0, 2), appBack = false, appOpen = false))
    }

    @Test
    fun webViewValuesAreChecked() {
        assertTrue(mayNavigate("https://a.example/x") && mayNavigate("about:blank"))
        assertFalse(mayNavigate("file:///etc/passwd") || mayNavigate("moonlet://tf") || mayNavigate("javascript:1") || mayNavigate("data:text/html,x"))
        assertTrue(isFileUrl("https://a.example/f/report.PDF?x=1") && isFileUrl("https://a.example/a.zip#k"))
        assertFalse(isFileUrl("https://a.example/2026/11/story.html") || isFileUrl("https://a.example/") || isFileUrl("https://a.example/v1.5/post"))
        val s = parseSeen("""["complete","https://a.example/x",1764100000000.5,120,200,true,3,false]""")!!
        assertEquals(listOf("complete", "https://a.example/x", 120, 200, true, 3, false), listOf(s.ready, s.url, s.y, s.status, s.active, s.entries, s.returned))
        assertNull(parseSeen("{}"))
        assertNull(parseSeen(null))
        assertEquals("[\"a\"]", unwrap("\"[\\\"a\\\"]\""))
        assertNull(unwrap("null"))
        assertNull(platformArticleWeb, "앱(Main)이 저장 폴더를 정하기 전에는 웹뷰를 쓰지 않는다")
    }
}
