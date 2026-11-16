package com.stellaforge.moonlet.core.griffin

import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow

/**
 * 서버 목록을 그대로 받아 그리는 목록(보관함·옛 서버의 홈·세션 목록)이 함께 쓰는, 아직 서버가 모르는 변경(UX-156 낙관적 업데이트, #581).
 * 계정 하나에 하나([GriffinData.rows]) — 같은 세션을 보이는 목록이 여럿이어도 변경은 여기 한 번만 두고, 목록마다 자기 서버 줄에 얹어 그린다
 * ([rows]·[repos]). 화면끼리 서로 찾아 고치지 않는다.
 *
 * 받기 차례 번호는 모든 목록이 함께 센다([begin]). 변경은 동작이 끝난 뒤([Mark.done]) 시작한 받기를 그 목록이 받으면 그 목록에서는 서버를 따른다
 * — 그 전에 시작한 늦은 받기는 변경을 덮지 않는다. 동작이 실패하면 [Mark.undo].
 */
class GriffinRowChanges {
    private val _state = MutableStateFlow<List<Mark>>(emptyList())

    /** 지금 변경들(먼저 한 것부터). */
    val state: StateFlow<List<Mark>> = _state.asStateFlow()

    /** 시작한 받기 수(모든 목록 합). */
    private var started = 0

    /** 목록이 서버 목록 받기를 시작한다 — 그 받기의 차례 번호. 받은 목록과 함께 [rows]·[repos]의 seen으로 준다. */
    fun begin(): Int = ++started

    internal enum class Kind { Hide, Show, Title, DropRepo }

    /**
     * 변경 하나. [archive]는 보관함 목록(true)과 열린 목록(false) 중 어느 쪽 줄을 빼는지(Hide). [where]는 얹을 목록(r·b, 홈은 빈 것 — Show)
     * 또는 뺀 목록(Hide — 되돌리기가 같은 목록에 다시 얹는다). [before]는 그 줄 아래 줄 번호(같은 자리에 다시 얹기).
     */
    inner class Mark internal constructor(
        internal val kind: Kind,
        val sid: Int,
        internal val row: SessionRow? = null,
        internal val where: Map<String, String> = emptyMap(),
        internal val archive: Boolean = false,
        internal val before: Int? = null,
        internal val title: String? = null,
    ) {
        internal var after = Int.MAX_VALUE
            private set

        /** 서버 동작이 끝났다 — 이제부터 시작하는 받기의 답이 맞다. */
        fun done() = apply { after = started + 1 }

        /** 동작이 실패했다 — 변경을 걷는다. */
        fun undo() {
            if (this in _state.value) _state.value = _state.value - this
        }

        /** [seen]번째 받기로 그린 목록에 아직 얹나. */
        internal fun live(seen: Int) = seen < after
    }

    private fun add(m: Mark): Mark {
        val keep = _state.value.filterNot { o ->
            o.sid == m.sid && when (m.kind) {
                Kind.Show -> o.kind == Kind.Show && o.where == m.where || o.kind == Kind.Hide && !o.archive
                Kind.Hide -> o.kind == Kind.Hide && o.archive == m.archive || o.kind == Kind.Show && !m.archive
                else -> o.kind == m.kind
            }
        }
        // 끝난 지 오래된 변경은 버린다(목록마다 다시 받았으면 더 쓰지 않는다)
        val done = keep.filter { it.after != Int.MAX_VALUE }
        _state.value = (if (done.size > KEEP) keep - done.take(done.size - KEEP).toSet() else keep) + m
        return m
    }

    /** 줄을 뺀다 — 열린 목록에서 보관하기([archive] false, [where]·[before]는 되돌리기 자리) 또는 보관함에서 다시 시작([archive] true). */
    fun hide(row: SessionRow, archive: Boolean, where: Map<String, String> = emptyMap(), before: Int? = null): Mark =
        add(Mark(Kind.Hide, row.id, row, where, archive, before))

    /** 열린 목록 [where](r·b, 홈은 빈 것)에 줄을 먼저 얹는다 — 새 세션이 열림 · 보관함 [다시 시작]. [before] 줄 위, 없으면 맨 위. */
    fun show(row: SessionRow, where: Map<String, String>, before: Int? = null): Mark = add(Mark(Kind.Show, row.id, row, where, before = before))

    /** 보관하기로 뺀 줄을 뺀 목록의 같은 자리에 다시 얹는다(알림의 되돌리기). 뺀 적이 없으면 null. */
    fun reshow(sid: Int): Mark? =
        _state.value.lastOrNull { it.kind == Kind.Hide && !it.archive && it.sid == sid }?.let { show(it.row!!, it.where, it.before) }

    /** 제목을 먼저 바꾼다(UX-161). */
    fun retitle(sid: Int, title: String): Mark = add(Mark(Kind.Title, sid, title = title))

    /** 레포 줄을 먼저 뺀다(LEADER-791). */
    fun dropRepo(rid: Int): Mark = add(Mark(Kind.DropRepo, rid))

    /** 얹었는데 [seen]번째 받기의 서버 줄([sessions])에 아직 없는 줄 — [⋮]는 서버 줄이 올 때까지 쓰지 않는다. */
    fun unsynced(marks: List<Mark>, sid: Int, sessions: List<SessionRow>, seen: Int): Boolean =
        marks.any { it.kind == Kind.Show && it.sid == sid && it.live(seen) } && sessions.none { it.id == sid }

    /** 로그아웃 — 비운다. 그 전 동작의 늦은 [Mark.done]·[Mark.undo]는 아무것도 바꾸지 않는다. */
    fun clear() {
        _state.value = emptyList()
    }

    companion object {
        /** 끝난 변경을 남겨 두는 수(되돌리기·아직 다시 받지 않은 목록용). */
        private const val KEEP = 64

        /**
         * [params] 목록이 [seen]번째 받기로 받은 서버 줄 [sessions]에 [marks]를 얹은 것: 뺀 줄 빼고 + 얹은 줄(서버에 아직 없는 것 — [Mark.before] 줄 위,
         * 없으면 맨 위, 나중 것이 위) + 바꾼 제목.
         */
        fun rows(marks: List<GriffinRowChanges.Mark>, sessions: List<SessionRow>, params: Map<String, String>, seen: Int): List<SessionRow> {
            val live = marks.filter { it.live(seen) }
            if (live.isEmpty()) return sessions
            val archive = "archive" in params
            val where = params - "archive"
            val hidden = live.filter { it.kind == Kind.Hide && it.archive == archive }.map { it.sid }.toSet()
            val out = sessions.filter { it.id !in hidden }.toMutableList()
            if (!archive) live.filter { m -> m.kind == Kind.Show && m.where == where && sessions.none { it.id == m.sid } }.forEach { m ->
                out.add(m.before?.let { b -> out.indexOfFirst { it.id == b } }?.takeIf { it >= 0 } ?: 0, m.row!!)
            }
            val titles = live.filter { it.kind == Kind.Title }.associate { it.sid to it.title!! }
            return if (titles.isEmpty()) out else out.map { s -> titles[s.id]?.let { s.copy(title = it) } ?: s }
        }

        /** 서버 레포 줄 [repos]에서 먼저 뺀 것을 뺀 것. */
        fun repos(marks: List<GriffinRowChanges.Mark>, repos: List<RepoRow>, seen: Int): List<RepoRow> {
            val gone = marks.filter { it.kind == Kind.DropRepo && it.live(seen) }.map { it.sid }.toSet()
            return if (gone.isEmpty()) repos else repos.filter { it.id !in gone }
        }
    }
}
