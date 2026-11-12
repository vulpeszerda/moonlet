package com.stellaforge.moonlet.core.griffin

import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow

/**
 * 그리핀 메모리 저장소(DV-922 1단계, DV-924): 레포·에이전트([GriffinState]). 화면은 이것을 읽고, 서버에는 화면 모양이 아니라 이 데이터만 묻는다.
 * 앱을 켠 뒤 한 번 받으면 다음 새 세션 화면은 서버를 기다리지 않고 바로 그린다. 기기에 남기지 않는다(앱을 껐다 켜면 비어 있다).
 * 2단계에서 열린 세션 요약도 여기 든다.
 */
class GriffinData(private val repo: GriffinRepository) {
    private val _state = MutableStateFlow<GriffinState?>(null)
    val state: StateFlow<GriffinState?> = _state.asStateFlow()

    /** 이 길이 없는 서버(옛 서버)였다 — 화면은 옛 길로 그린다. */
    var unsupported = false
        private set

    /** 서버에서 다시 받는다. 받은 값(이 길이 없는 서버면 null)을 준다. 못 받으면 [com.stellaforge.moonlet.core.network.ApiException] — 든 값은 그대로 둔다. */
    suspend fun refresh(): GriffinState? {
        val got = repo.state()
        unsupported = got == null
        if (got != null) _state.value = got
        return got
    }

    /** 비어 있을 때만 받는다(홈을 열 때 미리 — 새 세션 화면이 바로 뜨게). */
    suspend fun prefetch() {
        if (_state.value == null && !unsupported) refresh()
    }

    fun clear() {
        _state.value = null
        unsupported = false
    }
}
