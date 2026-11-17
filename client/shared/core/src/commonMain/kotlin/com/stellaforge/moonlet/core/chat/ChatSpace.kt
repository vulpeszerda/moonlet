package com.stellaforge.moonlet.core.chat

/**
 * 채팅 세션이 속한 기능·대상(#584). 세션 id는 기능마다 따로 매기니(그리핀 sid 3과 tf 모듈 대화 3은 다르다)
 * 기기에 두는 초안·캐시·화면 기억은 늘 이 공간 + 세션 id로 가린다. 계정 범위는 그 위의 로그인 세대가 가린다(#580).
 * [feature]·[target]은 저장소 이름 앞머리가 되니 소문자·숫자·`_`·`-`만 쓴다.
 */
data class ChatSpace(val feature: String, val target: String = "") {
    init {
        require(NAME.matches(feature)) { "feature: $feature" }
        require(target.isEmpty() || NAME.matches(target)) { "target: $target" }
    }

    /** 저장소 이름 앞머리 — 그리핀은 #584 전과 같은 `cc.`라 기기에 둔 기억을 그대로 읽는다. */
    val prefix: String get() = if (target.isEmpty()) "$feature." else "$feature.$target."

    companion object {
        private val NAME = Regex("[a-z0-9_-]+")

        /** 그리핀 Claude Code 세션. */
        val GRIFFIN = ChatSpace("cc")
    }
}
