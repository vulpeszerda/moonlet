package com.stellaforge.moonlet.ui.reader

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.width
import androidx.compose.material3.Surface
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import com.russhwolf.settings.PropertiesSettings
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.ui.common.LocalExtraInsets
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import java.util.Properties
import kotlin.test.Test
import kotlin.test.assertEquals

/**
 * 데스크톱 창 제목 줄과 뷰어 위 막대(DV-9976, 서재 ⋮이 안 눌림).
 * Windows 앱은 창 위 32dp를 OS 제목 줄로 쓰고, 오른쪽 위 약 138dp는 OS의 최소화·최대화·닫기 버튼이 덮는다(WindowsTitleBar.kt).
 * 뷰어 막대가 그 줄을 피하지 않으면 [⋮]이 OS 버튼 밑에 깔려 앱까지 누름이 오지 않는다.
 * 시험은 그 줄([LocalExtraInsets] 32dp)과, 누름을 먹는 OS 버튼 자리를 흉내 내고 막대의 [⋮]·[←]이 눌리는지 본다.
 */
@OptIn(ExperimentalComposeUiApi::class)
class ReaderMoreClickTest {
    private val novel = (1..30).joinToString("\n") { i -> "제${i}회\n" + "그는 오래된 골목을 지나 강가로 걸었다.\n".repeat(12) }
    private var clock = 0L

    /** Windows 창처럼: 제목 줄 32dp + 오른쪽 위 OS 창 버튼 자리(누름을 먹는다). */
    private fun windowsScene(content: @Composable () -> Unit) = ImageComposeScene(W * 2, H * 2, Density(2f)) {
        MoonletTheme(ThemeMode.LIGHT, 1f) {
            CompositionLocalProvider(LocalExtraInsets provides WindowInsets(top = TITLE)) {
                Surface(Modifier.fillMaxSize(), color = MoonletTheme.colors.bg) {
                    Box(Modifier.fillMaxSize()) {
                        content()
                        Box(Modifier.align(Alignment.TopEnd).width(138.dp).height(TITLE).pointerInput(Unit) {
                            awaitPointerEventScope { while (true) awaitPointerEvent().changes.forEach { it.consume() } }
                        })
                    }
                }
            }
        }
    }

    private fun frames(s: ImageComposeScene, n: Int = 30) = repeat(n) { clock += 16_000_000L; s.render(clock) }

    private fun tap(s: ImageComposeScene, x: Float, y: Float) {
        val p = Offset(x * 2, y * 2)
        val t = clock / 1_000_000
        s.sendPointerEvent(PointerEventType.Move, p, timeMillis = t)
        s.sendPointerEvent(PointerEventType.Press, p, timeMillis = t + 5)
        frames(s, 2)
        s.sendPointerEvent(PointerEventType.Release, p, timeMillis = t + 40)
        frames(s, 2)
    }

    /** 두 번 누르기(확대)를 기다린 뒤에야 한 번 누르기로 친다. */
    private fun settle(s: ImageComposeScene) { Thread.sleep(400); frames(s, 40) }

    @Test
    fun textBarSitsBelowWindowsTitleBar() {
        val rec = ReadingRecord("server", "맥미니", "/a/달빛.txt", novel.encodeToByteArray().size.toLong(), "달빛.txt", KIND_TEXT)
        var info = 0
        var closed = 0
        val s = windowsScene {
            TextReader("달빛.txt", novel, ENC_UTF8, ENC_UTF8, rec, TextPrefs(PropertiesSettings(Properties())), {}, {}, { info++ }, { closed++ },
                initialBars = true)
        }
        try {
            frames(s, 60)
            // [⋮] 가운데 = 제목 줄 아래 막대(64dp)의 가운데 → "더 보기" 시트 → 맨 아래 줄 "파일 정보"
            tap(s, W - 24f, BAR_MID)
            settle(s)
            var y = H - 10f
            while (info == 0 && y > H / 2f) { tap(s, W / 2f, y); y -= 8f }
            assertEquals(1, info, "[⋮] → 더 보기 → 파일 정보")
        } finally {
            s.close()
        }
        val back = windowsScene {
            TextReader("달빛.txt", novel, ENC_UTF8, ENC_UTF8, rec, TextPrefs(PropertiesSettings(Properties())), {}, {}, {}, { closed++ },
                initialBars = true)
        }
        try {
            frames(back, 60)
            tap(back, 24f, BAR_MID)
            frames(back)
            assertEquals(1, closed, "[←]이 제목 줄 아래에 있다")
        } finally {
            back.close()
        }
    }

    @Test
    fun comicBarSitsBelowWindowsTitleBar() {
        val pages = ComicPages(listOf("1.jpg", "2.jpg")) { error("미리 그린 장만") }
        val img = ImageBitmap(300, 400)
        val rec = ReadingRecord("server", "맥미니", "/a/b.cbz", 10, "b.cbz", KIND_COMIC)
        var info = -1
        val s = windowsScene {
            ComicReader("b.cbz", pages, rec, ComicPrefs(PropertiesSettings(Properties())), null, {}, {}, { info = it }, {},
                cache = remember { PageCache(pages, mapOf(0 to img, 1 to img)) }, initialBars = true)
        }
        try {
            frames(s, 60)
            tap(s, W - 24f, BAR_MID)
            settle(s)
            // 드롭다운은 [⋮] 바로 아래: "처음부터"(48dp) 다음 줄이 "파일 정보"
            tap(s, W - 60f, TITLE.value + 64f + 8f + 48f + 24f)
            settle(s)
            assertEquals(0, info, "[⋮] → 파일 정보(지금 장 0)")
        } finally {
            s.close()
        }
    }

    private companion object {
        const val W = 360
        const val H = 780
        val TITLE = 32.dp
        /** 제목 줄 아래 막대(64dp)의 가운데. 고치기 전 막대는 창 위끝(0~64dp)이라 여기는 막대 밖이다. */
        val BAR_MID = TITLE.value + 32f
    }
}
