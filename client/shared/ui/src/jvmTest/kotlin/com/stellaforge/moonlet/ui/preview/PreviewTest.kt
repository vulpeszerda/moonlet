package com.stellaforge.moonlet.ui.preview

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.ui.common.LocalBottomBarInset
import com.stellaforge.moonlet.ui.common.LocalTopBar
import com.stellaforge.moonlet.ui.common.LocalTopBarInset
import com.stellaforge.moonlet.ui.common.MoonletTopBar
import com.stellaforge.moonlet.ui.common.TopBarState
import com.stellaforge.moonlet.ui.news.ArticlePage
import com.stellaforge.moonlet.ui.news.ArticleWeb
import com.stellaforge.moonlet.ui.theme.MoonletIcons
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonObject
import org.jetbrains.skia.EncodedImageFormat
import java.io.File
import kotlin.test.AfterTest
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertSame
import kotlin.test.assertTrue

/**
 * 미리보기 앱 안 웹뷰(집주인 지시 LEADER-1472, UX 명세 DV-22131 4절 2단계 · 6절).
 * - 서버 open_url의 web → 웹뷰가 있는 기기만 앱 화면 preview?id=…, 없으면(웹·웹뷰를 못 만든 데스크톱) 브라우저 그대로.
 * - 그 화면은 어느 메뉴 스택에서든 쌓인다(그리핀 탭 [⋮] → 미리보기 → 줄 = 그리핀 탭 안).
 * - 앱 바: 제목 + 아래 주소 · ↻ · ↗ · ⋮ / 관문의 안내 페이지(404 등)는 '못 열었어요'로 덮지 않는다.
 * 그림은 build/preview/, MOONLET_UI_SNAPSHOT_DIR이 있으면 <dir>/png/preview-web.png에도.
 */
@OptIn(ExperimentalComposeUiApi::class)
class PreviewTest {
    private val outs = listOfNotNull(File("build/preview"), System.getenv("MOONLET_UI_SNAPSHOT_DIR")?.let { File(it, "png") })
        .onEach { it.mkdirs() }
    private val keep = previewWeb

    @AfterTest
    fun restore() {
        previewWeb = keep
    }

    /** 웹뷰 대신 그리는 가짜 개발 서버 페이지. */
    private object FakeWeb : ArticleWeb {
        override val injects = false
        var opened: String? = null

        @Composable
        override fun Content(page: ArticlePage, onScroll: (Float) -> Unit, onDownload: (String) -> Unit, modifier: Modifier) {
            opened = page.start
            LaunchedEffect(page) { page.finished() }
            Column(modifier.background(MoonletTheme.colors.surface).padding(16.dp)) {
                Text("가계부 대시보드", fontSize = 22.sp, fontWeight = FontWeight.Bold, color = MoonletTheme.colors.text)
                repeat(10) { Box(Modifier.padding(vertical = 6.dp).fillMaxWidth(if (it % 3 == 2) 0.5f else 1f).height(10.dp).background(MoonletTheme.colors.line)) }
            }
        }
    }

    private val json = Json

    private fun cmd(s: String) = json.parseToJsonElement(s).jsonObject

    @Test
    fun webTargetOnlyWhereThereIsAWebView() {
        val open = cmd("""{"type":"open_url","url":"https://pv-k3f9a1b2.stella-forge.com/__moonlet/open?t=t1","web":{"route":"preview","params":{"id":"k3f9a1b2"}}}""")
        previewWeb = { FakeWeb }
        assertEquals("preview" to mapOf("id" to "k3f9a1b2"), open.inAppTarget(), "웹뷰가 있는 기기: 앱 화면으로")
        assertNull(cmd("""{"type":"open_url","url":"https://x.example/"}""").inAppTarget(), "web이 없으면 브라우저")
        assertNull(cmd("""{"type":"open_url","url":"https://x","web":{"route":"preview","params":{}}}""").inAppTarget(), "id 없는 목록은 앱 화면이 아니다")
        previewWeb = { null }
        assertNull(open.inAppTarget(), "웹·웹뷰를 못 만든 데스크톱: 지금처럼 브라우저(새 탭)")
    }

    @Test
    fun previewPageStacksInAnyMenu() {
        previewWeb = { FakeWeb }
        assertNotNull(PreviewScreens.kind("preview", mapOf("id" to "k3f9a1b2")), "앱 링크·대화 카드·목록 줄 → 앱 화면")
        assertNull(PreviewScreens.kind("preview", emptyMap()), "목록은 SDUI 그대로")
        assertNull(PreviewScreens.kind("preview/share", mapOf("id" to "k3f9a1b2")), "공개 링크 만들기는 SDUI 그대로")
        assertNull(PreviewScreens.kind("admin.cc/session", mapOf("id" to "1")))
        // 그리핀 메뉴 스택에 쌓아도(그리핀 탭 [⋮] → 미리보기 → 줄) 그 화면이 앱 화면이다 — 탭이 바뀌지 않는다(UP-447 B)
        val griffin = com.stellaforge.moonlet.ui.sdui.MENU_SCREENS.getValue("admin.cc")
        assertNull(griffin.kind("preview", mapOf("id" to "k3f9a1b2")), "그리핀 등록표에는 없고, 화면 스택이 PreviewScreens에 이어 묻는다")
    }

    @Test
    fun parsesPreviewWebAndKeepsGatePages() {
        val got = assertNotNull(parsePreview(listOf(cmd(
            """{"type":"preview_web","url":"https://pv-k3f9a1b2.stella-forge.com/__moonlet/open?t=t1","title":"가계부 대시보드","host":"pv-k3f9a1b2.stella-forge.com"}""",
        ))))
        assertEquals("가계부 대시보드", got.title)
        assertEquals("pv-k3f9a1b2.stella-forge.com", got.host)
        assertNull(parsePreview(listOf(cmd("""{"type":"toast","message":"미리보기가 닫혔어요"}"""))), "닫혔으면 서버 명령(토스트 + 목록)을 그대로 돈다")
        val state = PreviewState().also { it.take(got) }
        val page = assertNotNull(state.page)
        page.httpStatus(404) // 관문의 "미리보기가 닫혔어요"·"개발 서버가 꺼져 있어요" 페이지
        assertFalse(page.failed, "관문 안내 페이지는 그대로 보인다")
        page.fail() // 연결 실패
        assertTrue(page.failed)
        val article = ArticlePage("https://news.example/a")
        article.httpStatus(403)
        assertTrue(article.failed, "기사 상세는 지금처럼 4xx를 못 연 것으로")
    }

    @Test
    fun appBarButtonsAndAddress() {
        val state = PreviewState().also {
            it.take(PreviewInfo("https://pv-k3f9a1b2.stella-forge.com/__moonlet/open?t=t1", "가계부 대시보드", "pv-k3f9a1b2.stella-forge.com"))
        }
        val pressed = mutableListOf<String>()
        val bar = TopBarState()
        var t = 0L
        val scene = ImageComposeScene(W * D, H * D, Density(D.toFloat())) {
            MoonletTheme(ThemeMode.LIGHT, 1f) {
                CompositionLocalProvider(LocalBottomBarInset provides 0.dp) {
                    Surface(Modifier.fillMaxSize(), color = MoonletTheme.colors.bg) {
                        Box(Modifier.fillMaxSize()) {
                            CompositionLocalProvider(LocalTopBar provides bar, LocalTopBarInset provides { BAR.dp }) {
                                PreviewFrame(state, FakeWeb, onBack = { pressed += "back" }, onClose = null, onRetry = { pressed += "retry" },
                                    onBrowser = { pressed += "browser" }, onMenu = { pressed += "menu" }, onDownload = {})
                            }
                            MoonletTopBar(bar)
                        }
                    }
                }
            }
        }
        try {
            fun frames(n: Int = 30) = repeat(n) { scene.render(t); t += 16_000_000L }
            fun tap(x: Float, y: Float) {
                val at = Offset(x * D, y * D)
                scene.sendPointerEvent(PointerEventType.Move, at)
                scene.sendPointerEvent(PointerEventType.Press, at)
                frames(3)
                scene.sendPointerEvent(PointerEventType.Release, at)
                frames(10)
            }
            frames()
            assertEquals(state.info?.url, FakeWeb.opened, "새 표 붙은 주소를 연다")
            assertTrue(state.page!!.ready)
            assertEquals("가계부 대시보드", bar.title)
            assertEquals("pv-k3f9a1b2.stella-forge.com", bar.subtitle, "제목 아래 작은 글 = 주소")
            scene.render(t).encodeToData(EncodedImageFormat.PNG)!!.bytes.let { b -> outs.forEach { File(it, "preview-web.png").writeBytes(b) } }
            tap(W - 24f, BAR / 2f) // ⋮
            tap(W - 72f, BAR / 2f) // ↗
            assertEquals(listOf("menu", "browser"), pressed, "앱 바 오른쪽부터 ⋮ · ↗")
            state.page!!.fail()
            frames()
            tap(W - 120f, BAR / 2f) // ↻ — 못 열었으면 새 표로 다시
            assertEquals("retry", pressed.last())
        } finally {
            scene.close()
        }
        assertSame(MoonletIcons.Language, MoonletIcons.named("language"), "그리핀 관리 카드 '미리보기' 줄 지구본")
    }

    private companion object {
        const val W = 360
        const val H = 640
        const val BAR = 64
        const val D = 2
    }
}
