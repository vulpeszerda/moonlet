package com.stellaforge.moonlet.ui.files

import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.unit.Density
import com.stellaforge.moonlet.ui.components.NOVA_CONTEXT_PARAM
import com.stellaforge.moonlet.ui.components.NOVA_PROMPT_PARAM
import com.stellaforge.moonlet.ui.reader.KIND_COMIC
import com.stellaforge.moonlet.ui.reader.Loading
import com.stellaforge.moonlet.ui.reader.ReadRequest
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/**
 * 파일 노바에게 묻는 입구(집주인 지시 LEADER-1360, 설계 UX-433):
 * ①' 만화 뷰어 열기 실패 화면 [다시] 아래 [노바에게 묻기] — 파일 메뉴 뷰어만(onAsk가 있을 때만 보이고 눌린다).
 * ③ 여러 개 고른 상태 [⋮] "노바에게 묻기" — '보던 화면' 맨 앞에 고른 파일 경로.
 */
@OptIn(ExperimentalComposeUiApi::class)
class FilesNovaAskTest {
    /** 실패 화면을 촘촘히 눌러 (다시 누른 수, 묻기 누른 수)를 누르기마다 모은다. */
    private fun pressAll(withAsk: Boolean): List<Pair<Int, Int>> {
        var retry = 0
        var ask = 0
        val out = mutableListOf<Pair<Int, Int>>()
        val scene = ImageComposeScene(360, 640, Density(1f)) {
            MoonletTheme {
                Loading("a.zip", null, "묶음을 열 수 없어요", onRetry = { retry++ }, onClose = {}, onAsk = if (withAsk) ({ ask++ }) else null)
            }
        }
        try {
            var t = 0L
            scene.render(0)
            for (y in 200..460 step 6) {
                t += 1_000
                retry = 0
                ask = 0
                val at = Offset(180f, y.toFloat())
                scene.sendPointerEvent(PointerEventType.Move, at, timeMillis = t)
                scene.sendPointerEvent(PointerEventType.Press, at, timeMillis = t + 10)
                scene.render((t + 16) * 1_000_000L)
                scene.sendPointerEvent(PointerEventType.Release, at, timeMillis = t + 60)
                scene.render((t + 80) * 1_000_000L)
                out += retry to ask
            }
        } finally {
            scene.close()
        }
        return out
    }

    @Test
    fun askButtonOnlyInFilesMenuViewerAndBelowRetry() {
        val files = pressAll(withAsk = true)
        val retryAt = files.indexOfFirst { it.first == 1 }
        val askAt = files.indexOfFirst { it.second == 1 }
        assertTrue(retryAt >= 0, "[다시]를 못 눌렀다")
        assertTrue(askAt > retryAt, "[노바에게 묻기]가 [다시] 아래에 없다")
        assertTrue(files.none { it.first == 1 && it.second == 1 })
        // 서재 뷰어(onAsk 없음): 같은 자리를 눌러도 아무 일도 없다 — 버튼이 없다
        val library = pressAll(withAsk = false)
        assertTrue(library.all { it.second == 0 })
        assertEquals(0 to 0, library[askAt])
    }

    @Test
    fun askParamsOpenFilesNovaOnThatFileWithQuestionFilledNotSent() {
        val req = ReadRequest("local", "이 휴대폰", "/storage/emulated/0/Download/a.zip", "a.zip", 1234, "/", KIND_COMIC)
        val p = askWhyNotOpen(req, "묶음을 열 수 없어요")
        assertEquals("files:file:local:/storage/emulated/0/Download/a.zip", p["target"])
        assertEquals("nova", p["scope"])
        assertEquals("이 파일이 왜 안 열리는지 봐 줘", p[NOVA_PROMPT_PARAM])
        val ctx = p.getValue(NOVA_CONTEXT_PARAM)
        assertTrue(ctx.startsWith("화면: 파일 보기\n기기: 이 휴대폰\n경로: /storage/emulated/0/Download/a.zip"), ctx)
        assertTrue(ctx.endsWith("뷰어 열기 실패: 묶음을 열 수 없어요"), ctx)
    }

    @Test
    fun selectionMenuHasAskAfterCopyPathAndSendAndViewerAskOnlyInFilesMenu() {
        val files = java.io.File("src/commonMain/kotlin/com/stellaforge/moonlet/ui/files/FilesScreens.kt").readText()
        val library = java.io.File("src/commonMain/kotlin/com/stellaforge/moonlet/ui/files/LibraryScreens.kt").readText()
        val sel = files.substring(files.indexOf("SelectionScaffold(selected.size"), files.indexOf("}, content = body)"))
        val items = Regex("DropdownMenuItem\\(text = \\{ Text\\(\"([^\"]+)\"\\) \\}").findAll(sel).map { it.groupValues[1] }.toList()
        // 명세는 "경로 복사 다음 줄"이었으나 그 자리는 #1065의 "다른 기기로 보내기"가 먼저 썼다 — 그 다음 줄
        assertEquals(listOf("경로 복사", "다른 기기로 보내기", "노바에게 묻기", "이름 바꾸기", "모두 선택", "휴지통으로"), items)
        // 뷰어: 파일 첫 화면 = 파일 메뉴 · 폴더 = 서재에서 연 폴더(readingOnly)만 빼고 · 서재 화면 = 없음(기본값)
        assertTrue("Reader(host, r, onChange = { reading = it }, filesMenu = true)" in files)
        assertTrue("Reader(host, r, onChange = { reading = it }, filesMenu = !readingOnly)" in files)
        assertTrue("filesMenu" !in library && "onAskFiles" !in library)
    }

    @Test
    fun chosenFilesComeFirstInSeenScreen() {
        val got = chosenNova(listOf("/d/a.zip", "/d/b"), "화면: 파일 폴더\n기기: 맥미니")
        assertEquals("고른 파일: /d/a.zip, /d/b\n화면: 파일 폴더\n기기: 맥미니", got)
        val many = chosenNova((1..205).map { "/d/$it" }, "화면: 파일 폴더")
        assertTrue(many.lineSequence().first().endsWith(" …5개 더"))
    }
}
