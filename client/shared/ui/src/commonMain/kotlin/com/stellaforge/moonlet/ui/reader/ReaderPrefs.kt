package com.stellaforge.moonlet.ui.reader

import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontFamily
import com.russhwolf.settings.Settings
import com.stellaforge.moonlet.ui.theme.ReaderColors

/** 텍스트 뷰어 보기 설정(UX-304 4절) — 이 기기에 저장, 모든 txt가 같이 쓴다. */
internal class TextPrefs(private val settings: Settings = Settings()) {
    var scroll by mutableStateOf(settings.getBoolean("moonlet.reader.scroll", false)); private set
    var font by mutableStateOf(settings.getString("moonlet.reader.font", FONT_DEFAULT)); private set
    var size by mutableStateOf(settings.getInt("moonlet.reader.size", SIZE_DEFAULT)); private set
    var line by mutableStateOf(settings.getFloat("moonlet.reader.line", LINES[1].first)); private set
    var theme by mutableStateOf(settings.getString("moonlet.reader.theme", THEME_APP)); private set
    var customBg by mutableStateOf(settings.getInt("moonlet.reader.cbg", 1)); private set
    var customText by mutableStateOf(settings.getInt("moonlet.reader.ctext", 5)); private set

    fun scroll(on: Boolean) { scroll = on; settings.putBoolean("moonlet.reader.scroll", on) }
    fun font(v: String) { font = v; settings.putString("moonlet.reader.font", v) }
    fun size(v: Int) { size = v.coerceIn(SIZE_MIN, SIZE_MAX); settings.putInt("moonlet.reader.size", size) }
    fun line(v: Float) { line = v; settings.putFloat("moonlet.reader.line", v) }
    fun theme(v: String) { theme = v; settings.putString("moonlet.reader.theme", v) }
    fun customBg(i: Int) { customBg = i; settings.putInt("moonlet.reader.cbg", i) }
    fun customText(i: Int) { customText = i; settings.putInt("moonlet.reader.ctext", i) }

    /** 지금 본문 (글자, 바탕). [dark]는 Moonlet에 적용된 테마가 다크인가 — '앱 따라가기'만 이것을 본다. */
    fun colors(dark: Boolean): kotlin.Pair<Color, Color> {
        val key = if (theme == THEME_APP) (if (dark) "dark" else "white") else theme
        return ReaderColors.THEMES.firstOrNull { it.key == key }?.let { it.text to it.bg } ?: customColors
    }

    /** '직접'으로 고른 (글자, 바탕). */
    val customColors: kotlin.Pair<Color, Color>
        get() = ReaderColors.CUSTOM[customText.coerceIn(0, 7)] to ReaderColors.CUSTOM[customBg.coerceIn(0, 7)]

    val family: FontFamily get() = when (font) {
        FONT_SERIF -> FontFamily.Serif
        FONT_MONO -> FontFamily.Monospace
        else -> FontFamily.Default
    }

    companion object {
        /** 앱 따라가기(기본값): 앱이 다크면 `dark`, 라이트면 `white` 색. */
        const val THEME_APP = "app"
        const val FONT_DEFAULT = "default"
        const val FONT_SERIF = "serif"
        const val FONT_MONO = "mono"
        const val SIZE_MIN = 12
        const val SIZE_MAX = 32
        const val SIZE_DEFAULT = 18
        val LINES = listOf(1.4f to "좁게", 1.7f to "보통", 2.0f to "넓게")
    }
}

/**
 * 만화 뷰어 보기 설정(UX-304 5절, 데스크톱 반디뷰식 UX-410 A1). 넘기는 방향은 묶음마다라 기록([ReadingRecord.rtl])에 둔다.
 * 두 장·표지·간격·높이/원본 맞춤·묶음 끝 설정은 데스크톱만 쓴다 — 휴대폰은 읽혀도 무시한다(늘 한 장·화면/폭 맞춤·물어보기).
 */
internal class ComicPrefs(private val settings: Settings = Settings()) {
    var vertical by mutableStateOf(settings.getBoolean("moonlet.comic.vertical", false)); private set
    /** screen·width·height·original. 옛 `fitwidth` 켬은 width로 옮긴다. */
    var fit by mutableStateOf(settings.getStringOrNull("moonlet.comic.fit") ?: if (settings.getBoolean("moonlet.comic.fitwidth", false)) FIT_WIDTH else FIT_SCREEN); private set
    var twoPage by mutableStateOf(settings.getBoolean("moonlet.comic.twopage", false)); private set
    var cover by mutableStateOf(settings.getBoolean("moonlet.comic.cover", true)); private set
    /** 두 장 사이 간격: 0 없음 · 1 좁게 · 2 넓게. */
    var gap by mutableStateOf(settings.getInt("moonlet.comic.gap", 0)); private set
    var atEnd by mutableStateOf(settings.getString("moonlet.comic.atend", AT_END_ASK)); private set

    /** 휴대폰이 보는 맞춤: 폭이 아니면 화면. */
    val fitWidth: Boolean get() = fit == FIT_WIDTH

    fun vertical(on: Boolean) { vertical = on; settings.putBoolean("moonlet.comic.vertical", on) }
    fun fitWidth(on: Boolean) = fit(if (on) FIT_WIDTH else FIT_SCREEN)
    fun fit(v: String) { fit = v; settings.putString("moonlet.comic.fit", v) }
    fun twoPage(on: Boolean) { twoPage = on; settings.putBoolean("moonlet.comic.twopage", on) }
    fun cover(on: Boolean) { cover = on; settings.putBoolean("moonlet.comic.cover", on) }
    fun gap(v: Int) { gap = v.coerceIn(0, 2); settings.putInt("moonlet.comic.gap", gap) }
    fun atEnd(v: String) { atEnd = v; settings.putString("moonlet.comic.atend", v) }

    companion object {
        const val FIT_SCREEN = "screen"
        const val FIT_WIDTH = "width"
        const val FIT_HEIGHT = "height"
        const val FIT_ORIGINAL = "original"
        const val AT_END_STOP = "stop"
        const val AT_END_ASK = "ask"
        const val AT_END_FIRST = "first"
        const val AT_END_NEXT = "next"
    }
}
