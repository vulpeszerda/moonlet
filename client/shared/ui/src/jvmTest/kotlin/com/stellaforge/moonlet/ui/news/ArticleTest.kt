package com.stellaforge.moonlet.ui.news

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.ui.draw.clip
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.luminance
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.stellaforge.moonlet.core.chat.ChatList
import com.stellaforge.moonlet.core.chat.ChatNew
import com.stellaforge.moonlet.core.chat.ChatRepository
import com.stellaforge.moonlet.core.chat.ChatView
import com.stellaforge.moonlet.core.chat.OpResult
import com.stellaforge.moonlet.core.chat.RepoGit
import com.stellaforge.moonlet.core.chat.StartRequest
import com.stellaforge.moonlet.core.griffin.GriffinState
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.ui.chat.ChatSession
import com.stellaforge.moonlet.ui.chat.ChatSessionScreen
import com.stellaforge.moonlet.ui.common.LocalBottomBarInset
import com.stellaforge.moonlet.ui.common.LocalTopBar
import com.stellaforge.moonlet.ui.common.MoonletTopBar
import com.stellaforge.moonlet.ui.common.TopBarState
import com.stellaforge.moonlet.ui.components.MoonletChip
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.emptyFlow
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonObject
import org.jetbrains.skia.EncodedImageFormat
import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNull
import kotlin.test.assertTrue

/**
 * 브리핑 기사 상세(집주인 지시 LEADER-987 ②, UX-273 안 A — UP-287) · 공용 칩 촘촘하게(UP-288 칩 A).
 * 폰: 접힘(알약 + 그 위 추천 칩) → 칩을 누르면 그 질문 · 시트 반 높이 → 전체(앱 바 바로 아래) → 접으면 "이어 가기 · N".
 * 넓은 화면은 웹뷰 + 오른쪽 노바 패널, 데스크톱·웹(웹뷰 없음)은 머리 카드 + 패널.
 * 그림은 build/news/, MOONLET_UI_SNAPSHOT_DIR이 있으면 <dir>/png/news-article-*.png에도(scripts/ui-snapshot.sh).
 */
@OptIn(ExperimentalComposeUiApi::class, ExperimentalLayoutApi::class)
class ArticleTest {
    private val json = Json { ignoreUnknownKeys = true }
    private fun res(name: String) = javaClass.getResource("/griffin/$name")!!.readText()
    private val novaView = json.decodeFromString(ChatView.serializer(), res("nova-session.json"))
    private val outs = listOfNotNull(File("build/news"), System.getenv("MOONLET_UI_SNAPSHOT_DIR")?.let { File(it, "png") })
        .onEach { it.mkdirs() }

    private val info = ArticleInfo(
        id = 12, domain = "cnbc.com", title = "미 연준 금리 동결, 내년 두 번 인하 신호",
        originalTitle = "Fed holds rates steady, signals two cuts in 2027", url = "https://www.cnbc.com/2026/11/22/fed.html",
        source = "CNBC", summary = "연준이 기준금리를 그대로 두고 내년 두 번 인하를 시사했다. 시장은 달러 약세로 반응했다.",
        questions = listOf("한국 금리엔 어떤 영향?", "왜 지금 동결했나", "환율은?"), nova = true, target = "news.article:12:u1", session = null,
    )

    /** 웹뷰 대신 그리는 가짜 기사 페이지(시안처럼 회색 줄) — 스크롤 알림은 시험이 직접 부른다. */
    private object FakeWeb : ArticleWeb {
        override val injects = true

        /** 마지막으로 연 주소(⋮로 모습을 바꾸는 시험). */
        var opened: String? = null

        @Composable
        override fun Content(page: ArticlePage, onScroll: (Float) -> Unit, onDownload: (String) -> Unit, modifier: Modifier) {
            opened = page.start
            androidx.compose.runtime.LaunchedEffect(page) { page.finished() }
            Column(modifier.background(MoonletTheme.colors.surface).padding(16.dp)) {
                Text("Fed holds rates steady, signals two cuts in 2027", fontSize = 22.sp, fontWeight = FontWeight.Bold, color = MoonletTheme.colors.text)
                Box(Modifier.padding(vertical = 12.dp).fillMaxWidth().height(180.dp).clip(RoundedCornerShape(4.dp)).background(MoonletTheme.colors.track))
                repeat(14) { Box(Modifier.padding(vertical = 5.dp).fillMaxWidth(if (it % 4 == 3) 0.6f else 1f).height(8.dp).background(MoonletTheme.colors.line)) }
            }
        }
    }

    private class Repo(val view: ChatView) : ChatRepository {
        override suspend fun view(sid: Int, pages: Int, since: Int?): ChatView = view
        override suspend fun op(sid: Int, name: String, args: JsonObject) = OpResult()
        override suspend fun list(params: Map<String, String>, q: String): ChatList = error("없음")
        override suspend fun newSession(params: Map<String, String>): ChatNew = error("없음")
        override suspend fun state() = GriffinState()
        override suspend fun repoGit(rid: String): RepoGit = error("없음")
        override suspend fun start(request: StartRequest): Int = 41
    }

    /** 시험용 상태: 보낸 질문을 적고, [count]로 주고받은 수를 정한다. */
    private class TestState(count: Int = 0) : ArticleState() {
        var count by mutableStateOf(count)
        val sentQuestions = mutableListOf<String>()
        override val asked: Int get() = count
        override fun ask(question: String) {
            sentQuestions += question
            super.ask(question)
        }
    }

    private inner class Scene(w: Int, h: Int, wide: Boolean = false, content: @Composable () -> Unit) : AutoCloseable {
        private var t = 0L
        val bar = TopBarState()
        val scene = ImageComposeScene(w * D, h * D, Density(D.toFloat())) {
            MoonletTheme(ThemeMode.LIGHT, 1f) {
                CompositionLocalProvider(LocalBottomBarInset provides 0.dp) {
                    Surface(Modifier.fillMaxSize(), color = MoonletTheme.colors.bg) {
                        if (wide) content()
                        else Box(Modifier.fillMaxSize()) {
                            CompositionLocalProvider(LocalTopBar provides bar, com.stellaforge.moonlet.ui.common.LocalTopBarInset provides { BAR.dp }) { content() }
                            MoonletTopBar(bar)
                        }
                    }
                }
            }
        }

        init { frames() }

        fun frames(n: Int = 40) = repeat(n) { scene.render(t); t += 16_000_000L }
        fun save(name: String) = scene.render(t).encodeToData(EncodedImageFormat.PNG)!!.bytes.let { b -> outs.forEach { File(it, "$name.png").writeBytes(b) } }

        /** 그 자리(dp)가 어두운가(알약 = 먹색 면). */
        fun dark(xDp: Float, yDp: Float): Boolean =
            androidx.compose.ui.graphics.Color(org.jetbrains.skia.Bitmap.makeFromImage(scene.render(t)).getColor((xDp * D).toInt(), (yDp * D).toInt())).luminance() < 0.3f

        fun tap(xDp: Float, yDp: Float) {
            val at = Offset(xDp * D, yDp * D)
            scene.sendPointerEvent(PointerEventType.Move, at)
            scene.sendPointerEvent(PointerEventType.Press, at)
            frames(3)
            scene.sendPointerEvent(PointerEventType.Release, at)
            frames(30)
        }

        override fun close() = scene.close()
    }

    private fun session() = ChatSession(Repo(novaView), novaView.id, CoroutineScope(Dispatchers.Unconfined)).also { runBlocking { it.load() } }

    @Composable
    private fun Frame(state: ArticleState, web: ArticleWeb?, chat: ChatSession?, opened: MutableList<String> = mutableListOf()) {
        ArticleFrame(state, web, onBack = {}, onClose = null, openOriginal = { opened += it }, conversation = { header ->
            if (chat != null) ChatSessionScreen(chat, emptyFlow(), remember { LazyListState() }, "", onBack = null, onOpen = { _, _ -> },
                onOpenUrl = {}, onLeave = {}, live = false, header = header)
        }, sharer = null)
    }

    @Test
    fun parsesServerValues() {
        val effects = listOf(Json.parseToJsonElement(
            """{"type":"article","id":12,"domain":"cnbc.com","title":"제목","original_title":"Title","url":"https://www.cnbc.com/a",
               "source":"CNBC","summary":"요약","questions":["가","나",""],"nova":true,"target":"news.article:12:u1","session":77}""").jsonObject)
        val a = parseArticle(listOf(JsonObject(emptyMap())) + effects)!!
        assertEquals(listOf(12, 77), listOf(a.id, a.session))
        assertEquals(listOf("cnbc.com", "Title", "https://www.cnbc.com/a"), listOf(a.domain, a.originalTitle, a.url))
        assertEquals(listOf("가", "나"), a.questions)
        assertTrue(a.nova)
        val kr = parseArticle(listOf(Json.parseToJsonElement("""{"type":"article","id":3,"url":"https://yna.co.kr/x","nova":false}""").jsonObject))!!
        assertNull(kr.originalTitle)
        assertNull(kr.session)
        assertFalse(kr.nova)
        assertNull(parseArticle(emptyList()))
        assertNull(a.originalUrl, "original_url이 없는 옛 서버 응답")
        // 해외 기사 번역본(LEADER-1033): url = 서버 번역 읽기 화면(상대 주소 → 공개 서버 주소로), original_url = 원문
        val ko = parseArticle(listOf(Json.parseToJsonElement(
            """{"type":"article","id":12,"url":"/api/news/article/5/ko?t=abc","original_url":"https://www.cnbc.com/a","nova":false}""").jsonObject),
            "https://moonlet.example/")!!
        assertEquals("https://moonlet.example/api/news/article/5/ko?t=abc", ko.url)
        assertEquals("https://www.cnbc.com/a", ko.originalUrl)
        assertEquals(listOf("https://www.cnbc.com/a", "https://www.cnbc.com/a", ko.url),
            listOf(ArticleLook.Inject, ArticleLook.Original, ArticleLook.Reader).map { lookUrl(ko, it) })
        assertEquals(kr.url, lookUrl(kr, ArticleLook.Original), "원문 주소가 없으면 늘 url")
        assertTrue(ko.pairs.isEmpty(), "짝이 없는 옛 번역")
        // 노바 대화 속 링크(u): id가 없다 · 짝은 글이 빈 것·꼴이 틀린 것을 버린다
        val link = parseArticle(listOf(Json.parseToJsonElement(
            """{"type":"article","domain":"e.org","title":"e.org","url":"https://e.org/x","nova":false,"target":null,
               "segments":[{"h":"1a","ko":"가"},{"h":"2b","ko":"나","head":true},{"h":"","ko":"다"},{"h":"3c"},"x"]}""").jsonObject))!!
        assertNull(link.id)
        assertEquals(listOf("1a" to false, "2b" to true), link.pairs.map { it.h to it.head })
        assertEquals("https://moonlet.example/api/news/article/5/ko?t=abc&theme=dark", withTheme(ko.url, dark = true))
        assertEquals("https://x.test/ko?theme=light", withTheme("https://x.test/ko", dark = false))
    }

    private val translated = ArticleInfo(
        id = 12, domain = "cnbc.com", title = info.title, originalTitle = info.originalTitle,
        url = "https://moonlet.example/api/news/article/5/ko?t=abc", source = "CNBC", summary = info.summary,
        questions = info.questions, nova = true, target = info.target, session = null, originalUrl = info.url,
    )

    @Test
    fun moreMenuSwitchesTranslationAndOriginal() {
        // UX-298 그림 3: 앱 바 [공유][⋮] — ⋮ 시트 "원문 보기 (영어)"로 웹뷰가 원문, 다시 "번역본 보기"로 번역본
        val state = TestState().also { it.info = translated }
        Scene(W, PHONE_H) { Frame(state, FakeWeb, null) }.use { s ->
            assertEquals("${translated.url}&theme=light", FakeWeb.opened, "처음엔 번역본(앱 테마로)")
            s.tap(W - 24f, BAR / 2f)  // 앱 바 맨 오른쪽 ⋮
            assertTrue(state.menuOpen, "⋮을 누르면 시트")
            s.frames(30)
            s.save("news-article-menu")
            state.menuOpen = false
            state.choose(ArticleLook.Original)  // 시트 "원문 보기 (영어)"가 하는 일
            s.frames(10)
            assertEquals(info.url, FakeWeb.opened, "원문으로 바뀐다")
            state.choose(ArticleLook.Reader)
            s.frames(10)
            assertEquals("${translated.url}&theme=light", FakeWeb.opened)
        }
        // 국내 기사(번역본 없음)도 ⋮ — 시트엔 "브라우저로 열기"만
        val kr = TestState().also { it.info = ArticleInfo(3, "yna.co.kr", "국내 기사", null, "https://yna.co.kr/x", "연합", null, emptyList(), false, null, null) }
        Scene(W, PHONE_H) { Frame(kr, FakeWeb, null) }.use { s ->
            assertEquals("https://yna.co.kr/x", FakeWeb.opened)
            s.tap(W - 24f, BAR / 2f)
            assertTrue(kr.menuOpen)
            s.frames(30)
            s.save("news-article-menu-domestic")
        }
    }

    @Test
    fun sheetSettlesAndPillSays() {
        // 위 끝 자리: 전체 64 · 반 390 · 접힘 780, 빠르기 600
        fun at(top: Float, v: Float = 0f, from: SheetLevel = SheetLevel.Half) = settleLevel(top, v, 390f, 64f, 780f, 600f, from)
        assertEquals(SheetLevel.Full, at(120f))
        assertEquals(SheetLevel.Half, at(400f))
        assertEquals(SheetLevel.Folded, at(700f))
        assertEquals(SheetLevel.Folded, at(400f, v = 2000f)) // 반에서 아래로 빠르게 → 접힘
        assertEquals(SheetLevel.Half, at(200f, v = 2000f, from = SheetLevel.Full)) // 전체에서 아래로 빠르게 → 반(한 단계씩)
        assertEquals(SheetLevel.Full, at(500f, v = -2000f)) // 위로 빠르게 → 전체
        assertEquals("✦ 노바와 이 기사 이야기하기", pillLabel(0))
        assertEquals("✦ 노바 대화 이어 가기 · 2", pillLabel(2))
    }

    @Test
    fun chipsHideWhenScrollingDownAndWhenTalking() {
        val s = TestState().also { it.info = info }
        assertTrue(s.chipsShown)
        s.scrolled(12f)
        assertFalse(s.chipsShown, "아래로 스크롤하면 칩만 숨는다")
        s.scrolled(-12f)
        assertTrue(s.chipsShown, "위로 올리면 다시")
        s.scrolled(2f)
        assertTrue(s.chipsShown, "작은 흔들림은 무시")
        s.count = 1
        assertFalse(s.chipsShown, "대화가 하나라도 있으면 칩은 안 보인다")
        s.count = 0
        s.level = SheetLevel.Half
        assertFalse(s.chipsShown, "시트가 열리면 칩은 안 보인다")
    }

    @Test
    fun phoneFoldedHalfFullAndAgain() {
        val state = TestState().also { it.info = info }
        val chat = session()
        Scene(W, PHONE_H) { Frame(state, FakeWeb, chat) }.use { s ->
            s.save("news-article-folded")
            assertEquals("cnbc.com", s.bar.title, "앱 바 제목 = 도메인")
            // 추천 칩: 알약(아래 16dp, 56dp) 위 8dp 줄 — 첫 칩을 누르면 그 질문을 보내고 시트가 반 높이로
            s.tap(60f, PHONE_H - 16f - 56f - 8f - 18f)
            assertEquals(listOf("한국 금리엔 어떤 영향?"), state.sentQuestions)
            assertEquals(SheetLevel.Half, state.level)
            s.frames(40)
            s.save("news-article-half")
            state.level = SheetLevel.Full
            s.frames(40)
            s.save("news-article-full")
            // 상태로 접기(뒤로 가기와 같은 길) → 알약이 다시 보인다
            state.level = SheetLevel.Folded
            s.frames(60)
            val byState = s.dark(PILL_EDGE, PHONE_H - 16f - 28f)
            state.level = SheetLevel.Full
            s.frames(60)
            assertTrue(byState, "상태로 접으면 알약이 다시 보인다")
            // [⌄ 접기](시트 머리 오른쪽, 앱 바 바로 아래) → 접힘
            s.tap(W - 22f, BAR + 8f + 4f + 8f + 18f)
            assertEquals(SheetLevel.Folded, state.level)
            state.count = 1
            s.frames(60)
            s.save("news-article-again")
            assertTrue(s.dark(PILL_EDGE, PHONE_H - 16f - 28f), "접으면 시트가 내려가고 알약이 다시 보인다")
            assertFalse(s.dark(PILL_EDGE, 300f), "시트가 다 내려가 웹뷰가 보인다(가운데에 멈추지 않는다)")
            // 대화가 있으면 추천 칩은 없고 알약 바로 위가 웹뷰다
            assertFalse(state.chipsShown)
        }
        // 알약을 누르면 반 높이(대화 없음)
        val fresh = TestState().also { it.info = info }
        Scene(W, PHONE_H) { Frame(fresh, FakeWeb, null) }.use { s ->
            s.tap(W / 2f, PHONE_H - 16f - 28f)
            assertEquals(SheetLevel.Half, fresh.level)
            assertTrue(fresh.sentQuestions.isEmpty())
        }
    }

    @Test
    fun wideAndDesktop() {
        val chat = session()
        Scene(1000, 700, wide = true) { Frame(TestState().also { it.info = info }, FakeWeb, chat) }.use { it.save("news-article-wide") }
        val opened = mutableListOf<String>()
        val desk = TestState().also { it.info = info }
        Scene(1000, 700, wide = true) { Frame(desk, null, null, opened) }.use { s ->
            s.save("news-article-desktop")
        }
        // 데스크톱·웹 해외 번역본: 머리 카드 [번역본 다시 열기](LEADER-1033)
        Scene(1000, 700, wide = true) { Frame(TestState().also { it.info = translated }, null, null, opened) }.use { s ->
            s.save("news-article-desktop-translated")
        }
        // 노바를 못 여는 사람(집주인 아님): 폰은 웹뷰만(알약·칩 없음)
        val family = TestState().also { it.info = ArticleInfo(1, "yna.co.kr", "제목", null, "https://yna.co.kr/x", null, null, listOf("질문"), false, null, null) }
        Scene(W, PHONE_H) { Frame(family, FakeWeb, null) }.use { s ->
            s.tap(W / 2f, PHONE_H - 16f - 28f)
            assertEquals(SheetLevel.Folded, family.level)
            s.save("news-article-family")
        }
    }

    /** UP-288 칩 A: 브리핑 관점 칩 다섯(전체 ✓ · 국내 · 해외 · AI · 안드로이드)이 360dp 폰 본문 폭 328dp 안에 한 줄로 든다. */
    @Test
    fun fivePerspectiveChipsFitOnePhoneLine() {
        var height = 0
        Scene(W, 200, wide = true) {
            Box(Modifier.fillMaxSize().padding(16.dp)) {
                FlowRow(Modifier.width(328.dp).onSizeChanged { height = it.height }, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    listOf("전체", "국내", "해외", "AI", "안드로이드").forEachIndexed { i, l -> MoonletChip(i == 0, {}, l) }
                }
            }
        }.use { s ->
            s.save("news-chips-one-line")
            assertEquals(48 * D, height, "다섯 칩이 한 줄(48dp 칸 하나)")
        }
    }

    companion object {
        const val W = 360
        const val PHONE_H = 780
        const val BAR = 64
        const val D = 2
        /** 알약 왼쪽 안(글자가 없는 먹색 면). */
        const val PILL_EDGE = 40f
    }
}
