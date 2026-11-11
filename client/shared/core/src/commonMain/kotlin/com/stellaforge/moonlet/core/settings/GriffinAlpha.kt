package com.stellaforge.moonlet.core.settings

import com.russhwolf.settings.Settings
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow

/**
 * 그리핀 '알파 모드'(LEADER-743·744): 켜면 새 실험 기능을 먼저 써 본다. 지금은 켜도 화면이 같다.
 * 기기마다 저장하고 서버에는 올리지 않는다. 테마처럼 기기 설정이라 로그아웃 때 지우지 않는다.
 */
class GriffinAlphaStore(private val settings: Settings = Settings()) {
    private val _on = MutableStateFlow(settings.getBoolean(KEY, false))
    val on: StateFlow<Boolean> = _on.asStateFlow()

    fun set(value: Boolean) {
        settings.putBoolean(KEY, value)
        _on.value = value
    }

    private companion object {
        const val KEY = "moonlet.griffin_alpha"
    }
}
