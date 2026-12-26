package com.stellaforge.moonlet.ui.griffin

import com.stellaforge.moonlet.core.chat.ChatDo
import com.stellaforge.moonlet.core.chat.ChatList
import com.stellaforge.moonlet.core.chat.ListAction
import com.stellaforge.moonlet.core.chat.ListEmpty
import com.stellaforge.moonlet.core.chat.ListMore
import com.stellaforge.moonlet.core.chat.RepoChoice
import com.stellaforge.moonlet.core.chat.RepoRow
import com.stellaforge.moonlet.core.chat.SessionRow
import com.stellaforge.moonlet.core.chat.SheetItem
import com.stellaforge.moonlet.core.griffin.GriffinState
import com.stellaforge.moonlet.core.griffin.GriffinSummary
import com.stellaforge.moonlet.ui.chat.CHAT_ARCHIVE_ROUTE
import com.stellaforge.moonlet.ui.chat.CHAT_NEW_ROUTE
import com.stellaforge.moonlet.ui.chat.CHAT_SESSION_ROUTE
import com.stellaforge.moonlet.ui.chat.GRIFFIN_REPO_ROUTE
import com.stellaforge.moonlet.ui.chat.orEmpty
import com.stellaforge.moonlet.ui.preview.PREVIEW_ROUTE
import kotlin.math.floor
import kotlin.math.log10
import kotlin.math.max
import kotlin.math.min
import kotlin.math.round

/*
 * 그리핀 홈·세션 목록 데이터를 앱 저장소(GriffinData — 열린 세션 요약)로 만든다(DV-922 2단계, DV-928).
 * 서버 cc_view.home(v=4)·cc_view.sessions와 같은 줄 글·같은 갈래·같은 순서다. 줄 글 규칙은 서버 ui/screens/cc.py
 * (session_detail·list_state·session_filter·swipe_archive·repo_counts·money·elapsed_label)와 cc_view(list_menu·repo_menu)를 옮긴 것이다.
 * 같은지는 서버 시험이 쓴 고정본(list-parity.json — 같은 순간의 /api/cc/state와 /api/cc/list)으로 GriffinRowsTest가 본다.
 * 서버 규칙이 바뀌면 그 고정본 시험(test_cc_store.py)이 먼저 걸린다 — 그때 여기도 맞춘다.
 */

private const val TOPIC = "admin.cc"
private const val RECONNECT_REFRESH = 3
private const val RECENT_DAYS = 7

/** 최근 대화 [더 보기] 한 번에 붙는 오래된 열린 세션 수(서버 LIST_PAGE, LEADER-1474). */
internal const val RECENT_PAGE = 50
private const val MENU_TITLE = "그리핀"
private const val ARCHIVE_CONFIRM = "이 세션을 보관할까요? 돌던 턴은 멈추고, 대화는 보관함에 남아 언제든 다시 시작할 수 있어요."
private const val HOME_NOTE = "레포를 누르면 그 레포의 세션이 보여요. 도구는 자동으로 허용되고, 작업 브랜치·worktree는 입력창 브랜치 칩에서 정해요."

private fun go(route: String, vararg params: Pair<String, Any?>) =
    ChatDo(route = route, params = params.filter { it.second != null }.associate { it.first to it.second.toString() })

private fun off() = ChatList(off = true, topics = listOf(TOPIC), refresh = RECONNECT_REFRESH)

private fun backendOf(s: GriffinSummary) = s.backend?.takeIf { it.isNotEmpty() } ?: "claude"

private fun titleOf(s: GriffinSummary) = s.title?.takeIf { it.isNotEmpty() } ?: "세션 ${s.id}"

private fun joined(vararg parts: String?) = parts.filter { !it.isNullOrEmpty() }.joinToString(" · ")

/** 엔진 세션 순서(ccengine store: updated_at·id 큰 것부터) — 이벤트로 바뀐 세션도 그 자리로. */
private fun engineOrder(list: List<GriffinSummary>) = list.sortedWith(compareByDescending<GriffinSummary> { it.updatedAt ?: 0.0 }.thenByDescending { it.id })

/** 서버 elapsed_label: 마지막 활동 → 방금 · N분 전 · N시간 전 · N일 전. */
internal fun elapsedLabel(at: Double?, now: Double): String {
    if (at == null || at == 0.0) return ""
    val sec = max(0L, (now - at).toLong())
    return when {
        sec < 60 -> "방금"
        sec < 3600 -> "${sec / 60}분 전"
        sec < 86400 -> "${sec / 3600}시간 전"
        else -> "${sec / 86400}일 전"
    }
}

/** 서버 money: $ 금액을 유효 숫자 두 자리로(0.012 → $0.012, 1.5 → $1.50). */
internal fun money(usd: Double): String {
    if (usd <= 0) return "$0"
    val digits = min(6, max(2, 1 - floor(log10(usd)).toInt()))
    var scale = 1L
    repeat(digits) { scale *= 10 }
    val n = round(usd * scale).toLong()
    val out = "${n / scale}.${(n % scale).toString().padStart(digits, '0')}"
    return "$" + if (digits > 2) out.trimEnd('0').trimEnd('.') else out
}

/** 서버 session_detail: 아래 줄 — 예약 실행 · backend(Claude Code 아니면) · worktree · 마지막 활동. OpenRouter 채팅은 이 세션 비용 · 마지막 활동. */
internal fun sessionDetail(s: GriffinSummary, now: Double): String {
    val ago = elapsedLabel(s.updatedAt, now)
    val b = backendOf(s)
    if (b == "openrouter") return joined(money(s.costUsd ?: 0.0), ago)
    return joined("예약 실행".takeIf { (s.scheduleId ?: 0) != 0 }, b.takeIf { it != "claude" }, "worktree".takeIf { !s.worktreePath.isNullOrEmpty() }, ago)
}

/** 서버 list_state: 돌고 있음(대기 포함) → running · 끊김·마지막 턴 에러 → error · 안 읽음 → unread · 나머지 → done. */
internal fun listState(s: GriffinSummary): String = when {
    s.status == "running" || s.status == "queued" -> "running"
    s.status == "interrupted" || s.failed -> "error"
    s.unread -> "unread"
    else -> "done"
}

/** 서버 session_filter: 거르기 칸이 찾는 글 — 제목 · 레포 이름 · 브랜치 · 모델. */
private fun sessionFilter(s: GriffinSummary) =
    listOf(titleOf(s), s.repoName, s.branch, s.modelName?.takeIf { it.isNotEmpty() } ?: s.model).filter { !it.isNullOrEmpty() }.joinToString(" ")

/** 서버 cc_view.list_menu(열린 세션): 제목 바꾸기 · 대화 링크 복사 · 보관하기(worktree가 있으면 보관 화면, 없으면 확인 뒤 보관). */
private fun listMenu(s: GriffinSummary) = listOf(
    SheetItem("edit", "제목 바꾸기", "목록에 보이는 이름을 고쳐요", go("admin.cc/rename", "s" to s.id)),
    SheetItem("link", "대화 링크 복사", "다른 그리핀 대화·tf 티켓·메시지에 붙이면 이 대화로 바로 와요",
        ChatDo(copy = "moonlet://griffin/${s.id}", message = "대화 링크를 복사했어요")),
    SheetItem("archive", "보관하기", "턴을 멈추고 보관함으로 옮겨요. 대화는 남아요",
        if (!s.worktreePath.isNullOrEmpty()) go("admin.cc/close", "s" to s.id, "from" to "list") else ChatDo(op = "archive", confirm = ARCHIVE_CONFIRM)),
)

/** 서버 swipe_archive: 밀어서 보관 — 보관함·답을 만드는 중(running·queued)인 세션은 없음. */
private fun listSwipe(s: GriffinSummary) =
    if (s.status in setOf("closed", "running", "queued")) null else ListAction("archive", "보관", ChatDo(op = "archive"))

/** 서버 cc_view.session_item. */
internal fun sessionItem(s: GriffinSummary, now: Double) = SessionRow(
    id = s.id, title = titleOf(s), detail = sessionDetail(s, now), state = listState(s), filter = sessionFilter(s),
    menu = listMenu(s), swipe = listSwipe(s), action = go(CHAT_SESSION_ROUTE, "s" to s.id),
)

/** 서버 repo_counts: 레포 줄 아래 줄(열린 세션 수 · 보관 수 · 마지막 활동)과 실행 중·질문 대기 수. */
private fun repoCounts(open: List<GriffinSummary>, closed: Int, now: Double): Triple<String, Int, Int> {
    val last = open.maxOfOrNull { it.updatedAt ?: 0.0 } ?: 0.0
    val detail = joined(if (open.isNotEmpty()) "열린 세션 ${open.size}개" else "열린 세션 없음", "보관 ${closed}개".takeIf { closed != 0 },
        elapsedLabel(last.takeIf { it != 0.0 }, now))
    return Triple(detail, open.count { it.status == "running" || it.status == "queued" }, open.count { it.asks != 0 })
}

/** 서버 repo_menu: 목록에서 빼기(레포 관리의 빼기와 같은 SDUI 액션·같은 확인 글). */
private fun repoMenu(r: RepoChoice) = listOf(SheetItem("delete", "목록에서 빼기", "그리핀 목록에서만 빼요. 폴더 ${r.path}는 그대로예요",
    ChatDo(op = "delete", args = kotlinx.serialization.json.JsonObject(mapOf("id" to kotlinx.serialization.json.JsonPrimitive(r.id.toInt()))),
        confirm = "‘${r.name}’ 레포를 목록에서 뺄까요? 폴더는 그대로예요.")))

/**
 * 홈(서버 cc_view.home, v=5 — [⋮] 시트·최근 대화 탭·레포 줄 [⋮]): 레포(최근에 일한 것이 위) · 최근 대화(7일 안에 활동한 열린 세션 +
 * [pages]만큼 이어 받은 오래된 열린 세션, 아래 줄 앞에 레포 이름 — 레포 없는 대화는 엔진 이름)와 끝 [더 보기] ·
 * [⋮] 시트 카드(레포 없는 대화 · 예약 작업·통합 보관함) · [+ 레포 추가] · [+ 새 대화].
 */
internal fun griffinHome(st: GriffinState, now: Double, pages: Int = 1): ChatList {
    if (st.off) return off()
    val open = engineOrder(st.sessions.orEmpty())
    // 엔진 레포 순서(이름·id)에서 최근에 일한 것이 위로(서버 by_recent)
    val last = st.repos.associate { r -> r.id to (open.filter { it.repoId.toString() == r.id }.maxOfOrNull { it.updatedAt ?: 0.0 } ?: 0.0) }
    val repos = st.repos.sortedWith(compareByDescending<RepoChoice> { last[it.id] }.thenBy { it.name }.thenBy { it.id.toIntOrNull() ?: 0 })
    val names = repos.associate { it.id to it.name }
    val labels = st.backends.associate { it.name to it.label }
    val since = now - RECENT_DAYS * 86400
    // 최근 대화 = 7일 안 열린 세션 전부 + 그보다 오래된 열린 세션 LIST_PAGE × (pages − 1)개(서버 cc_view.recent_rows, LEADER-1474).
    // 더 남았으면(저장소에 있거나 서버에 더 있음 — openMore) [더 보기]
    val n7 = open.count { (it.updatedAt ?: 0.0) >= since }
    val upTo = n7 + RECENT_PAGE * (maxOf(1, pages) - 1)
    val more = if (open.size > upTo || st.openMore) ListMore((maxOf(1, pages) + 1).toString(), "더 보기") else null
    val recent = open.take(upTo).map { s ->
        val item = sessionItem(s, now)
        val where = names[s.repoId.toString()]?.takeIf { it.isNotEmpty() } ?: labels[backendOf(s)].orEmpty()
        item.copy(detail = joined(where, item.detail), asks = s.asks)
    }
    val rows = repos.map { r ->
        val mine = open.filter { it.repoId.toString() == r.id }
        val (detail, running, asking) = repoCounts(mine, r.closed, now)
        RepoRow(r.id.toInt(), r.name, detail, mine.isNotEmpty(), running, asking, repoMenu(r), go(GRIFFIN_REPO_ROUTE, "r" to r.id))
    }
    val talk = st.backends.filter { it.pick != "repo" }.map { SheetItem("chat", it.label, "레포 없이 바로 대화해요", go(GRIFFIN_REPO_ROUTE, "b" to it.name)) }
    // 관리 카드: 예약 작업(레포가 있을 때) → 미리보기(늘, UX 명세 DV-22131 6절 · UP-447 B — 그리핀 탭 안에 목록을 쌓는다)
    // → 통합 보관함(늘, LEADER-885 — r·b 없이 열면 모든 레포의 보관 세션)
    val manage = listOfNotNull(
        SheetItem("schedule", "예약 작업", "정해 둔 시각에 세션을 돌려요", go("admin.cc/schedules")).takeIf { st.schedules && repos.isNotEmpty() },
        SheetItem("language", "미리보기", if (st.preview > 0) "열린 개발 서버 ${st.preview}개" else "그리핀이 띄운 개발 서버를 열어 봐요", go(PREVIEW_ROUTE)),
        SheetItem("archive", "보관함", "모든 레포에서 보관한 대화를 봐요", go(CHAT_ARCHIVE_ROUTE)),
    )
    return ChatList(
        title = MENU_TITLE,
        repos = rows,
        sessions = recent,
        // [더 보기]가 있으면 빈 안내는 없다 — 7일 줄이 없어도 오래된 대화를 바로 받는다(UX-482 빈 상태)
        recentEmpty = ListEmpty("최근 7일 동안 새 대화가 없어요. 레포 탭에서 세션을 열어요", "chat").takeIf { more == null },
        recentMore = more,
        empty = if (repos.isEmpty()) ListEmpty("세션을 열 레포를 먼저 등록해 주세요", "folder") else null,
        note = HOME_NOTE,
        menu = listOf(talk, manage).filter { it.isNotEmpty() },  // manage는 보관함 줄이 늘 있어 빠지지 않는다
        fab = ListAction("add", "레포 추가", go(GRIFFIN_REPOS_ROUTE, "add" to "1")),
        recentFab = ListAction("add", "새 대화", go(CHAT_NEW_ROUTE)),
        topics = listOf(TOPIC),
    )
}

/** 세션 목록(서버 cc_view.sessions — q 없이): 레포 [rid] 또는 레포 없는 backend [b]의 열린 세션 · 상단 바 예약 작업·보관함 · [+ 새 세션]. */
internal fun griffinSessions(st: GriffinState, rid: Int?, b: String?, now: Double): ChatList {
    if (st.off) return off()
    val open = engineOrder(st.sessions.orEmpty())
    val meta = b?.let { name -> st.backends.firstOrNull { it.name == name } }
    val repo = if (b == null) st.repos.firstOrNull { it.id == rid?.toString() } else null
    if ((b != null && meta == null) || (b == null && repo == null)) return ChatList(
        title = if (b != null) "대화" else "레포",
        empty = if (b != null) ListEmpty("세션 엔진에 없는 종류예요", "chat") else ListEmpty("목록에서 뺀 레포예요", "folder"),
        topics = listOf(TOPIC),
    )
    val mine = if (b != null) open.filter { backendOf(it) == b } else open.filter { it.repoId == rid }
    val where: Pair<String, Any?> = if (b != null) "b" to b else "r" to rid
    val actions = listOfNotNull(
        ListAction("schedule", "예약 작업", go("admin.cc/schedules", where)).takeIf { b == null && st.schedules },
        ListAction("archive", "보관함", go(CHAT_ARCHIVE_ROUTE, where)),
    )
    return ChatList(
        title = meta?.label ?: repo!!.name,
        subtitle = if (b != null) null else repo!!.path,
        sessions = mine.map { sessionItem(it, now) },
        empty = if (mine.isNotEmpty()) null else if (b != null) ListEmpty("열린 대화가 없어요", "chat") else ListEmpty("열린 세션이 없어요", "terminal"),
        actions = actions,
        fab = ListAction("add", if (b != null) "새 대화" else "새 세션", go(CHAT_NEW_ROUTE, where)),
        topics = listOf(TOPIC),
    )
}

/** 최근 대화를 [pages]쪽까지 그리고 더 남았는지도 알려면 저장소에 있어야 할 열린 세션 수(7일 줄 + 오래된 줄 + 1, LEADER-1474). */
internal fun recentNeed(st: GriffinState, now: Double, pages: Int): Int =
    st.sessions.orEmpty().count { (it.updatedAt ?: 0.0) >= now - RECENT_DAYS * 86400 } + RECENT_PAGE * (maxOf(1, pages) - 1) + 1

/** 목록 params(chatListParams 결과 — 보관함은 빼고)로 저장소에서 목록을 만든다. */
internal fun chatListFrom(st: GriffinState, params: Map<String, String>, now: Double, pages: Int = 1): ChatList = when {
    params.isEmpty() -> griffinHome(st, now, pages)
    "b" in params -> griffinSessions(st, null, params["b"], now)
    else -> griffinSessions(st, params["r"]?.toIntOrNull(), null, now)
}
