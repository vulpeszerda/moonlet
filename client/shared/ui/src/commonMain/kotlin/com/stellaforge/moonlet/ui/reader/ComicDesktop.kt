package com.stellaforge.moonlet.ui.reader

import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.input.key.Key
import com.stellaforge.moonlet.ui.novel.NovelWindow
import kotlinx.coroutines.flow.MutableStateFlow

/*
 * 데스크톱 만화 뷰어의 반디뷰식 보기(집주인 지시 LEADER-1326, 화면 UX-410): 두 장 보기 짝짓기, 반디뷰 7.28 기본 단축키,
 * 전체화면, 탐색기 zip·cbz 우클릭으로 연 파일. 휴대폰·웹은 [LocalDesktopViewer]가 null이라 이 중 아무것도 쓰지 않는다.
 */

/** 이 PC 파일 하나(탐색기 우클릭·실행 인자로 받은 zip·cbz). */
class LocalBook(val path: String, val name: String, val size: Long)

/** Windows 탐색기 zip·cbz 우클릭 "Moonlet으로 보기"(HKCU 레지스트리, UX-410 B). */
interface ExplorerMenu {
    /** 지금 등록돼 있나. */
    fun isOn(): Boolean
    /** 켜면 쓰고 끄면 지운다. 실패하면 false. */
    fun set(on: Boolean): Boolean
}

/**
 * 데스크톱 앱이 하나 만들어 [com.stellaforge.moonlet.ui.MoonletApp]에 넘긴다. 있으면 만화 뷰어가 두 장 보기·키·전체화면을 쓴다.
 * [explorerMenu]는 Windows 설치본에만(맥·개발 실행은 null — 보기 설정에 Windows 줄이 없다).
 */
class DesktopViewer(val explorerMenu: ExplorerMenu? = null) {
    /** 뷰어가 앱 창을 전체화면으로 해 달라고 하나. 데스크톱 창이 이것을 보고 창 모양을 바꾼다. */
    var fullscreen by mutableStateOf(false)
    /**
     * 앱 창이 지금 전체화면인가(데스크톱 창이 채운다). OS 버튼(맥 초록 버튼·Ctrl+Cmd+F)으로 들어가고 나가도 바뀐다.
     * 열린 뷰어는 이것이 바뀌면 [fullscreen]을 맞춘다(DV-12256 — 안 맞추면 메뉴·Esc·F11이 어긋났다).
     */
    var windowFullscreen by mutableStateOf(false)
    /** 본창을 덮은 글 뷰어의 창 위끝 바탕이 어두운가(OS 창 버튼 색, issue #1194). 글 뷰어가 없으면 null — 앱 테마를 따른다. */
    var darkBackdrop by mutableStateOf<Boolean?>(null)
        internal set
    /** 따로 뜨는 읽기 창(LEADER-1518). 있으면 이어 읽기 화면을 본창 스택에 쌓지 않고 여기서 연다. */
    var novel: NovelWindow? = null
    /** 탐색기 우클릭·실행 인자로 연 책. '서재'가 받아 열고 null로 비운다. */
    val openBook = MutableStateFlow<LocalBook?>(null)
}

internal val LocalDesktopViewer = staticCompositionLocalOf<DesktopViewer?> { null }

/** 두 장 사이 간격 0·1·2 → dp(없음·`Space.SM`·`Space.XL`). */
internal val GAP_DP = listOf(0, 8, 24)

/**
 * 두 장 보기 짝짓기(UX-410 A2). 반환 = 쪽(화면 한 칸)마다 그 장 번호들(앞 장 먼저). [two]가 false면 한 장씩.
 * 1) [cover]면 첫 장 혼자 2) 가로로 긴 그림([wide])은 혼자 — 반디뷰가 이러는지는 확인 못 한 추정
 * 3) 마지막 남은 한 장 혼자 4) [anchor] 장은 늘 새 짝의 앞 장(Shift+PageDown/Up 한 장 넘기기, 받은 크기로 짝이 바뀌어도 읽던 장 그대로).
 */
internal fun pairPages(n: Int, two: Boolean, cover: Boolean, wide: (Int) -> Boolean, anchor: Int? = null): List<List<Int>> {
    if (!two) return List(n) { listOf(it) }
    val out = ArrayList<List<Int>>()
    var i = 0
    while (i < n) {
        val alone = (i == 0 && cover) || wide(i) || i + 1 >= n || wide(i + 1) || i + 1 == anchor
        if (alone) { out += listOf(i); i++ } else { out += listOf(i, i + 1); i += 2 }
    }
    return out
}

/** [page]가 든 쪽 번호. 없으면(마지막 장 뒤) 쪽 수. */
internal fun spreadOf(spreads: List<List<Int>>, page: Int): Int =
    spreads.indexOfFirst { page in it }.let { if (it < 0) spreads.size else it }

/** 쪽 번호 글: "12–13 / 180", 혼자면 "1 / 180". */
internal fun spreadLabel(spread: List<Int>, n: Int): String =
    if (spread.size > 1) "${spread.first() + 1}–${spread.last() + 1} / $n" else "${spread.first() + 1} / $n"

/** 뷰어 키 하나가 하는 일(반디뷰 7.28 기본값, UX-410 A4). */
internal enum class ComicKey {
    LEFT, RIGHT, NEXT, PREV, NEXT_ONE, PREV_ONE, NEXT_TEN, PREV_TEN, FIRST, LAST, NEXT_BUNDLE, PREV_BUNDLE,
    SINGLE_SCREEN, SINGLE_WIDTH, SINGLE_ORIGINAL, TWO_LTR, TWO_RTL, FLIP_DIR, VERTICAL, TOGGLE_COVER,
    ZOOM_IN, ZOOM_OUT, ZOOM_RESET, FULLSCREEN, ESC,
}

/** 키 → 할 일. 뷰어 키가 아니면 null(가로채지 않는다). */
internal fun comicKey(key: Key, shift: Boolean, ctrl: Boolean, alt: Boolean): ComicKey? = when {
    key == Key.Escape -> ComicKey.ESC
    key == Key.F11 || (alt && (key == Key.Enter || key == Key.NumPadEnter)) -> ComicKey.FULLSCREEN
    alt && (key == Key.Zero || key == Key.NumPad0) -> ComicKey.ZOOM_RESET
    alt || ctrl && key != Key.PageDown && key != Key.PageUp -> null
    key == Key.PageDown -> when { ctrl -> ComicKey.NEXT_TEN; shift -> ComicKey.NEXT_ONE; else -> ComicKey.NEXT }
    key == Key.PageUp -> when { ctrl -> ComicKey.PREV_TEN; shift -> ComicKey.PREV_ONE; else -> ComicKey.PREV }
    key == Key.DirectionRight -> ComicKey.RIGHT
    key == Key.DirectionLeft -> ComicKey.LEFT
    key == Key.Spacebar -> ComicKey.NEXT
    key == Key.Backspace -> ComicKey.PREV
    key == Key.MoveHome -> ComicKey.FIRST
    key == Key.MoveEnd -> ComicKey.LAST
    key == Key.RightBracket -> ComicKey.NEXT_BUNDLE
    key == Key.LeftBracket -> ComicKey.PREV_BUNDLE
    key == Key.S && shift -> ComicKey.TOGGLE_COVER
    // `*`(Shift+8 · 숫자판 *)는 원본 크기, 그냥 8은 폭 맞춤
    key == Key.Multiply || key == Key.NumPadMultiply || (shift && key == Key.Eight) -> ComicKey.SINGLE_ORIGINAL
    key == Key.Plus || key == Key.NumPadAdd || (shift && key == Key.Equals) -> ComicKey.ZOOM_IN
    key == Key.Minus || key == Key.NumPadSubtract -> ComicKey.ZOOM_OUT
    shift -> null
    key == Key.One || key == Key.NumPad1 || key == Key.Nine || key == Key.NumPad9 -> ComicKey.SINGLE_SCREEN
    key == Key.Eight || key == Key.NumPad8 -> ComicKey.SINGLE_WIDTH
    key == Key.Zero || key == Key.NumPad0 -> ComicKey.SINGLE_ORIGINAL
    key == Key.Seven || key == Key.NumPad7 -> ComicKey.TWO_LTR
    key == Key.Six || key == Key.NumPad6 -> ComicKey.TWO_RTL
    key == Key.Two || key == Key.NumPad2 -> ComicKey.FLIP_DIR
    key == Key.Five || key == Key.NumPad5 -> ComicKey.VERTICAL
    else -> null
}

/** [⚙] 팝오버 "단축키" 줄(키 · 하는 일) — UX-410 A4 표 그대로(UX-416 C). */
internal val COMIC_SHORTCUTS = listOf(
    "→ / ←" to "화면 오른쪽 / 왼쪽 쪽으로",
    "PageDown·Space / PageUp·Backspace" to "다음 / 이전",
    "Shift+PageDown / Shift+PageUp" to "한 장만 다음 / 이전",
    "Ctrl+PageDown / Ctrl+PageUp" to "10장 다음 / 이전",
    "Home / End" to "첫 장 / 마지막 장",
    "] / [" to "다음 묶음 / 이전 묶음",
    "1·9 / 8 / 0·*" to "한 장 + 화면 맞춤 / 폭 맞춤 / 원본 크기",
    "7 / 6" to "두 장 + 왼→오 / 두 장 + 오→왼",
    "2" to "넘기는 방향 바꾸기",
    "5" to "세로로 이어서",
    "Shift+S" to "첫 장 표지로 따로 켜기·끄기",
    "+ / -, Ctrl+휠" to "확대 / 축소",
    "Alt+0" to "확대 원래대로",
    "F11·Alt+Enter" to "전체화면 켜기·끄기",
    "Esc" to "메뉴 닫기 → 전체화면 나가기 → 뷰어 닫기",
    "휠" to "아래 다음 · 위 이전(긴 그림은 끝까지 스크롤한 뒤)",
)
