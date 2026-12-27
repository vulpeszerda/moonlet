package com.stellaforge.moonlet.ui.novel

import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import com.stellaforge.moonlet.core.network.ApiException
import com.stellaforge.moonlet.core.novel.NovelEpisode
import com.stellaforge.moonlet.core.novel.NovelMarkBody
import com.stellaforge.moonlet.core.novel.NovelPlace
import com.stellaforge.moonlet.core.novel.NovelPlaceBody
import com.stellaforge.moonlet.core.novel.NovelSource
import com.stellaforge.moonlet.core.novel.NovelWork
import com.stellaforge.moonlet.core.novel.findPlace
import com.stellaforge.moonlet.core.novel.snipAt
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock

/** 쪽 넘김에서만 쓰는 자리: [LAST_PAGE]는 그 화의 마지막 쪽(어디인지는 화면이 잰다), [TAIL]은 마지막 쪽을 넘긴 자리(다음 화를 기다리거나 끝). */
internal enum class Edge { NONE, LAST_PAGE, TAIL }

/** 지금 읽는 자리: [n]화 본문의 [pos]번째 글자. */
internal data class At(val n: Int, val pos: Int = 0, val edge: Edge = Edge.NONE)

/** 받아 둔 화 하나. 화 글은 창이 열린 동안 바꾸지 않는다 — 읽는 중에 고쳐진 화가 눈앞에서 바뀌지 않게. */
internal class Chapter(val episode: NovelEpisode, raw: String) {
    val n: Int get() = episode.n
    val body: String = raw.trimEnd()

    /** 본문 첫 줄이 이미 "24화 …"면 화 제목을 따로 붙이지 않는다. */
    val titled: Boolean = !opensWithTitle(body, episode.n)
    val head: String = if (titled) episode.label + "\n\n" else ""

    /** 쪽 넘김이 쪽으로 나누는 글 = 화 제목 + 본문. */
    val page: String = head + body
    fun toPage(pos: Int): Int = if (pos <= 0) 0 else pos + head.length
    fun toBody(pagePos: Int): Int = (pagePos - head.length).coerceAtLeast(0)

    /** 본문에 든 제 제목 줄의 끝(없으면 0) — 그 줄을 화 제목처럼 굵게 그린다. */
    val ownTitle: Int = if (titled) 0 else body.indexOfFirst { !it.isWhitespace() }.let { from -> body.indexOf('\n', from).let { if (it < 0) body.length else it } }

    /** [page]의 앞에서 굵게 그릴 글자 수. */
    val bold: Int get() = if (titled) head.length else ownTitle

    /** 스크롤이 한 줄씩 그리는 문단: (본문 안 시작, 글). */
    val lines: List<Pair<Int, String>> by lazy {
        var at = 0
        body.split('\n').map { l -> (at to l).also { at += l.length + 1 } }
    }
}

internal fun opensWithTitle(body: String, n: Int): Boolean {
    val line = body.lineSequence().firstOrNull { it.isNotBlank() }?.trim() ?: return false
    return line.length <= 60 && Regex("^[\\[<(#]*\\s*(제\\s*)?0*$n\\s*화(?![가-힣])").containsMatchIn(line)
}

/**
 * 작품 하나를 이어 읽는 상태(LEADER-1507 "파일이 아니라 작품을 연다"). 화는 하나씩 받고, 끝에 가까우면 다음 화를,
 * 처음에 가까우면 앞 화를 미리 받는다. 사람이 자리를 옮긴 뒤에만([touched]) 자리를 저장한다 — 열어만 둔 기기가 다른 기기의 자리를 덮지 않게.
 * [scope]는 화면의 수명(받기), [work]는 화면이 닫혀도 이어지는 수명(저장).
 */
internal class NovelBook(
    private val source: NovelSource,
    val id: String,
    /** 화 목록에서 고른 화. null이면 읽던 자리. */
    private val first: Int?,
    private val scope: CoroutineScope,
    private val work: CoroutineScope,
    private val onError: (ApiException) -> Unit = {},
) {
    var info by mutableStateOf<NovelWork?>(null)
        private set
    var error by mutableStateOf<String?>(null)
        private set
    val chapters = mutableStateMapOf<Int, Chapter>()
    val failed = mutableStateMapOf<Int, String>()
    var at by mutableStateOf(At(0))
        private set

    /** 이음 없이 건너뛴 횟수(화 목록·찾기·진행 막대·책갈피). 화면은 이것이 바뀌면 [at]으로 새로 맞춘다. */
    var jump by mutableStateOf(0)
        private set

    /** 마지막 화의 끝이 화면에 보인다. */
    var ended by mutableStateOf(false)
        private set
    var done by mutableStateOf<Set<Int>>(emptySet())
        private set
    var marks by mutableStateOf<List<NovelPlace>>(emptyList())
        private set

    /** 스크롤이 이어 그리는 화들의 기준(이 화에서 앞뒤로 끊기지 않고 받은 데까지). */
    var anchor by mutableStateOf(0)
        private set
    private var touched = false
    private var opening = false
    private var pending: NovelPlace? = null
    private val loading = HashSet<Int>()
    private val saving = Mutex()
    private var saved: NovelPlaceBody? = null

    val episodes: List<NovelEpisode> get() = info?.episodes.orEmpty()
    val chapter: Chapter? get() = chapters[at.n]
    fun next(n: Int): Int? = episodes.firstOrNull { it.n > n }?.n
    fun prev(n: Int): Int? = episodes.lastOrNull { it.n < n }?.n
    fun label(n: Int): String = (chapters[n]?.episode ?: episodes.firstOrNull { it.n == n })?.label ?: "${n}화"

    /** 지금 화의 몇 %. 서버 목록의 "23화 41%"와 같은 셈(자리 / 글자 수)이다. */
    val percent: Int
        get() {
            val len = chapter?.body?.length ?: return 0
            return if (ended || at.edge == Edge.TAIL) 100 else if (len == 0) 0 else (at.pos.toLong() * 100 / len).toInt().coerceIn(0, 100)
        }

    fun open() {
        if (opening || info != null) return
        opening = true
        error = null
        scope.launch {
            try {
                val w = source.work(id)
                if (w.episodes.isEmpty()) throw ApiException(404, "이 소설을 찾지 못했어요")
                val pick = first?.let { f -> w.episodes.firstOrNull { it.n >= f } ?: w.episodes.last() }?.n
                info = w
                done = w.done.toSet()
                marks = w.marks
                // 고른 화가 읽던 화면 읽던 자리로, 다 읽은 화면 처음부터
                go(if (pick == null || pick == w.place.n && w.started && !w.place.atEnd) w.place else NovelPlace(pick), user = false)
            } catch (e: ApiException) {
                onError(e)
                error = e.message
            } finally {
                opening = false
            }
        }
    }

    /** [place]로 건너뛴다. 아직 안 받은 화면 받은 뒤에 자리를 찾는다. */
    fun go(place: NovelPlace, user: Boolean = true) {
        if (user) touched = true
        ended = false
        val ch = chapters[place.n]
        at = At(place.n, ch?.let { findPlace(it.body, place) } ?: 0, if (place.atEnd) Edge.TAIL else Edge.NONE)
        pending = place.takeIf { ch == null }
        anchor = place.n
        jump++
        if (ch == null) load(place.n, force = true)
    }

    /** 읽기 창 밖(본창의 화 목록)에서 고른 횟수. 읽기 화면은 이것이 바뀌면 막대·시트·찾기를 닫는다 — 제 화 목록에서 고른 것과 같게. */
    var picks by mutableStateOf(0)
        private set

    fun pick(n: Int) {
        picks++
        go(NovelPlace(n))
        if (episodes.none { it.n == n }) refresh() // 창을 연 뒤 새로 나온 화
    }

    /** 화 하나를 받는다. 실패한 화는 [force](사람이 [다시])일 때만 다시 받는다. */
    fun load(n: Int, force: Boolean = false) {
        if (n in chapters || n in loading || (n in failed && !force)) return
        loading += n
        failed -= n
        scope.launch {
            try {
                val t = source.text(id, n)
                val ch = Chapter(NovelEpisode(n, t.title), t.text)
                chapters[n] = ch
                pending?.takeIf { it.n == n && at.n == n }?.let {
                    pending = null
                    at = at.copy(pos = findPlace(ch.body, it))
                    jump++
                }
            } catch (e: ApiException) {
                onError(e)
                failed[n] = e.message
            } finally {
                loading -= n
            }
        }
    }

    /** 앞뒤 화를 미리 받는다 — 끝에 가까우면 다음 화, 처음에 가까우면 앞 화. */
    fun loadNear() {
        val len = chapter?.body?.length ?: return
        if (at.pos * 2L >= len || at.edge != Edge.NONE) next(at.n)?.let { load(it) }
        if (at.pos * 5L <= len) prev(at.n)?.let { load(it) }
    }

    /** 스크롤: 맨 위에 보이는 줄이 [n]화 [pos]. 앞으로 지나친 화는 다 읽은 것으로 친다. [tail]: 마지막 화의 끝이 보인다. */
    fun scrolled(n: Int, pos: Int, tail: Boolean) {
        touched = true
        if (n > at.n) done = done + episodes.filter { it.n in at.n until n }.map { it.n }
        if (tail) done = done + n
        ended = tail
        at = At(n, pos)
    }

    /** 쪽 넘김: 이미 받은 자리로. */
    fun turn(to: At) {
        touched = true
        ended = false
        at = to
    }

    /** 쪽 넘김: 마지막 쪽 다음 → 다음 화 첫 쪽. 아직 없으면 [Edge.TAIL]에서 기다린다. */
    fun advance() {
        val from = at.n
        val nx = next(from)
        turn(if (nx != null && nx in chapters) At(nx) else at.copy(edge = Edge.TAIL))
        done = done + from
        if (nx != null) load(nx, force = true)
    }

    /** 쪽 넘김: 첫 쪽 앞 → 앞 화 마지막 쪽. */
    fun retreat() {
        val p = prev(at.n) ?: return
        turn(At(p, 0, Edge.LAST_PAGE))
        load(p, force = true)
    }

    /** 화면이 쪽 처음에 맞춘 자리. 사람이 옮긴 것이 아니라 [touched]는 그대로다. */
    fun align(pos: Int) {
        at = At(at.n, pos)
    }

    /** 쪽 넘김: 지금 쪽이 마지막 화의 마지막 쪽인가. */
    fun lastPage(on: Boolean) {
        ended = on
        if (on && touched) done = done + at.n
    }

    /** 마지막 화 끝에 닿으면 목록을 다시 물어 새 화가 있으면 이어 받는다. */
    fun refresh() {
        scope.launch {
            try {
                val got = source.work(id)
                info = info?.copy(episodes = got.episodes)
                next(at.n)?.let { load(it, force = true) }
            } catch (e: ApiException) {
                onError(e) // 조용히 — 다음에 끝에 닿을 때 다시 묻는다
            }
        }
    }

    private fun place(): NovelPlaceBody? {
        val body = chapter?.body ?: return null
        if (pending != null || at.edge == Edge.LAST_PAGE) return null
        val finished = (ended || at.edge == Edge.TAIL) && next(at.n) == null
        val pos = if (finished) body.length else at.pos.coerceIn(0, (body.length - 1).coerceAtLeast(0))
        return NovelPlaceBody(at.n, pos, if (finished) "" else snipAt(body, pos), body.length, done.sorted())
    }

    /** 자리를 저장한다. 사람이 옮기지 않았거나 이미 저장한 자리면 아무 일도 안 한다. 실패하면 다음 저장 때 다시 간다. */
    suspend fun save() {
        if (!touched) return
        saving.withLock {
            val body = place()?.takeIf { it != saved } ?: return
            try {
                source.savePlace(id, body)
                saved = body
            } catch (e: ApiException) {
                onError(e)
            }
        }
    }

    fun saveLater() {
        work.launch { save() }
    }

    /** 지금 화의 책갈피가 글 어디에 있나(고쳐진 글이면 다시 찾은 자리). */
    fun marksHere(): List<Pair<NovelPlace, Int>> = chapter?.let { ch -> marks.filter { it.n == ch.n }.map { it to findPlace(ch.body, it) } }.orEmpty()

    /** 지금 보이는 [from] 이상 [to] 미만에 책갈피가 있으면 빼고, 없으면 [from]에 찍는다. */
    fun toggleMark(from: Int, to: Int) {
        val body = chapter?.body ?: return
        val here = marksHere().filter { it.second in from until maxOf(to, from + 1) }.map { it.first }
        val before = marks
        val changes = if (here.isNotEmpty()) here.map { it to false } else listOf(NovelPlace(at.n, from, snipAt(body, from), body.length) to true)
        marks = if (here.isNotEmpty()) marks - here.toSet() else (marks + changes.map { it.first }).sortedWith(compareBy({ it.n }, { it.pos }))
        work.launch {
            try {
                changes.forEach { (m, on) -> marks = source.mark(id, NovelMarkBody(m.n, m.pos, m.snip, m.len, on)) }
            } catch (e: ApiException) {
                onError(e)
                marks = before
            }
        }
    }
}
