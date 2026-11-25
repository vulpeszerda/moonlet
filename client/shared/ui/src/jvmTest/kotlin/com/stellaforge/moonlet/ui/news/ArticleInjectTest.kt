package com.stellaforge.moonlet.ui.news

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue

/** 원문 자리 번역(LEADER-1101, UX-321): 세 모습 고르기 · 저절로 읽기 화면 · 옮겨 간 수 · 잰 값 검사. */
class ArticleInjectTest {
    private val pairs = listOf(KoPair("1a", "번역한 문단입니다", false))

    private fun info(original: String? = "https://www.cnbc.com/a", pairs: List<KoPair> = this.pairs) = ArticleInfo(
        id = 1, domain = "cnbc.com", title = "제목", originalTitle = "Title", url = if (original != null) "https://m.example/ko?t=x" else "https://yna.co.kr/x",
        source = null, summary = null, questions = emptyList(), nova = false, target = null, session = null, originalUrl = original, pairs = pairs)

    private object Handle : WebHandle {
        var loaded: String? = null
        override fun load(url: String) { loaded = url }
        override fun back() { loaded = "back" }
        override fun eval(script: String, result: (String?) -> Unit) = result(null)
    }

    private fun report(seen: Int, cover: Int = 0) = InjectReport(100, seen, cover, 0, 1)

    @Test
    fun looksAndLabels() {
        val s = ArticleState()
        val a = info()
        assertEquals(ArticleLook.Inject, s.look(a, injects = true))
        assertEquals(ArticleLook.Reader, s.look(a, injects = false), "못 끼우는 기기")
        assertEquals(ArticleLook.Reader, s.look(info(pairs = emptyList()), injects = true), "짝이 없는 옛 번역")
        assertEquals(ArticleLook.Original, s.look(info(original = null), injects = true), "국내 기사·번역 없음")
        assertEquals(listOf("Claude 번역", "Claude 번역 · 읽기 화면", "원문 (영어)"), ArticleLook.entries.map { lookLabel(a, it) })
        assertNull(lookLabel(info(original = null), ArticleLook.Original))
    }

    @Test
    fun menuRows() {
        val a = info()
        assertEquals(listOf(ArticleLook.Reader, ArticleLook.Original), menuLooks(a, ArticleLook.Inject, true, away = false))
        assertEquals(listOf(ArticleLook.Inject, ArticleLook.Original), menuLooks(a, ArticleLook.Reader, true, away = false))
        assertEquals(listOf(ArticleLook.Inject, ArticleLook.Reader), menuLooks(a, ArticleLook.Original, true, away = false))
        assertEquals(listOf(ArticleLook.Original), menuLooks(info(pairs = emptyList()), ArticleLook.Reader, true, away = false))
        assertTrue(menuLooks(info(original = null), ArticleLook.Original, true, away = false).isEmpty())
        assertTrue(menuLooks(a, ArticleLook.Inject, true, away = true).isEmpty(), "링크로 옮겨 간 페이지")
    }

    @Test
    fun failedFillFallsBackUnlessReadingOrChosen() {
        fun judged(seen: Int, cover: Int = 0, scroll: Boolean = false, choose: Boolean = false): Pair<Boolean, ArticleLook> {
            val s = ArticleState()
            val a = info()
            if (choose) s.choose(ArticleLook.Inject)
            val p = s.pageFor(a, s.look(a, true), dark = false)
            p.attach(Handle)
            p.started(a.originalUrl!!)
            p.finished()
            if (scroll) p.moved(40f)
            p.take(report(seen, cover))
            return s.judge(p, s.look(a, true)) to s.look(a, true)
        }
        assertEquals(false to ArticleLook.Inject, judged(80))
        assertEquals(false to ArticleLook.Reader, judged(79), "80%보다 적으면 읽기 화면")
        assertEquals(false to ArticleLook.Reader, judged(100, cover = 1), "동의 창이 덮음")
        assertEquals(false to ArticleLook.Reader, judged(100, cover = 2), "스크롤을 막음")
        assertEquals(true to ArticleLook.Inject, judged(10, scroll = true), "이미 읽고 있으면 알리기만")
        assertEquals(false to ArticleLook.Inject, judged(10, choose = true), "사람이 고른 모습은 그대로")
    }

    @Test
    fun movingAwayAndBack() {
        val p = ArticlePage("https://a.example/1")
        p.attach(Handle)
        p.started("https://a.example/1")
        p.started("https://www.a.example/1") // 준비되기 전 다시 보내기(리다이렉트)는 옮겨 간 것이 아니다
        assertEquals(0, p.depth)
        p.finished()
        p.started("https://www.a.example/1?again") // 준비된 뒤라도 사이트가 저절로 옮겨 보낸 것(bbc.co.uk → bbc.com)은 세지 않는다
        assertEquals(0, p.depth)
        p.finished()
        p.clicked()
        p.started("https://www.a.example/2")
        assertEquals(1, p.depth)
        assertFalse(p.ready)
        p.finished()
        assertTrue(p.open("https://b.example/x"))
        assertEquals("https://b.example/x", Handle.loaded)
        p.started("https://b.example/x")
        p.finished()
        assertEquals(2, p.depth)
        p.back()
        assertEquals("back", Handle.loaded)
        p.started("https://www.a.example/2")
        assertEquals(1, p.depth, "돌아온 것은 다시 세지 않는다")
        assertEquals("https://www.a.example/2", p.url)
        assertFalse(p.open("javascript:alert(1)") || p.open("moonlet://news") || p.open("/api/cc/file?x=1"), "웹 주소가 아니면 브라우저 쪽으로")
        p.detach(Handle)
        assertFalse(p.open("https://b.example/x"), "웹뷰가 없으면 열지 못한다")
        // 실패한 페이지
        p.attach(Handle)
        p.started("https://a.example/1")
        p.fail()
        p.finished()
        assertTrue(p.failed && p.ready)
    }

    @Test
    fun pageIsKeptUntilLookOrThemeChanges() {
        val s = ArticleState()
        val a = info()
        val p = s.pageFor(a, ArticleLook.Inject, dark = false)
        assertTrue(p === s.pageFor(a, ArticleLook.Inject, dark = true), "원문은 테마와 상관없다")
        val r = s.pageFor(a, ArticleLook.Reader, dark = true)
        assertEquals("https://m.example/ko?t=x&theme=dark", r.start)
        assertTrue(s.pageFor(a, ArticleLook.Original, dark = false) !== r)
    }

    @Test
    fun onlyBriefingLinksOpenInApp() {
        assertTrue(opensInApp("news", "https://e.org/x", web = true))
        assertFalse(opensInApp("admin.cc", "https://e.org/x", web = true))
        assertFalse(opensInApp("tf", "https://e.org/x", web = true))
        assertFalse(opensInApp("news", "https://e.org/x", web = false))
        assertFalse(opensInApp("news", "mailto:a@e.org", web = true))
        assertFalse(opensInApp("news", "/api/tf/attachment?x", web = true))
    }

    @Test
    fun reportTakesOnlySaneNumbers() {
        val r = assertNotNull(parseReport("""{"want":200,"seen":160,"cover":0,"y":12,"applies":3}"""))
        assertEquals(0.8f, r.ratio)
        assertFalse(r.failed)
        for (bad in listOf(null, "", "x", "[]", """{"want":200,"seen":300,"cover":0,"y":0,"applies":1}""", """{"want":200,"seen":10,"cover":9,"y":0,"applies":1}""",
            """{"want":"200","seen":10,"cover":0,"y":0,"applies":1}""", """{"want":200,"seen":-1,"cover":0,"y":0,"applies":1}""", """{"want":200,"seen":1,"cover":0,"y":0,"applies":999}"""))
            assertNull(parseReport(bad), bad)
        assertEquals("interactive" to "https://a/b", parseProbe("""["interactive","https://a/b"]"""))
        assertNull(parseProbe("{}"))
    }

    @Test
    fun scriptKeepsTextAsData() {
        val js = injectScript(listOf(KoPair("1a", "따옴표 \" 와 </script> 그리고   줄", true)))
        assertFalse("__PAIRS__" in js || "__MAX__" in js || " " in js)
        assertTrue("JSON.parse(\"" in js && ".textContent" !in js && "innerHTML" !in js)
        assertTrue(samePage("https://www.bbc.com/news/1?x", "https://www.bbc.co.uk/news/1") && samePage("https://m.cnbc.com/b", "https://www.cnbc.com/a"))
        assertFalse(samePage("https://consent.example/x", "https://news.example/a") || samePage("https://evil.example/", "https://news.example/") || samePage("about:blank", "https://news.example/a"))
        assertEquals(listOf("cnbc.com", "cnbc.com", "e.org", null, null), listOf("https://www.cnbc.com/a", "http://m.cnbc.com:80/a", "https://u@e.org?x", "file:///a", "data:x").map(::webHost))
    }
}
