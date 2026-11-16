package com.stellaforge.moonlet.ui.griffin

import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Text
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.derivedStateOf
import kotlin.time.Clock
import kotlin.time.ExperimentalTime
import androidx.compose.runtime.Stable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.runtime.snapshots.Snapshot
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.platform.LocalClipboardManager
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.core.griffin.GriffinData
import com.stellaforge.moonlet.core.griffin.GriffinDo
import com.stellaforge.moonlet.core.griffin.GriffinList
import com.stellaforge.moonlet.core.griffin.GriffinRepository
import com.stellaforge.moonlet.core.griffin.GriffinSummary
import com.stellaforge.moonlet.core.griffin.ListAction
import com.stellaforge.moonlet.core.griffin.RepoRow
import com.stellaforge.moonlet.core.griffin.SessionRow
import com.stellaforge.moonlet.core.griffin.SheetItem
import com.stellaforge.moonlet.core.network.ApiException
import com.stellaforge.moonlet.core.ui.DEFAULT_SKELETON
import com.stellaforge.moonlet.core.ui.ServerUiRepository
import com.stellaforge.moonlet.ui.common.LocalBottomBarInset
import com.stellaforge.moonlet.ui.common.LocalSnackbar
import com.stellaforge.moonlet.ui.common.LocalTopBarInset
import com.stellaforge.moonlet.ui.common.ScreenContentPadding
import com.stellaforge.moonlet.ui.common.ScreenScaffold
import com.stellaforge.moonlet.ui.common.ScreenSide
import com.stellaforge.moonlet.ui.common.scrolledState
import com.stellaforge.moonlet.ui.components.EmptyState
import com.stellaforge.moonlet.ui.components.FloatingAction
import com.stellaforge.moonlet.ui.components.ListRow
import com.stellaforge.moonlet.ui.components.SwipeRow
import com.stellaforge.moonlet.ui.components.MoonletButton
import com.stellaforge.moonlet.ui.components.ButtonVariant
import com.stellaforge.moonlet.ui.components.Segmented
import com.stellaforge.moonlet.ui.components.StatusIndicator
import com.stellaforge.moonlet.ui.components.StatusStyle
import com.stellaforge.moonlet.ui.components.bleed
import com.stellaforge.moonlet.ui.components.listGroupItems
import com.stellaforge.moonlet.ui.components.showUndo
import com.stellaforge.moonlet.ui.sdui.BottomSheet
import com.stellaforge.moonlet.ui.sdui.SEARCH_DELAY_MS
import com.stellaforge.moonlet.ui.sdui.ScreenSearch
import com.stellaforge.moonlet.ui.sdui.ScreenSearchState
import com.stellaforge.moonlet.ui.sdui.SearchFilter
import com.stellaforge.moonlet.ui.sdui.SearchHits
import com.stellaforge.moonlet.ui.sdui.SheetFrame
import com.stellaforge.moonlet.ui.sdui.SkeletonBody
import com.stellaforge.moonlet.ui.sdui.copyNotice
import com.stellaforge.moonlet.ui.sdui.highlightWords
import com.stellaforge.moonlet.ui.sdui.searchBottom
import com.stellaforge.moonlet.ui.sdui.str
import com.stellaforge.moonlet.ui.sdui.type
import com.stellaforge.moonlet.ui.theme.Inset
import com.stellaforge.moonlet.ui.theme.MoonletIcons
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.theme.Space
import com.stellaforge.moonlet.ui.theme.keepWords
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.receiveAsFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withTimeoutOrNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive

/** 알파의 레포 목록 route — 앱이 SDUI 대신 [GriffinListScreen]으로 그린다(LEADER-724 4). 옛 앱·기존 그리핀은 같은 route를 SDUI로 받는다. */
internal const val GRIFFIN_HOME_ROUTE = "admin.cc"

/** 알파의 세션 목록 route(r=레포 또는 b=레포 없는 backend). */
internal const val GRIFFIN_REPO_ROUTE = "admin.cc/repo"

/** 알파의 보관함 route(r·b로 거름, 없으면 모두 — DV-804). */
internal const val GRIFFIN_ARCHIVE_ROUTE = "admin.cc/archive"

/**
 * 이 route를 알파가 네이티브 목록으로 그리면 목록 데이터를 물을 params(보관함은 archive=1을 더한다), 아니면 null.
 * 레포 목록 · 세션 목록(r 또는 b) · 보관함.
 */
internal fun griffinListParams(route: String, params: Map<String, String>): Map<String, String>? {
    val where = params.filterKeys { it == "r" || it == "b" }
    return when (route) {
        GRIFFIN_HOME_ROUTE -> emptyMap()
        GRIFFIN_REPO_ROUTE -> where.takeIf { it.isNotEmpty() }
        GRIFFIN_ARCHIVE_ROUTE -> where + ("archive" to "1")
        else -> null
    }
}

/** 목록 화면의 할 일(화면 틀이 띄운다). */
internal sealed interface GriffinListEvent {
    data class Toast(val message: String, val undoLabel: String? = null, val undo: GriffinDo? = null, val sid: Int? = null) : GriffinListEvent
    /** 동작 뒤 열 화면(보관함 [다시 시작] → 그 대화). */
    data class Open(val action: GriffinDo) : GriffinListEvent
}

/** 서버에 묻기 전에 먼저 바꾼 것 하나 — 동작이 끝나면 [done], 실패하면 [undo]. */
internal interface Guess {
    fun done()
    fun undo()
}

private class StoreGuess(val change: GriffinData.Change) : Guess {
    override fun done() {
        change.done()
    }

    override fun undo() = change.undo()
}

/**
 * 알파 목록 하나의 상태(LEADER-724 4). 화면 스택의 그 화면(UiEntry)에 붙어 있어 다른 탭에 갔다 와도 거른 글·스크롤이 남는다.
 * 홈·세션 목록은 앱 그리핀 저장소([store], DV-928)를 읽어 줄을 만든다([griffinListFrom]) — 다른 세션이 턴을 돌아도 목록을 다시 받지 않고,
 * 바뀐 세션 줄만 웹소켓 cc 이벤트로 고쳐진다. 먼저 바꾸기(보관·다시 시작·제목·레포 빼기)도 저장소에 둔다.
 * 보관함과 이 길을 모르는 옛 서버는 서버 `cc_view.archived`·`home`·`sessions`를 받고, 웹소켓 ui 주제 알림에 다시 받는다([run]).
 */
@Stable
internal class GriffinListState(
    private val repo: GriffinRepository,
    val params: Map<String, String>,
    private val scope: CoroutineScope,
    private val onError: (ApiException) -> Unit = {},
    /** 같은 메뉴 스택의 다른 목록 상태들(보관함 [다시 시작] → 그 세션 목록에 줄을 다시 얹는다 — 옛 길). */
    private val peers: () -> List<GriffinListState> = { emptyList() },
    private val store: GriffinData? = null,
    /** 줄 글의 '지금'(초) — 마지막 활동 글(방금·N분 전). 시험은 고정한다. */
    @OptIn(ExperimentalTime::class)
    private val now: () -> Double = { Clock.System.now().toEpochMilliseconds() / 1000.0 },
    /** 이미 누른 서버 동작(보관·레포 빼기)의 수명(메뉴 스택) — 화면이 빠져도 응답까지 둔다(끊으면 서버는 했는데 줄만 되살아난다). 조회는 [scope], #582. */
    private val work: CoroutineScope = scope,
) {
    /** 서버에서 받은 목록(보관함·옛 서버). */
    private var fetched by mutableStateOf<GriffinList?>(null)

    /** 저장소 값(저장소가 바뀌면 [run]이 맞춘다). */
    private var shared by mutableStateOf(store?.state?.value)
    private var clock by mutableStateOf(now())

    /** 저장소로 그린다 — 보관함이 아니고 저장소가 세션 요약을 든다(이 길을 아는 서버). */
    private val fromStore: Boolean get() = !archive && shared?.sessions != null

    private val built by derivedStateOf { shared?.takeIf { fromStore }?.let { griffinListFrom(it, params, clock) } }

    val data: GriffinList? get() = if (fromStore) built else fetched
    var error by mutableStateOf<String?>(null)
        private set
    var loading by mutableStateOf(false)
        private set

    /** 세션 목록 왼쪽 아래 거르기(SDUI 화면 search와 같은 부품·같은 모양). */
    val search = ScreenSearchState()

    /**
     * 홈의 고른 탭([HOME_RECENT] 최근 대화 · [HOME_REPOS] 레포, LEADER-776). 이 상태가 스택의 화면에 붙어 있어 레포를 열었다 돌아와도 그대로고,
     * 그리핀을 처음 열면(새 상태) 최근 대화다. 두 탭 데이터는 한 응답에 다 와서 바꿀 때 서버에 묻지 않는다.
     */
    var tab by mutableStateOf(HOME_RECENT)

    /** 누른 줄 동작(세션 번호:이름) → 응답을 기다리는 중. */
    val busy = mutableStateMapOf<String, Boolean>()

    private val _events = Channel<GriffinListEvent>(Channel.BUFFERED)
    val events: Flow<GriffinListEvent> = _events.receiveAsFlow()

    fun toast(message: String) {
        _events.trySend(GriffinListEvent.Toast(message))
    }

    private val fetching = Mutex()
    private val wake = Channel<Unit>(Channel.CONFLATED)

    /** 받는다: 홈·세션 목록은 저장소를 다시 받고(옛 서버면 아래 옛 길로), 보관함은 서버 목록을. */
    suspend fun load(quiet: Boolean = true) = fetching.withLock {
        if (!quiet) loading = true
        try {
            if (store != null && !archive && !store.unsupported) {
                store.refresh()
                shared = store.state.value
                clock = now()
                if (fromStore) {
                    error = null
                    return@withLock
                }
            }
            val seq = ++started
            val got = repo.list(params)
            settle(got, seq)
            fetched = got
            error = null
        } catch (e: CancellationException) {
            throw e
        } catch (e: ApiException) {
            onError(e)
            if (data == null) error = e.message
        } finally {
            if (!quiet) loading = false
        }
    }

    /**
     * 화면이 보이는 동안. 저장소로 그리면: 저장소가 비었을 때만 받고(차 있으면 웹소켓 이벤트가 맞춰 둔다), 저장소가 바뀌면 다시 그린다.
     * 그리핀 알림(admin.cc)에는 다시 받지 않는다. 마지막 활동 글은 [CLOCK_TICK_MS]마다, 엔진이 꺼져 있으면 3초마다 다시 받는다.
     * 옛 길이면: 처음 받고, 목록 주제(admin.cc) 알림이 오면 다시 받는다. refresh(초)가 있으면 그동안 알림이 없을 때도.
     */
    suspend fun run(invalidations: Flow<Set<String>>) = coroutineScope {
        var loaded = false
        if (store != null && !archive) {
            shared = store.state.value
            if (!fromStore) {
                load(quiet = data != null)
                loaded = true
            }
            if (fromStore) {
                launch {
                    store.state.collect {
                        shared = it
                        clock = now()
                    }
                }
                while (true) {
                    val off = shared?.off == true
                    delay(if (off) RECONNECT_MS else CLOCK_TICK_MS)
                    clock = now()
                    if (off) load()
                }
            }
        }
        val pending = mutableSetOf<String>()
        launch {
            invalidations.collect { topics ->
                pending += topics
                wake.trySend(Unit)
            }
        }
        if (!loaded) load(quiet = data != null)
        while (true) {
            val every = data?.refresh?.takeIf { it > 0 }
            val woke = if (every == null) {
                wake.receive()
                true
            } else {
                withTimeoutOrNull(every * 1000L) { wake.receive() } != null
            }
            val topics = pending.toSet().also { pending.clear() }
            val mine = data?.topics.orEmpty()
            if (!woke || ServerUiRepository.ALL_TOPICS in topics || mine.any { it in topics }) load()
        }
    }

    /** 대화 내용 찾기(SDUI DV-577과 같은 엔진 찾기). 결과는 거르기 상태에 — 거르는 낱말이 바뀌면 그 낱말로 다시 묻는다. */
    suspend fun find(q: String): Map<String, String>? = try {
        repo.list(params, q).hits
    } catch (e: CancellationException) {
        throw e
    } catch (e: ApiException) {
        onError(e)
        null
    }

    /**
     * 옛 길(보관함·옛 서버)에서 서버가 아직 모르는 변경 하나(UX-156 낙관적 업데이트) — 맨 위에 얹은 줄([adds]), 뺀 줄([hides]) 또는 제목을 바꾼 줄([titles], UX-161).
     * 서버 목록이 그 변경을 담으면 지운다(key가 같아 줄은 그대로, 내용만 서버 것). 동작이 끝난 뒤 시작한 받기([after]번째부터)가
     * 그 변경을 담지 않으면 서버를 따른다. 동작이 실패하면 [undo]로 되돌린다. 저장소로 그리는 목록은 같은 일을 저장소의 [GriffinData.Change]가 한다.
     */
    inner class Pending(val row: SessionRow, val before: Int? = null) : Guess {
        var after = Int.MAX_VALUE
            private set

        /** 서버 동작이 끝났다 — 이제부터 시작하는 받기의 답이 맞다. */
        override fun done() {
            after = started + 1
        }

        override fun undo() {
            adds.remove(this)
            if (hides[row.id] === this) hides.remove(row.id)
            if (titles[row.id] === this) titles.remove(row.id)
        }
    }

    private val adds = mutableStateListOf<Pending>()
    private val hides = mutableStateMapOf<Int, Pending>()
    private val titles = mutableStateMapOf<Int, Pending>()

    /** 보관하기로 뺀 줄과 그 아래 줄 번호 — 되돌리기가 그 줄을 같은 자리에 다시 얹는다. */
    private val archived = mutableMapOf<Int, Pair<SessionRow, Int?>>()

    /** 저장소로 그리는 목록에서 보관하기로 뺀 세션의 요약 — 되돌리기가 다시 얹는다(마지막 활동 순이라 같은 자리). */
    private val archivedSummaries = mutableMapOf<Int, GriffinSummary>()

    /** 시작한 받기 수(받기 하나의 차례 번호). */
    private var started = 0

    /** 이 목록이 거르는 레포(r) 또는 backend(b). 보관함 표시(archive)는 뺀다. */
    private val where: Map<String, String> get() = params - "archive"

    private val archive get() = "archive" in params

    /** 그리는 세션 줄 = 서버 줄(뺀 것 빼고) + 얹은 줄(서버에 아직 없는 것 — [Pending.before] 줄 위, 없으면 맨 위). 제목을 바꾼 줄은 새 제목으로. */
    fun rows(d: GriffinList): List<SessionRow> {
        if (fromStore) return d.sessions // 먼저 바꾼 것은 저장소가 이미 얹었다
        val out = d.sessions.filter { it.id !in hides }.toMutableList()
        adds.asReversed().filter { p -> d.sessions.none { it.id == p.row.id } }.forEach { p ->
            out.add(p.before?.let { b -> out.indexOfFirst { it.id == b } }?.takeIf { it >= 0 } ?: 0, p.row)
        }
        return if (titles.isEmpty()) out else out.map { s -> titles[s.id]?.let { s.copy(title = it.row.title) } ?: s }
    }

    /**
     * 제목 바꾸기 화면이 [저장]을 눌렀다(UX-161) — 서버 답 전에 이 목록의 그 줄 제목을 [title]로 바꾼다.
     * 서버 동작이 끝나면 [Pending.done], 실패하면 [Pending.undo](옛 제목으로). 이 목록에 그 줄이 없으면 null.
     */
    fun renamed(sid: Int, title: String): Guess? {
        if (fromStore) return store?.retitle(sid, title)?.let(::StoreGuess)
        val row = data?.let(::rows)?.firstOrNull { it.id == sid } ?: return null
        return Pending(row.copy(title = title)).also { titles[sid] = it }
    }

    /** 얹었는데 서버 목록에 아직 없는 줄 — [⋮]는 서버 줄이 올 때까지 쓰지 않는다. */
    fun unsynced(sid: Int): Boolean =
        if (fromStore) store?.unsynced(sid) == true else adds.any { it.row.id == sid } && data?.sessions.orEmpty().none { it.id == sid }

    private fun show(row: SessionRow, before: Int? = null): Pending {
        hides.remove(row.id)
        adds.removeAll { it.row.id == row.id }
        return Pending(row, before).also { adds.add(0, it) }
    }

    private fun hide(row: SessionRow): Pending = Pending(row).also { hides[row.id] = it }

    /**
     * 새 세션 화면이 세션을 열었다(start가 그 세션 번호를 돌려줌) — 맨 위에 얹고 조용히 다시 받는다(목록이 화면에 없어도).
     * 저장소로 그리면 저장소에 얹는다(새 세션 화면이 이미 얹었으면 그대로) — 서버 줄은 cc 이벤트로 온다.
     */
    fun started(row: SessionRow) {
        val s = store
        if (fromStore && s != null) {
            if (s.shown(row.id) != null) return
            val b = params["b"]
            val rid = params["r"]?.toIntOrNull() ?: 0
            s.show(GriffinSummary(row.id, title = row.title, repoId = rid, repoName = shared?.repos?.firstOrNull { it.id == rid.toString() }?.name,
                backend = b, status = "running")).done()
            return
        }
        show(row).done()
        scope.launch { load() }
    }

    /** 동작 [name]을 서버에 묻기 전에 목록을 먼저 바꾼다. 바꾼 것(여러 목록일 수 있다)을 돌려준다. */
    private fun guess(sid: Int, name: String): List<Guess> {
        val d = data ?: return emptyList()
        val s = store?.takeIf { shared?.sessions != null }
        if (fromStore && s != null) return when (name) {
            "archive" -> {
                s.shown(sid)?.let { archivedSummaries[sid] = it }
                listOfNotNull(s.hide(sid)?.let(::StoreGuess))
            }
            "reopen" -> listOfNotNull(archivedSummaries.remove(sid)?.let { StoreGuess(s.show(it)) })
            else -> emptyList()
        }
        // 보관함 [다시 시작]: 이 목록에서 빼고, 저장소로 그리는 세션 목록에는 저장소에 얹는다(보관함 줄의 요약으로)
        if (archive && name == "reopen" && s != null) {
            val row = rows(d).firstOrNull { it.id == sid } ?: return emptyList()
            return listOf(hide(row)) + listOfNotNull(row.summary?.let { StoreGuess(s.show(it)) })
        }
        return when (name) {
            "archive" -> {
                val now = rows(d)
                val at = now.indexOfFirst { it.id == sid }.takeIf { it >= 0 } ?: return emptyList()
                archived[sid] = now[at] to now.getOrNull(at + 1)?.id
                listOf(hide(now[at]))
            }
            "reopen" -> if (archive) {
                val row = rows(d).firstOrNull { it.id == sid } ?: return emptyList()
                val back = where.takeIf { it.isNotEmpty() }?.let { w -> peers().filter { it !== this && it.params == w }.map { it.show(row) } }
                listOf(hide(row)) + back.orEmpty()
            } else archived.remove(sid)?.let { (row, below) -> listOf(show(row, below)) }.orEmpty()
            else -> emptyList()
        }
    }

    /** 조용히 다시 받는다(레포 추가 시트가 레포를 더한 뒤 — 알림을 기다리지 않고 새 줄을 바로). */
    fun reload() {
        scope.launch { load() }
    }

    /** 먼저 뺀 레포 줄(LEADER-791, UX-156과 같은 낙관적 업데이트): 레포 id → 이 차례 번호부터의 받기는 서버를 따른다(동작 중이면 MAX). */
    private val goneRepos = mutableStateMapOf<Int, Int>()

    /** 그리는 레포 줄 = 서버 줄에서 먼저 뺀 것을 뺀 것. */
    fun repoRows(d: GriffinList): List<RepoRow> = if (fromStore || goneRepos.isEmpty()) d.repos else d.repos.filter { it.id !in goneRepos }

    /**
     * 레포 줄 [⋮]의 동작 하나(목록에서 빼기 — 레포 관리 화면과 같은 SDUI 액션, [action]이 부른다). 빼기는 응답 전에 줄을 먼저 빼고,
     * 실패하면 되돌린 뒤 서버 이유(없으면 기본 글)를 알린다. 저장소로 그리면 저장소에서 빼고, 서버 줄은 cc 이벤트(repos)가 맞춘다.
     */
    fun repoOp(rid: Int, name: String, args: JsonObject, action: NewAction) {
        val key = "r$rid:$name"
        if (busy[key] == true) return
        busy[key] = true
        val guessed = name == "delete"
        val change = if (guessed && fromStore) store?.dropRepo(rid) else null
        if (guessed && change == null) goneRepos[rid] = Int.MAX_VALUE
        work.launch {
            try {
                action(name, args, emptyMap()).firstOrNull { it.type == "toast" }?.str("message")?.let { _events.send(GriffinListEvent.Toast(it)) }
                change?.done()
                if (guessed && change == null) goneRepos[rid] = started + 1
                if (change == null) load()
            } catch (e: CancellationException) {
                change?.undo()
                if (guessed) goneRepos.remove(rid)
                throw e
            } catch (e: ApiException) {
                change?.undo()
                if (guessed) goneRepos.remove(rid)
                onError(e)
                _events.send(GriffinListEvent.Toast(e.message.ifBlank { "레포를 빼지 못했어요. 다시 해 주세요" }))
            } finally {
                busy.remove(key)
            }
        }
    }

    private fun settle(got: GriffinList, seq: Int) {
        goneRepos.entries.filter { (id, after) -> seq >= after || got.repos.none { it.id == id } }.map { it.key }.forEach { goneRepos.remove(it) }
        adds.removeAll { p -> seq >= p.after || got.sessions.any { it.id == p.row.id } }
        hides.entries.filter { (id, p) -> seq >= p.after || got.sessions.none { it.id == id } }.map { it.key }.forEach { hides.remove(it) }
        titles.entries.filter { (id, p) -> seq >= p.after || got.sessions.any { it.id == id && it.title == p.row.title } }.map { it.key }
            .forEach { titles.remove(it) }
    }

    /** 밀어서 보관이 실패해 돌아온 횟수(세션별) — 바뀌면 그 줄의 밀기 상태를 새로 그려 바로 제자리로 돌린다. */
    val returned = mutableStateMapOf<Int, Int>()

    /**
     * 세션 [sid]의 동작 하나(목록 [⋮]의 보관하기 · 밀어서 보관 · 알림의 되돌리기 · 보관함의 다시 시작). 대화 화면과 같은 서버 동작을 부르고, 끝나면 목록을 다시 받는다
     * (저장소로 그리는 목록은 다시 받지 않는다 — 서버 줄은 cc 이벤트로 온다).
     * 보관하기·되돌리기·다시 시작은 응답을 기다리지 않고 줄을 먼저 빼거나 얹고(DV-877, UX-156), 실패하면 되돌린 뒤 알린다.
     */
    fun op(sid: Int, name: String, args: JsonObject) {
        val key = "$sid:$name"
        if (busy[key] == true) return
        busy[key] = true
        val guessed = guess(sid, name)
        work.launch {
            try {
                val r = repo.op(sid, name, args)
                guessed.forEach { it.done() }
                r.toast?.let { _events.send(GriffinListEvent.Toast(it, r.undo?.label, r.undo?.action, sid)) }
                r.open?.let { _events.send(GriffinListEvent.Open(it)) }
                if (!fromStore) load()
            } catch (e: CancellationException) {
                guessed.forEach { it.undo() }
                throw e
            } catch (e: ApiException) {
                if (guessed.isNotEmpty()) returned[sid] = (returned[sid] ?: 0) + 1
                guessed.forEach { it.undo() }
                onError(e)
                _events.send(GriffinListEvent.Toast(if (name == "archive") e.message.ifBlank { "보관하지 못했어요. 다시 해 주세요" } else e.message))
            } finally {
                busy.remove(key)
            }
        }
    }
}

/**
 * 알파의 레포 목록·세션 목록(LEADER-724 4 — 넓은 화면 두 칸의 왼쪽 칸). SDUI 목록(admin.cc · admin.cc/repo)과 같은 줄·같은 입구:
 * 레포 목록(홈) = 맨 위 [최근 대화 | 레포] 분할 버튼(LEADER-776, UX-154) — 최근 대화 탭은 7일 안에 활동한 열린 세션(세션 목록과 같은 줄 +
 * 아래 줄 앞 레포 이름 + "질문 N")와 떠 있는 [+ 새 대화], 레포 탭은 레포(열린 세션 수·실행 중·질문 대기·[⋮] 목록에서 빼기)와
 * 떠 있는 [+ 레포 추가](LEADER-755 → 바텀시트, LEADER-791). 상단 바 [⋮] 하나(대화·예약 작업·알파 모드 시트)는 두 탭 모두.
 * 세션 목록 = 상태 표시 · 제목 · 아래 줄 · [⋮], 상단 바에 예약 작업·보관함, 떠 있는 [+ 새 세션], 왼쪽 아래 거르기(대화 내용까지).
 * 보관함(admin.cc/archive, DV-804) = 위 안내 글 + 보관한 세션(세션 목록과 같은 줄, [⋮] 다시 시작) + 거르기.
 * 그 밖의 화면은 [onOpen]으로 연다(스택이 네이티브인지 SDUI인지 고른다). [opened]는 두 칸에서 오른쪽에 열린 화면 — 그 줄을 칠한다.
 */
@Composable
internal fun GriffinListScreen(
    state: GriffinListState,
    invalidations: Flow<Set<String>>,
    listState: LazyListState,
    title: String?,
    onBack: (() -> Unit)?,
    onOpen: (String, Map<String, String>) -> Unit,
    opened: Pair<String, Map<String, String>>? = null,
    onClose: (() -> Unit)? = null,
    onFold: (() -> Unit)? = null,
    live: Boolean = true,
) {
    if (live) LaunchedEffect(state) { state.run(invalidations) }
    val d = state.data
    val frame = LocalSnackbar.current
    val snackbar = frame?.host ?: remember { SnackbarHostState() }
    @Suppress("DEPRECATION")
    val clipboard = LocalClipboardManager.current
    var menu by remember { mutableStateOf<SessionRow?>(null) }
    var repoMenu by remember { mutableStateOf<RepoRow?>(null) }
    var homeMenu by remember { mutableStateOf(false) }
    var addingRepo by remember { mutableStateOf(false) }
    var confirm by remember { mutableStateOf<Pair<Int, GriffinDo>?>(null) }
    var repoConfirm by remember { mutableStateOf<Pair<Int, GriffinDo>?>(null) }
    val reposAction = LocalReposAction.current
    // 누르면 할 일: 화면 열기(레포 추가는 시트 — LEADER-791) · 클립보드 · 그 줄 세션의 동작(확인이 있으면 먼저 묻는다)
    val perform: (GriffinDo, Int?) -> Unit = { a, sid ->
        when {
            a.opensRepoAdd() && reposAction != null -> addingRepo = true
            a.route != null -> onOpen(a.route!!, a.params)
            a.copy != null -> {
                clipboard.setText(AnnotatedString(a.copy!!))
                copyNotice(a.message)?.let(state::toast)
            }
            a.op != null && sid != null -> if (a.confirm != null) confirm = sid to a else state.op(sid, a.op!!, a.args)
        }
    }
    LaunchedEffect(state) {
        state.events.collect { e ->
            when (e) {
                is GriffinListEvent.Toast -> launch {
                    val undo = e.undo
                    if (undo == null || e.undoLabel == null) snackbar.showSnackbar(e.message, withDismissAction = true)
                    else if (snackbar.showUndo(e.message, e.undoLabel)) perform(undo, e.sid)
                }
                is GriffinListEvent.Open -> perform(e.action, null)
            }
        }
    }
    val sessionList = state.params.isNotEmpty()
    ScreenScaffold(
        title = title ?: d?.title.orEmpty(),
        loading = state.loading,
        error = state.error,
        onBack = onBack,
        leading = onFold?.let { fold -> { IconButton(onClick = fold) { Icon(MoonletIcons.PanelClose, contentDescription = "왼쪽 칸 접기") } } },
        actions = {
            d?.actions.orEmpty().forEach { a ->
                IconButton(onClick = { a.action?.let { perform(it, null) } }, modifier = Modifier.testTag("list-action-${a.icon}")) {
                    Icon(MoonletIcons.named(a.icon) ?: MoonletIcons.ChevronRight, contentDescription = a.label)
                }
            }
            // 레포 목록은 입구를 [⋮] 하나에 모은다 — 엔진이 늘어도 상단 바 아이콘은 하나(LEADER-755)
            if (!sessionList && d != null && !d.off) {
                IconButton(onClick = { homeMenu = true }, modifier = Modifier.testTag("home-menu")) {
                    Icon(MoonletIcons.MoreVert, contentDescription = "그리핀 메뉴")
                }
            }
            onClose?.let { IconButton(onClick = it) { Icon(MoonletIcons.Close, contentDescription = "닫기") } }
        },
        scrolled = d != null && listState.scrolledState(),
        subtitle = d?.subtitle,
    ) {
        when {
            d == null -> if (state.error == null) Box(Modifier.padding(ScreenContentPadding)) { SkeletonBody(DEFAULT_SKELETON) }
            d.off -> Box(Modifier.padding(ScreenContentPadding)) { EmptyState("세션 엔진이 꺼져 있어요", icon = MoonletIcons.Terminal, error = true) }
            else -> ListBody(d, state, listState, sessionList, opened, perform, { repoMenu = it }) { menu = it }
        }
    }
    repoMenu?.let { row ->
        val close = { repoMenu = null }
        BottomSheet(close) {
            SheetFrame(row.name, close) {
                SheetCard {
                    row.menu.forEach { item ->
                        SheetRow(item, { a ->
                            close()
                            val act = a.op
                            if (act != null && reposAction != null) {
                                if (a.confirm != null) repoConfirm = row.id to a else state.repoOp(row.id, act, a.args, reposAction)
                            } else perform(a, null)
                        })
                    }
                }
            }
        }
    }
    if (addingRepo && reposAction != null) {
        RepoAddSheet(reposAction, onClose = { addingRepo = false }) { message ->
            addingRepo = false
            message?.let(state::toast)
            state.reload()
        }
    }
    menu?.let { row ->
        val close = { menu = null }
        BottomSheet(close) {
            SheetFrame(row.title, close) {
                SheetCard { row.menu.forEach { item -> SheetRow(item, { a -> close(); perform(a, row.id) }) } }
            }
        }
    }
    if (homeMenu && d != null) {
        val close = { homeMenu = false }
        BottomSheet(close) { HomeMenuSheet(d.title, d.menu, { a -> close(); perform(a, null) }, close) }
    }
    confirm?.let { (sid, a) ->
        AlertDialog(
            onDismissRequest = { confirm = null },
            text = { Text(a.confirm.orEmpty().keepWords()) },
            confirmButton = { TextButton(onClick = { confirm = null; state.op(sid, a.op!!, a.args) }) { Text("확인") } },
            dismissButton = { TextButton(onClick = { confirm = null }) { Text("취소") } },
        )
    }
    repoConfirm?.let { (rid, a) ->
        AlertDialog(
            onDismissRequest = { repoConfirm = null },
            text = { Text(a.confirm.orEmpty().keepWords()) },
            confirmButton = {
                TextButton(onClick = { repoConfirm = null; reposAction?.let { state.repoOp(rid, a.op!!, a.args, it) } }, Modifier.testTag("repo-confirm")) { Text("확인") }
            },
            dismissButton = { TextButton(onClick = { repoConfirm = null }) { Text("취소") } },
        )
    }
}

@Composable
private fun ListBody(
    d: GriffinList,
    state: GriffinListState,
    listState: LazyListState,
    sessionList: Boolean,
    opened: Pair<String, Map<String, String>>?,
    perform: (GriffinDo, Int?) -> Unit,
    openRepoMenu: (RepoRow) -> Unit,
    openMenu: (SessionRow) -> Unit,
) {
    val c = MoonletTheme.colors
    val search = state.search
    val home = !sessionList
    val recentTab = home && state.tab == HOME_RECENT
    val reposTab = home && !recentTab
    val filter = if (sessionList) search.filter else SearchFilter()
    val words = filter.words
    // 입력을 멈추면 서버에 대화 내용까지 찾기를 묻는다(SDUI 렌더러 16과 같다). 더 치면 앞 물음은 버린다.
    if (sessionList) LaunchedEffect(search.open, search.query) {
        val asked = search.words
        if (asked.isEmpty()) return@LaunchedEffect
        delay(SEARCH_DELAY_MS)
        state.find(search.query.trim())?.let { search.hits = SearchHits(asked, it) }
    }
    // 서버 줄 + 먼저 얹은 줄(새 세션)·먼저 뺀 줄(보관하기) — UX-156 낙관적 업데이트
    val shown = state.rows(d)
    val rows = if (words.isEmpty()) shown else shown.filter { s ->
        words.all { it in s.filter.lowercase() } || filter.hits[s.id.toString()] != null
    }
    // 맨 위를 보던 중 맨 위에 줄이 생기면 그 줄이 보이게 맨 위에 머문다 — LazyColumn은 key로 보던 줄을 지켜 새 줄이 위로 숨는다(UX-156)
    val head = remember { arrayOfNulls<Int>(1) }
    val first = rows.firstOrNull()?.id
    if (first != head[0]) {
        val atTop = Snapshot.withoutReadObservation { listState.firstVisibleItemIndex == 0 && listState.firstVisibleItemScrollOffset == 0 }
        if (atTop && head[0] != null) listState.requestScrollToItem(0)
        head[0] = first
    }
    val barInset = LocalBottomBarInset.current
    // 줄도 떠 있는 버튼도 화면 끝에서 Inset.PAGE — 화면 틀 안쪽 여백(ScreenSide)을 통째로 벗어난다(SDUI 목록과 같은 자리, DV-804)
    Box(Modifier.fillMaxSize().bleed(ScreenSide)) {
        LazyColumn(
            Modifier.fillMaxSize().testTag("griffin-list-rows"),
            state = listState,
            // 아래 여백은 떠 있는 버튼([+ 새 세션]·[+ 레포 추가])에 마지막 줄이 가리지 않게(LEADER-755)
            contentPadding = PaddingValues(top = LocalTopBarInset.current, bottom = barInset + 88.dp),
        ) {
            // 줄 하나가 LazyColumn 줄 하나다(key r:·s:·w:) — 생기고 빠지고 자리를 옮길 때 그 줄만 움직인다(DV-877).
            // 12dp 간격은 묶음(안내 글·제목·줄 묶음·빈 화면) 사이에만 — 줄 사이에는 구분선뿐이다.
            var blocks = 0
            fun gap(): Dp = if (blocks++ == 0) 0.dp else BLOCK_GAP
            d.intro?.let { t ->
                val top = gap()
                item(key = "#intro") {
                    Text(t.keepWords(), style = MaterialTheme.typography.bodySmall, color = c.textMuted, modifier = Modifier.animateItem().padding(top = top).padding(horizontal = Inset.PAGE).padding(top = Inset.PAGE))
                }
            }
            // 홈 맨 위 [최근 대화 | 레포](LEADER-776, UX-154) — 고정 줄이 아니라 목록 첫 항목이라 같이 스크롤된다
            if (home) {
                val top = gap()
                item(key = "#tabs") {
                    Segmented(HOME_TABS, state.tab, onSelect = { state.tab = it },
                        modifier = Modifier.animateItem().padding(top = top).padding(horizontal = Inset.PAGE).padding(top = Space.SM)
                            .fillMaxWidth().testTag("home-tabs"))
                }
            }
            // 레포 줄: 먼저 뺀 줄은 빼고(LEADER-791). 서버가 [⋮] 줄을 주면 > 대신 [⋮](세션 줄과 같은 자리·같이 따로 눌림)
            val repos = state.repoRows(d)
            if (reposTab && repos.isNotEmpty()) listGroupItems(repos, gap(), { "r:${it.id}" }) { r ->
                val withMenu = r.menu.isNotEmpty()
                ListRow(r.name, supporting = r.detail, large = true,
                    leading = { Icon(MoonletIcons.Folder, contentDescription = null, tint = if (r.active) c.accent else c.textMuted) },
                    trailing = {
                        Row(horizontalArrangement = Arrangement.spacedBy(if (withMenu) Space.XS else Space.SM), verticalAlignment = Alignment.CenterVertically) {
                            if (r.running > 0) StatusIndicator("실행 ${r.running}", "live", StatusStyle.DOT_TEXT)
                            if (r.asking > 0) StatusIndicator("질문 ${r.asking}", "human")
                            if (withMenu) IconButton(onClick = { openRepoMenu(r) }, modifier = Modifier.testTag("repo-menu-${r.id}")) {
                                Icon(MoonletIcons.MoreVert, contentDescription = "레포 메뉴")
                            } else Icon(MoonletIcons.ChevronRight, contentDescription = null)
                        }
                    },
                    trailingTouch = withMenu,
                    modifier = Modifier.selectedRow(opened, r.action).testTag("repo-${r.id}"),
                    onClick = r.action?.let { a -> { perform(a, null) } })
            }
            if (words.isNotEmpty() && rows.isEmpty()) {
                val top = gap()
                item(key = "#nohit") {
                    Box(Modifier.animateItem().padding(top = top).padding(horizontal = Inset.PAGE)) { EmptyState("‘${search.query.trim()}’에 맞는 것이 없어요", icon = MoonletIcons.Search) }
                }
            }
            // 세션 줄: 세션 목록·보관함, 홈이면 최근 대화 탭(같은 줄이라 밀어서 보관·먼저 반영이 그대로 — DV-877·887)
            if (!reposTab && rows.isNotEmpty()) listGroupItems(rows, gap(), { "s:${it.id}" }) { s ->
                val excerpt = filter.hits[s.id.toString()]?.let { highlightWords(it, words, SpanStyle(background = c.accentSoft)) }
                val row = @Composable {
                    ListRow(s.title, supporting = s.detail, mark = true, excerpt = excerpt,
                        leading = { StateMark(s.state) },
                        trailing = {
                            Row(horizontalArrangement = Arrangement.spacedBy(Space.XS), verticalAlignment = Alignment.CenterVertically) {
                                // 최근 대화 줄만 질문 대기 수를 싣는다('답을 기다려요' 묶음 자리, LEADER-776)
                                if (s.asks > 0) StatusIndicator("질문 ${s.asks}", "human")
                                IconButton(onClick = { if (state.unsynced(s.id)) state.toast("잠깐 뒤에 다시 눌러 주세요") else openMenu(s) }, modifier = Modifier.testTag("row-menu-${s.id}")) {
                                    Icon(MoonletIcons.MoreVert, contentDescription = "세션 메뉴")
                                }
                            }
                        },
                        trailingTouch = true,
                        modifier = Modifier.selectedRow(opened, s.action).testTag("session-${s.id}"),
                        onClick = s.action?.let { a -> { perform(a, s.id) } })
                }
                // 밀어서 보관(DV-877, SDUI DV-484와 같은 부품): 서버가 swipe를 실은 줄만. 응답을 기다리지 않고 줄을 먼저 뺀다
                val swipe = s.swipe
                val act = swipe?.action?.takeIf { it.op != null }
                // 실패해 돌아오면(returned) 새로 그려 민 줄을 바로 제자리로
                if (swipe == null || act == null) row()
                else key(state.returned[s.id]) {
                    SwipeRow(swipe.label, MoonletIcons.named(swipe.icon)?.let { ic -> { Icon(ic, contentDescription = null) } },
                             { state.op(s.id, act.op!!, act.args) }, row)
                }
            }
            // 서버 목록이 비었어도 먼저 얹은 줄이 있으면 빈 안내는 두지 않는다. 레포 탭의 빈 안내(레포 없음)는 서버가 레포가 없을 때만 싣는다
            (if (recentTab) d.recentEmpty else d.empty)?.takeIf { words.isEmpty() && (reposTab || rows.isEmpty()) }?.let { e ->
                val top = gap()
                item(key = "#empty") {
                    Box(Modifier.animateItem().padding(top = top).padding(horizontal = Inset.PAGE)) {
                        EmptyState(e.title, icon = MoonletIcons.named(e.icon), button = e.button?.let { b ->
                            { MoonletButton(b.label, { b.action?.let { perform(it, null) } }, variant = ButtonVariant.TONAL, icon = MoonletIcons.named(b.icon)) }
                        })
                    }
                }
            }
            d.note?.takeIf { !recentTab }?.let { n ->
                val top = gap()
                item(key = "#note") {
                    Text(n.keepWords(), style = MaterialTheme.typography.bodySmall, color = c.textMuted, modifier = Modifier.animateItem().padding(top = top).padding(horizontal = Inset.PAGE))
                }
            }
        }
        // 거르는 동안 [+ 새 세션]은 치우고 아래 칸만 둔다(SDUI 목록과 같다). [+ 레포 추가]는 레포 탭에서만(UX-154),
        // 최근 대화 탭은 [+ 새 대화](같은 자리 — LEADER-791. 옛 서버는 주지 않아 없다)
        (if (recentTab) d.recentFab else d.fab)?.takeIf { !search.open }?.let { f -> Fab(f, Modifier.align(Alignment.BottomEnd).padding(end = Inset.PAGE, bottom = searchBottom(barInset))) { perform(it, null) } }
        if (sessionList) ScreenSearch(SEARCH_SPEC, search, Modifier.align(Alignment.BottomStart).padding(horizontal = Inset.PAGE).padding(bottom = searchBottom(barInset)))
    }
}

/** 홈 탭(LEADER-776): 최근 대화(처음 고른 탭) · 레포. */
internal const val HOME_RECENT = "recent"
internal const val HOME_REPOS = "repos"
private val HOME_TABS = listOf(HOME_RECENT to "최근 대화", HOME_REPOS to "레포")

/** 마지막 활동 글(방금·N분 전)을 다시 만드는 간격 · 엔진이 꺼져 있을 때 저장소를 다시 받는 간격(서버 RECONNECT_REFRESH와 같은 3초). */
private const val CLOCK_TICK_MS = 30_000L
private const val RECONNECT_MS = 3_000L

private val SEARCH_SPEC =JsonObject(mapOf("placeholder" to JsonPrimitive("세션 필터링")))

/** 목록 묶음 사이 간격(예전 LazyColumn spacedBy와 같은 값 — 이제 묶음 경계에만 둔다, DV-877). */
private val BLOCK_GAP = 12.dp

/**
 * 레포 목록 [⋮] 시트(LEADER-755, UX-149): 서버가 준 카드(① 레포 없는 대화 ② 예약 작업 — 엔진·예약이 없으면 그 카드는 오지 않는다.
 * 옛 서버는 ②에 레포 관리도 준다, LEADER-791),
 * 맨 아래 이 기기의 알파 모드 카드([LocalGriffinAlpha]가 있을 때). [run]은 시트를 닫고 그 화면을 연다.
 */
@Composable
internal fun HomeMenuSheet(title: String, cards: List<List<SheetItem>>, run: (GriffinDo) -> Unit, close: () -> Unit) =
    SheetFrame(title, close) {
        cards.forEach { card -> SheetCard { card.forEach { SheetRow(it, run) } } }
        LocalGriffinAlpha.current?.let { AlphaModeCard(it) }
    }

@Composable
private fun Fab(f: ListAction, modifier: Modifier, perform: (GriffinDo) -> Unit) {
    FloatingAction(f.label, { f.action?.let(perform) }, modifier.testTag("list-fab"), icon = MoonletIcons.named(f.icon))
}

/** 두 칸에서 오른쪽에 열린 화면의 줄을 칠한다(SDUI 목록 DV-655와 같은 accentSoft). */
@Composable
private fun Modifier.selectedRow(opened: Pair<String, Map<String, String>>?, action: GriffinDo?): Modifier {
    val on = opened != null && action?.route != null && opened.first == action.route && opened.second == action.params
    return if (on) background(MoonletTheme.colors.accentSoft) else this
}

/**
 * 세션 목록 상태 표시(SDUI LIST_MARKS·RUNNING_MARK와 같은 넷, LEADER-629·645): 새 답 = 파란 점 · 진행 중 = 깜빡이는 초록 점 ·
 * 에러 = 작은 경고 삼각형 · 끝남 = 표시 없음.
 */
@Composable
private fun StateMark(state: String) {
    val c = MoonletTheme.colors
    when (state) {
        "unread" -> Box(Modifier.size(MARK).background(c.accent, CircleShape).testTag("mark-unread"))
        "running" -> {
            val alpha by rememberInfiniteTransition().animateFloat(1f, 0.25f, infiniteRepeatable(tween(600), RepeatMode.Reverse))
            Box(Modifier.size(MARK).graphicsLayer { this.alpha = alpha }.background(c.statusLive, CircleShape).testTag("mark-running"))
        }
        "error" -> Icon(MoonletIcons.Warning, contentDescription = "에러", tint = c.danger, modifier = Modifier.size(12.dp))
        else -> {}
    }
}

private val MARK = 10.dp
