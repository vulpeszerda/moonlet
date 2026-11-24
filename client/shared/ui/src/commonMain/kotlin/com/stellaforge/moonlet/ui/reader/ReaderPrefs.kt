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
    var theme by mutableStateOf(settings.getString("moonlet.reader.theme", "white")); private set
    var customBg by mutableStateOf(settings.getInt("moonlet.reader.cbg", 1)); private set
    var customText by mutableStateOf(settings.getInt("moonlet.reader.ctext", 5)); private set

    fun scroll(on: Boolean) { scroll = on; settings.putBoolean("moonlet.reader.scroll", on) }
    fun font(v: String) { font = v; settings.putString("moonlet.reader.font", v) }
    fun size(v: Int) { size = v.coerceIn(SIZE_MIN, SIZE_MAX); settings.putInt("moonlet.reader.size", size) }
    fun line(v: Float) { line = v; settings.putFloat("moonlet.reader.line", v) }
    fun theme(v: String) { theme = v; settings.putString("moonlet.reader.theme", v) }
    fun customBg(i: Int) { customBg = i; settings.putInt("moonlet.reader.cbg", i) }
    fun customText(i: Int) { customText = i; settings.putInt("moonlet.reader.ctext", i) }

    /** 지금 본문 (글자, 바탕). */
    val colors: kotlin.Pair<Color, Color> get() = ReaderColors.THEMES.firstOrNull { it.key == theme }?.let { it.text to it.bg }
        ?: (ReaderColors.CUSTOM[customText.coerceIn(0, 7)] to ReaderColors.CUSTOM[customBg.coerceIn(0, 7)])

    val family: FontFamily get() = when (font) {
        FONT_SERIF -> FontFamily.Serif
        FONT_MONO -> FontFamily.Monospace
        else -> FontFamily.Default
    }

    companion object {
        const val FONT_DEFAULT = "default"
        const val FONT_SERIF = "serif"
        const val FONT_MONO = "mono"
        const val SIZE_MIN = 12
        const val SIZE_MAX = 32
        const val SIZE_DEFAULT = 18
        val LINES = listOf(1.4f to "좁게", 1.7f to "보통", 2.0f to "넓게")
    }
}

/** 만화 뷰어 보기 설정(UX-304 5절). 넘기는 방향은 묶음마다라 기록([ReadingRecord.rtl])에 둔다. */
internal class ComicPrefs(private val settings: Settings = Settings()) {
    var vertical by mutableStateOf(settings.getBoolean("moonlet.comic.vertical", false)); private set
    var fitWidth by mutableStateOf(settings.getBoolean("moonlet.comic.fitwidth", false)); private set

    fun vertical(on: Boolean) { vertical = on; settings.putBoolean("moonlet.comic.vertical", on) }
    fun fitWidth(on: Boolean) { fitWidth = on; settings.putBoolean("moonlet.comic.fitwidth", on) }
}
