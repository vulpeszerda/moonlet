package com.stellaforge.moonlet.core.griffin

import com.stellaforge.moonlet.core.chat.ChatRepository
import com.stellaforge.moonlet.core.chat.ChatRowChanges
import com.stellaforge.moonlet.core.chat.RepoChoice
import com.stellaforge.moonlet.core.chat.RepoGit
import com.stellaforge.moonlet.core.network.ApiException
import com.stellaforge.moonlet.core.network.MoonletJson
import kotlin.time.Clock
import kotlin.time.ExperimentalTime
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.serialization.json.JsonObject

/**
 * 그리핀 메모리 저장소(DV-922 1·2단계, DV-924·DV-928): 레포·에이전트·열린 세션 요약([GriffinState]). 화면은 이것을 읽고,
 * 서버에는 화면 모양이 아니라 이 데이터만 묻는다. 앱을 켠 뒤 한 번 받으면 다음 화면은 서버를 기다리지 않고 바로 그린다.
 * 기기에 남기지 않는다(앱을 껐다 켜면 비어 있다).
 *
 * 고침은 셋이다:
 * - 받기([refresh]) — 전체. 그 데이터를 만들기 시작한 뒤의 이벤트([GriffinState.seq]보다 새 것)로 고친 세션은 덮지 않는다.
 * - 웹소켓 cc 이벤트([apply]) — 바뀐 세션 줄만. 받은 데이터보다 옛 이벤트는 버린다.
 * - 아직 서버가 모르는 변경([Change], UX-156 낙관적 업데이트) — 보관(뺌)·새 세션·다시 시작(얹음)·제목·레포 빼기·레포 추가(DV-957).
 *   서버 데이터가 그 변경을 담으면 지운다. 동작이 끝난 뒤 시작한 받기가 담지 않으면 서버를 따른다. 동작이 실패하면 [Change.undo].
 * [state]는 서버 데이터에 이 변경들을 얹은 것이다.
 * 이 저장소가 들지 않는 목록(보관함·옛 서버)의 먼저 바꾼 것은 [rows]가 든다(#581) — 둘 다 계정 하나에 하나고 [clear]로 함께 비운다.
 */
@OptIn(ExperimentalTime::class)
class GriffinData(
    private val repo: ChatRepository,
    private val now: () -> Double = { Clock.System.now().toEpochMilliseconds() / 1000.0 },
) {
    private val _state = MutableStateFlow<GriffinState?>(null)
    val state: StateFlow<GriffinState?> = _state.asStateFlow()

    /** 이 길이 없는 서버(옛 서버)였다 — 화면은 옛 길로 그린다. */
    var unsupported = false
        private set

    /** 서버가 준 그대로(변경을 얹기 전). */
    private var confirmed: GriffinState? = null

    /** 이벤트로 고친 세션 → (이벤트 번호, 요약 — null이면 빠짐). 받기가 이보다 옛 데이터면 이것이 이긴다. */
    private val events = mutableMapOf<Int, Pair<Long, GriffinSummary?>>()

    private val changes = mutableListOf<Change>()

    /** 서버 목록을 그대로 받아 그리는 목록(보관함·옛 서버)의 먼저 바꾼 것(#581). */
    val rows = ChatRowChanges()

    /** 보관하기로 뺀 세션의 요약 — 되돌리기([reshow])가 다시 얹는다(마지막 활동 순이라 같은 자리). */
    private val hidden = mutableMapOf<Int, GriffinSummary>()

    /** 시작한 받기 수(받기 하나의 차례 번호). */
    private var started = 0

    /** [clear](로그아웃)마다 오른다. 그 전에 시작한 받기의 늦은 답은 버린다(#580). */
    private var gen = 0

    /** 이 세대에서 도는 받기 수 — [prefetch]가 같은 받기를 또 시작하지 않게. */
    private var loading = 0

    /**
     * 서버에서 다시 받는다. 받은 값(이 길이 없는 서버면 null)을 준다. 못 받으면 [com.stellaforge.moonlet.core.network.ApiException] — 든 값은 그대로 둔다.
     * 받는 사이 [clear]됐으면 반영하지 않고 null.
     */
    suspend fun refresh(): GriffinState? {
        val g = gen
        val seq = ++started
        loading++
        val got = try {
            // 키우지 않았으면 늘 쓰던 state() — 그 함수만 바꾼 창구(위임으로 감싼 것 포함)도 그대로 따른다
            if (open > 0) repo.state(open) else repo.state()
        } finally {
            if (g == gen) loading--
        }
        if (g != gen) return null
        unsupported = got == null
        if (got != null) {
            confirmed = merged(got)
            changes.removeAll { seq >= it.after || it.settledBy(confirmed!!) }
            publish()
        }
        return got
    }

    /**
     * 열린 세션 요약을 몇 개까지 받나(0 = 서버 기본 200). 한 번 키우면 [refresh]·[resync] 모두 그만큼 받는다 —
     * 홈 최근 대화 [더 보기]로 이어 받은 줄이 배경 새로 받기 때 사라지지 않게(LEADER-1474). [clear]로 돌아간다.
     */
    private var open = 0

    /** 열린 세션이 [n]개 넘게 보이게 더 받는다 — 지금 든 것이 모자라고 서버에 더 남았을 때만(그 밖엔 묻지 않는다). */
    suspend fun reach(n: Int) {
        val st = confirmed ?: return
        if (!st.openMore || st.sessions.orEmpty().size >= n) return
        open = maxOf(open, n)
        refresh()
    }

    /** 비어 있고 받는 중도 아닐 때만 받는다(홈을 열 때 미리 — 새 세션 화면이 바로 뜨게). */
    suspend fun prefetch() {
        if (_state.value == null && !unsupported && loading == 0) refresh()
    }

    /** 이미 받은 적이 있으면 다시 받는다(웹소켓이 다시 붙음 — 끊긴 동안 놓친 이벤트를 메운다). */
    suspend fun resync() {
        if (confirmed != null) refresh()
    }

    /** 세션 요약을 받는 저장소인가(옛 서버·아직 안 받음이면 false — 목록은 옛 길). */
    val hasSessions: Boolean get() = confirmed?.sessions != null

    /** 받기 데이터 [got]에, 그보다 새 이벤트로 고친 세션을 덮는다. */
    private fun merged(got: GriffinState): GriffinState {
        val list = got.sessions ?: return got
        events.entries.removeAll { it.value.first <= got.seq }
        if (events.isEmpty()) return got
        val out = list.filter { it.id !in events }.toMutableList()
        events.values.mapNotNullTo(out) { it.second }
        return got.copy(sessions = out)
    }

    /**
     * cc 이벤트 하나를 얹는다. 레포가 바뀌었으면(repos) true — 부른 쪽이 [refresh]한다.
     * 아직 받은 데이터가 없거나 옛 서버면 버린다. 받은 데이터보다 옛 이벤트(늦게 온 것)도 버린다.
     */
    fun apply(e: GriffinEvent): Boolean {
        val c = confirmed ?: return false
        val list = c.sessions ?: return false
        if (e.seq <= c.seq) return false
        val drop = e.gone.toSet() + e.sessions.map { it.id }
        val out = list.filter { it.id !in drop } + e.sessions
        e.gone.forEach { events[it] = e.seq to null }
        e.sessions.forEach { events[it.id] = e.seq to it }
        confirmed = c.copy(sessions = out)
        changes.removeAll { it.settledBy(confirmed!!) }
        publish()
        return e.repos
    }

    /**
     * 웹소켓에서 온 것: cc 이벤트([frame])를 얹고, 레포가 바뀌었으면 다시 받는다. null이면 다시 붙었다 — 받은 적이 있으면 다시 받는다.
     * 못 받으면 든 값 그대로 둔다(다음 이벤트·화면이 다시 받는다). [onError]로 알린다.
     */
    suspend fun receive(frame: JsonObject?, onError: (ApiException) -> Unit = {}) {
        try {
            if (frame == null) resync()
            else if (apply(runCatching { MoonletJson.decodeFromJsonElement(GriffinEvent.serializer(), frame) }.getOrNull() ?: return)) refresh()
        } catch (e: ApiException) {
            onError(e)
        }
    }

    /** 로그아웃 — 비우고, 그 전에 시작한 받기의 답도 받지 않는다. */
    fun clear() {
        gen++
        loading = 0
        open = 0
        _state.value = null
        confirmed = null
        unsupported = false
        events.clear()
        changes.clear()
        hidden.clear()
        rows.clear()
        picks.clear()
    }

    /** 아직 서버가 모르는 변경 하나. */
    inner class Change internal constructor(
        internal val kind: Kind, val sid: Int, internal val row: GriffinSummary? = null, title: String? = null, internal val repo: RepoChoice? = null,
    ) {
        internal var after = Int.MAX_VALUE
            private set

        internal var title = title
            private set

        /** 서버 동작이 끝났다 — 이제부터 시작하는 받기의 답이 맞다. */
        fun done() = apply { after = started + 1 }

        /**
         * 제목 바꾸기가 끝났다(DV-957): 서버가 다듬은 제목([title] — 공백 정리·40자)으로 맞추고 [done].
         * 이 변경이 아직 마지막 것일 때만 — 그 뒤 다시 바꿨으면(늦게 온 옛 응답) 새 제목을 덮지 않는다.
         */
        fun settle(title: String?) = apply {
            if (kind == Kind.Title && title != null && this in changes && this.title != title) {
                this.title = title
                publish()
            }
            done()
        }

        /** 동작이 실패했다 — 변경을 걷는다. */
        fun undo() {
            if (changes.remove(this)) publish()
        }

        /** 서버 데이터가 이 변경을 담았나. */
        internal fun settledBy(s: GriffinState): Boolean {
            val list = s.sessions.orEmpty()
            return when (kind) {
                Kind.Hide -> list.none { it.id == sid }
                Kind.Show -> list.any { it.id == sid }
                Kind.Title -> list.none { it.id == sid } || list.any { it.id == sid && it.title == title }
                Kind.DropRepo -> s.repos.none { it.id == sid.toString() }
                Kind.AddRepo -> s.repos.any { it.id == sid.toString() }
            }
        }
    }

    internal enum class Kind { Hide, Show, Title, DropRepo, AddRepo }

    private fun add(c: Change): Change {
        changes.removeAll { it.kind == c.kind && it.sid == c.sid || (c.kind == Kind.Show && it.kind == Kind.Hide && it.sid == c.sid) ||
            (c.kind == Kind.Hide && it.kind == Kind.Show && it.sid == c.sid) }
        changes += c
        publish()
        return c
    }

    /** 세션을 열린 목록에서 먼저 뺀다(보관하기·밀어서 보관). 목록에 없으면 null. */
    fun hide(sid: Int): Change? = shown(sid)?.let { hidden[sid] = it; add(Change(Kind.Hide, sid)) }

    /** 보관하기로 뺀 세션을 다시 얹는다(알림의 되돌리기). 뺀 적이 없으면 null. */
    fun reshow(sid: Int): Change? = hidden.remove(sid)?.let(::show)

    /** 세션 줄을 먼저 얹는다(새 세션이 열림 · 보관함 [다시 시작] · 보관 되돌리기). 마지막 활동은 [row]의 것(없으면 지금). */
    fun show(row: GriffinSummary): Change =
        add(Change(Kind.Show, row.id, row.copy(status = if (row.status == "closed") "idle" else row.status, updatedAt = row.updatedAt ?: now())))

    /** 제목을 먼저 바꾼다(제목 바꾸기 [저장], UX-161). 목록에 없으면 null. */
    fun retitle(sid: Int, title: String): Change? = if (shown(sid) == null) null else add(Change(Kind.Title, sid, title = title))

    /** 레포를 먼저 뺀다(레포 줄 [⋮] 목록에서 빼기, LEADER-791). */
    fun dropRepo(rid: Int): Change = add(Change(Kind.DropRepo, rid))

    /**
     * 서버가 등록한 레포를 바로 얹는다(레포 추가 [추가], DV-957) — 열린 세션이 없는 레포라 서버 순서(최근에 일한 것이 위)로는 맨 아래다.
     * 다시 받지 않는다. 서버의 cc 이벤트(repos)가 오면 그 받기가 맞춘다. 이미 있으면 그대로.
     */
    fun addRepo(r: RepoChoice) {
        val rid = r.id.toIntOrNull() ?: return
        if (confirmed == null || confirmed!!.repos.any { it.id == r.id }) return
        add(Change(Kind.AddRepo, rid, repo = r)).done() // 서버가 이미 받았다 — 이 뒤 시작한 받기가 맞다(그 전 받기가 덮지 않는다)
    }

    /** 보이는 세션 요약 하나(변경을 얹은 것). */
    fun shown(sid: Int): GriffinSummary? = _state.value?.sessions?.firstOrNull { it.id == sid }

    /** 얹었는데 서버 데이터에 아직 없는 세션 — [⋮]는 서버 줄이 올 때까지 쓰지 않는다. */
    fun unsynced(sid: Int): Boolean = changes.any { it.kind == Kind.Show && it.sid == sid } && confirmed?.sessions.orEmpty().none { it.id == sid }

    private fun publish() {
        val c = confirmed ?: return
        if (changes.isEmpty()) {
            _state.value = c
            return
        }
        val hidden = changes.filter { it.kind == Kind.Hide }.map { it.sid }.toSet()
        val titles = changes.filter { it.kind == Kind.Title }.associate { it.sid to it.title }
        val shows = changes.filter { it.kind == Kind.Show }.mapNotNull { it.row }
        val gone = changes.filter { it.kind == Kind.DropRepo }.map { it.sid.toString() }.toSet()
        val added = changes.mapNotNull { it.repo }.filter { r -> c.repos.none { it.id == r.id } }
        val sessions = c.sessions?.let { list ->
            (list.filter { it.id !in hidden } + shows.filter { s -> list.none { it.id == s.id } })
                .map { s -> titles[s.id]?.let { s.copy(title = it) } ?: s }
        }
        _state.value = c.copy(sessions = sessions, repos = (c.repos + added).filter { it.id !in gone })
    }

    /**
     * 새 세션 화면에서 고르고 아직 보내지 않은 것(레포 id → 고른 것, DV-928). 옛 길에서 서버가 레포별로 6시간 기억하던 것(_DRAFTS)과 같다:
     * 화면을 닫았다 다시 열면 이어 쓰고, 보내면 잊는다. 앱을 껐다 켜면 잊는다.
     */
    private val picks = mutableMapOf<String, NewPicks>()

    fun picks(rid: String): NewPicks? = picks[rid]?.takeIf { now() - it.at <= PICKS_TTL }

    /** [p]가 null이면 잊는다. */
    fun keepPicks(rid: String, p: NewPicks?) {
        if (p == null) picks.remove(rid) else picks[rid] = p.copy(at = picks[rid]?.takeIf { now() - it.at <= PICKS_TTL }?.at ?: now())
    }

    /**
     * 레포마다 마지막으로 받은 브랜치 칩 재료(레포 id → git 응답, UX-268 3). 새 세션 화면을 다시 열면 git 응답을 기다리는 동안
     * 이 레포의 지난 브랜치 글을 흐리게 보여 칩 폭이 튀지 않게 한다. 다른 레포 것은 쓰지 않는다(UX-173). 앱을 껐다 켜면 잊는다.
     */
    private val gits = mutableMapOf<String, RepoGit>()

    fun lastGit(rid: String): RepoGit? = gits[rid]

    fun keepGit(rid: String, g: RepoGit) {
        gits[rid] = g
    }

    companion object {
        /** 고른 것을 기억하는 시간(초) — 서버 DRAFT_TTL과 같다. 처음 고른 때부터 센다. */
        const val PICKS_TTL = 6 * 3600.0
    }
}

/** 새 세션 화면에서 고른 에이전트·모델·노력(""= 기본)·새 worktree. [at]은 처음 고른 때(초). */
data class NewPicks(val agent: String, val model: String = "", val effort: String = "", val worktree: Boolean = false, val at: Double = 0.0)
