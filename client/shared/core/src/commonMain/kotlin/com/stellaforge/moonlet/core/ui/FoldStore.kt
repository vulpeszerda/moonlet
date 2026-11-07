package com.stellaforge.moonlet.core.ui

import com.russhwolf.settings.Settings

/**
 * 사람이 접고 펼친 상태(disclosure remember, 렌더러 19 — 그리핀 tf 진행 띠, LEADER-590). 기기마다 두고 서버에는 올리지 않는다.
 * 기기 저장소 문제로 화면이 깨지지 않게 실패는 "기억 없음"으로 친다.
 */
class FoldStore(private val settings: Settings = Settings()) {
    fun get(name: String): Boolean? = key(name)?.let { runCatching { settings.getBooleanOrNull(it) }.getOrNull() }

    fun put(name: String, open: Boolean) {
        key(name)?.let { runCatching { settings.putBoolean(it, open) } }
    }

    /** 데스크톱(Java Preferences)은 키가 80자까지라 넘으면 기억하지 않는다. */
    private fun key(name: String): String? = "$PREFIX$name".takeIf { it.length <= SkeletonCache.MAX_KEY_LENGTH }

    private companion object {
        const val PREFIX = "moonlet.fold."
    }
}
