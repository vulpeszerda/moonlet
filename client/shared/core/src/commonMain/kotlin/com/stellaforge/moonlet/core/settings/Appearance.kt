package com.stellaforge.moonlet.core.settings

import com.russhwolf.settings.Settings
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow

/** 화면 모양. 기본은 기기(시스템) 설정을 따른다(사람 결정 UP-56). */
enum class ThemeMode { SYSTEM, LIGHT, DARK }

/** 글자 크기 배율. 기본(보통)은 지금 크기 그대로다(UP-59). */
enum class TextScale(val factor: Float, val label: String) {
    NORMAL(1.0f, "보통"),
    LARGE(1.15f, "크게"),
    XLARGE(1.3f, "아주 크게"),
}

/** 모양·글자 크기 설정. 기기마다 저장하고 서버에는 올리지 않는다. */
class AppearanceStore(private val settings: Settings = Settings()) {
    private val _mode = MutableStateFlow(read(KEY_MODE, ThemeMode.SYSTEM))
    val mode: StateFlow<ThemeMode> = _mode.asStateFlow()

    private val _textScale = MutableStateFlow(read(KEY_TEXT_SCALE, TextScale.NORMAL))
    val textScale: StateFlow<TextScale> = _textScale.asStateFlow()

    fun setMode(value: ThemeMode) {
        settings.putString(KEY_MODE, value.name)
        _mode.value = value
    }

    fun setTextScale(value: TextScale) {
        settings.putString(KEY_TEXT_SCALE, value.name)
        _textScale.value = value
    }

    private inline fun <reified T : Enum<T>> read(key: String, default: T): T =
        settings.getStringOrNull(key)?.let { name -> enumValues<T>().firstOrNull { it.name == name } } ?: default

    private companion object {
        const val KEY_MODE = "moonlet.theme_mode"
        const val KEY_TEXT_SCALE = "moonlet.text_scale"
    }
}
