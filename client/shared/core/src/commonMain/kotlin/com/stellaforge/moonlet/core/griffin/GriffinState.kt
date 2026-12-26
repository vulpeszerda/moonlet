package com.stellaforge.moonlet.core.griffin

import com.stellaforge.moonlet.core.chat.ChatAgent
import com.stellaforge.moonlet.core.chat.RepoChoice
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

/*
 * 그리핀 홈 저장소([GriffinData])가 드는 데이터 — 레포·에이전트·그리핀 소속 세션 요약. 그리핀 메뉴만 쓴다(tf 모듈 대화·노바는 이 저장소를 쓰지 않는다).
 * 공통 대화 데이터(대화·목록·새 대화·작은 화면)는 core/chat(LEADER-936).
 */

/**
 * 그리핀 도메인 데이터(DV-924, `GET /api/cc/state`): 레포(최근에 일한 것이 위) · 에이전트. 엔진이 꺼져 있으면 [off].
 * 2단계(DV-928): 열린 세션 요약([sessions], 엔진 순서 — 없으면 이 길을 모르는 옛 서버라 목록은 옛 길) · 예약 기능이 있나([schedules]) ·
 * 만들기 시작할 때의 cc 이벤트 번호([seq] — 이보다 새 이벤트로 고친 세션은 이 데이터로 덮지 않는다).
 */
@Serializable
data class GriffinState(
    val v: Int = 1,
    val off: Boolean = false,
    val seq: Long = 0,
    val repos: List<RepoChoice> = emptyList(),
    val backends: List<ChatAgent> = emptyList(),
    val sessions: List<GriffinSummary>? = null,
    val schedules: Boolean = false,
    /** 열린 세션이 [sessions]보다 더 있다(서버 기본 200개에서 잘림) — 홈 최근 대화 [더 보기]가 [GriffinData.reach]로 더 받는다(LEADER-1474). */
    @SerialName("open_more") val openMore: Boolean = false,
    /** 열린 미리보기 수(홈 [⋮] 관리 카드 '미리보기' 줄 부제, UX 명세 DV-22131 6절). 이 칸을 모르는 옛 서버는 0. */
    val preview: Int = 0,
)

/**
 * 열린 세션 요약(DV-928, 서버 cc.session_summary — 엔진 세션 값 그대로). 홈·세션 목록 줄 글은 앱이 이것으로 만든다(ui GriffinRows).
 * 빈 값은 서버가 싣지 않는다.
 */
@Serializable
data class GriffinSummary(
    val id: Int,
    val title: String? = null,
    @SerialName("repo_id") val repoId: Int = 0,
    @SerialName("repo_name") val repoName: String? = null,
    val backend: String? = null,
    val status: String = "idle",
    val unread: Boolean = false,
    val failed: Boolean = false,
    val asks: Int = 0,
    @SerialName("updated_at") val updatedAt: Double? = null,
    @SerialName("worktree_path") val worktreePath: String? = null,
    @SerialName("schedule_id") val scheduleId: Int? = null,
    val branch: String? = null,
    val model: String? = null,
    @SerialName("model_name") val modelName: String? = null,
    @SerialName("cost_usd") val costUsd: Double? = null,
)

/**
 * 웹소켓 `{"type":"cc"}`(DV-928): 서버 1초 묶음에서 바뀐 세션 요약([sessions])·빠진 세션([gone]).
 * [repos]면 레포 목록이나 레포별 보관 수가 바뀌어 `GET /api/cc/state`를 다시 받는다.
 */
@Serializable
data class GriffinEvent(
    val seq: Long = 0,
    val sessions: List<GriffinSummary> = emptyList(),
    val gone: List<Int> = emptyList(),
    val repos: Boolean = false,
)
