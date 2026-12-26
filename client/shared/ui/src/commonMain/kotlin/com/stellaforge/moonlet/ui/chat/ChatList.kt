package com.stellaforge.moonlet.ui.chat

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.foundation.shape.CircleShape
import com.stellaforge.moonlet.ui.common.AlertDialog
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.Stable
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.runtime.snapshotFlow
import androidx.compose.runtime.withFrameNanos
import androidx.compose.runtime.snapshots.Snapshot
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalClipboardManager
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.core.chat.ChatBackend
import com.stellaforge.moonlet.core.chat.ChatDo
import com.stellaforge.moonlet.core.chat.ChatList
import com.stellaforge.moonlet.core.chat.ChatRowChanges
import com.stellaforge.moonlet.core.chat.ListAction
import com.stellaforge.moonlet.core.chat.RepoRow
import com.stellaforge.moonlet.core.chat.SessionRow
import com.stellaforge.moonlet.core.chat.SheetItem
import com.stellaforge.moonlet.core.griffin.GriffinData
import com.stellaforge.moonlet.core.network.ApiException
import com.stellaforge.moonlet.core.ui.DEFAULT_SKELETON
import com.stellaforge.moonlet.core.ui.ServerUiRepository
import com.stellaforge.moonlet.ui.common.LocalBottomBarInset
import com.stellaforge.moonlet.ui.common.LocalSnackbar
import com.stellaforge.moonlet.ui.common.ReportFloatingTop
import com.stellaforge.moonlet.ui.common.LocalTopBarInset
import com.stellaforge.moonlet.ui.common.ScreenContentPadding
import com.stellaforge.moonlet.ui.common.ScreenScaffold
import com.stellaforge.moonlet.ui.common.ScreenSide
import com.stellaforge.moonlet.ui.common.insetPadding
import com.stellaforge.moonlet.ui.common.scrolledState
import com.stellaforge.moonlet.ui.components.BottomFade
import com.stellaforge.moonlet.ui.components.BottomFadeAbove
import com.stellaforge.moonlet.ui.components.ButtonVariant
import com.stellaforge.moonlet.ui.components.EmptyState
import com.stellaforge.moonlet.ui.components.FloatingAction
import com.stellaforge.moonlet.ui.components.FloatingHeight
import com.stellaforge.moonlet.ui.components.ListRow
import com.stellaforge.moonlet.ui.components.MoonletButton
import com.stellaforge.moonlet.ui.components.NovaButton
import com.stellaforge.moonlet.ui.components.Segmented
import com.stellaforge.moonlet.ui.components.StatusIndicator
import com.stellaforge.moonlet.ui.components.StatusStyle
import com.stellaforge.moonlet.ui.components.SwipeRow
import com.stellaforge.moonlet.ui.components.bleed
import com.stellaforge.moonlet.ui.components.listGroupItems
import com.stellaforge.moonlet.ui.components.pulse
import com.stellaforge.moonlet.ui.components.showUndo
import com.stellaforge.moonlet.ui.griffin.LocalGriffinAlpha
import com.stellaforge.moonlet.ui.griffin.LocalReposAction
import com.stellaforge.moonlet.ui.griffin.RepoAddSheet
import com.stellaforge.moonlet.ui.griffin.chatListFrom
import com.stellaforge.moonlet.ui.griffin.listState
import com.stellaforge.moonlet.ui.griffin.opensRepoAdd
import com.stellaforge.moonlet.ui.griffin.recentNeed
import com.stellaforge.moonlet.ui.sdui.BottomSheet
import com.stellaforge.moonlet.ui.sdui.FAB_SHADOW
import com.stellaforge.moonlet.ui.sdui.FloatingIn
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
import com.stellaforge.moonlet.ui.sdui.whenShown
import com.stellaforge.moonlet.ui.theme.Inset
import com.stellaforge.moonlet.ui.theme.MoonletIcons
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.theme.Space
import com.stellaforge.moonlet.ui.theme.keepWords
import kotlin.time.Clock
import kotlin.time.ExperimentalTime
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.CoroutineStart
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.flow.receiveAsFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withTimeoutOrNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive

/** 홈 최근 대화 탭 끝 [더 보기] 줄의 LazyColumn key(LEADER-1474). */
private const val RECENT_MORE = "#more"

/** 알파의 레포 목록 route — 앱이 SDUI 대신 [ChatListScreen]으로 그린다(LEADER-724 4). 옛 앱·기존 그리핀은 같은 route를 SDUI로 받는다. */
internal const val CHAT_LIST_ROUTE = "admin.cc"

/** 알파의 세션 목록 route(r=레포 또는 b=레포 없는 backend). */
internal const val GRIFFIN_REPO_ROUTE = "admin.cc/repo"

/** 알파의 보관함 route(r·b로 거름, 없으면 모두 — DV-804). */
internal const val CHAT_ARCHIVE_ROUTE = "admin.cc/archive"

/**
 * 그리핀 메뉴 밖에서 연 목록·새 대화의 소속(#571, docs/chat-core.md "세션 소속") — 예 scope=tf_module, target=moonlet:/DV. 없으면 그리핀.
 * list=roleplay는 롤플레이 메뉴의 목록·보관함·새 롤플레이(UX 명세 DV-5532) — 소속처럼 서버에 그대로 싣고 서버 목록을 그린다.
 */
internal val SCOPE_PARAMS = setOf("scope", "target", "list")

/** 롤플레이 메뉴 키·첫 화면 route(서버 catalog "roleplay") — 그 첫 화면은 롤플레이 목록이다. */
internal const val ROLEPLAY_MENU = "roleplay"

/**
 * 이 route를 알파가 네이티브 목록으로 그리면 목록 데이터를 물을 params(보관함은 archive=1을 더한다), 아니면 null.
 * 레포 목록 · 세션 목록(r 또는 b) · 보관함 · 롤플레이 목록. 소속([SCOPE_PARAMS])은 그대로 실어 서버에 묻는다.
 */
internal fun chatListParams(route: String, params: Map<String, String>): Map<String, String>? {
    val where = params.filterKeys { it == "r" || it == "b" }
    val scope = params.filterKeys { it in SCOPE_PARAMS }
    return when (chatRoute(route)) {
        ROLEPLAY_MENU -> mapOf("list" to ROLEPLAY_MENU)
        CHAT_LIST_ROUTE -> scope
        GRIFFIN_REPO_ROUTE -> where.takeIf { it.isNotEmpty() }?.plus(scope)
        CHAT_ARCHIVE_ROUTE -> where + scope + ("archive" to "1")
        else -> null
    }
}

/** 목록 화면의 할 일(화면 틀이 띄운다). */
internal sealed interface ChatListEvent {
    data class Toast(val message: String, val undoLabel: String? = null, val undo: ChatDo? = null, val sid: Int? = null) : ChatListEvent
    /** 동작 뒤 열 화면(보관함 [다시 시작] → 그 대화). */
    data class Open(val action: ChatDo) : ChatListEvent
}

/** 서버에 묻기 전에 먼저 바꾼 것 하나 — 동작이 끝나면 [done], 실패하면 [undo]. */
internal interface Guess {
    fun done()
    fun undo()

    /** 제목 바꾸기가 끝났다 — 서버가 다듬은 제목([title], 없으면 그대로)으로 맞추고 [done](DV-957). */
    fun settle(title: String?) = done()
}

internal class StoreGuess(val change: GriffinData.Change) : Guess {
    override fun done() {
        change.done()
    }

    override fun undo() = change.undo()

    override fun settle(title: String?) {
        change.settle(title)
    }
}

internal class RowGuess(val mark: ChatRowChanges.Mark) : Guess {
    override fun done() {
        mark.done()
    }

    override fun undo() = mark.undo()
}

/**
 * 알파 목록 하나의 상태(LEADER-724 4). 화면 스택의 그 화면(UiEntry)에 붙어 있어 다른 탭에 갔다 와도 거른 글·스크롤이 남는다.
 * 홈·세션 목록은 앱 그리핀 저장소([store], DV-928)를 읽어 줄을 만든다([chatListFrom]) — 다른 세션이 턴을 돌아도 목록을 다시 받지 않고,
 * 바뀐 세션 줄만 웹소켓 cc 이벤트로 고쳐진다. 먼저 바꾸기(보관·다시 시작·제목·레포 빼기)도 저장소에 둔다.
 * 보관함과 이 길을 모르는 옛 서버는 서버 `cc_view.archived`·`home`·`sessions`를 받고, 웹소켓 ui 주제 알림에 다시 받는다([run]).
 * 그 목록들의 먼저 바꾸기는 계정 공통 [changes]([GriffinData.rows], #581)에 둔다 — 다른 목록 상태를 찾아 고치지 않는다.
 * 서버와는 공통 채팅 계약([ChatBackend], #584)으로만 이야기한다 — 그리핀이 아닌 기능도 제 adapter로 같은 목록을 그린다.
 * 레포 줄 빼기는 그리핀만의 확장([deleteRepo])이다.
 */
@Stable
internal class ChatListState(
    private val repo: ChatBackend,
    val params: Map<String, String>,
    private val scope: CoroutineScope,
    private val onError: (ApiException) -> Unit = {},
    private val store: GriffinData? = null,
    /** 서버 목록을 그대로 그릴 때 함께 쓰는 먼저 바꾼 것(같은 계정의 모든 목록이 같은 것). */
    private val changes: ChatRowChanges = store?.rows ?: ChatRowChanges(),
    /** 줄 글의 '지금'(초) — 마지막 활동 글(방금·N분 전). 시험은 고정한다. */
    @OptIn(ExperimentalTime::class)
    private val now: () -> Double = { Clock.System.now().toEpochMilliseconds() / 1000.0 },
    /** 이미 누른 서버 동작(보관·레포 빼기)의 수명(메뉴 스택) — 화면이 빠져도 응답까지 둔다(끊으면 서버는 했는데 줄만 되살아난다). 조회는 [scope], #582. */
    private val work: CoroutineScope = scope,
    /** 레포 줄 [⋮] 목록에서 빼기(그리핀 [ChatRepository.deleteRepo], DV-957). 레포 줄이 없는 기능은 주지 않는다. */
    private val deleteRepo: suspend (Int) -> Unit = NO_REPOS,
) {
    /** 서버에서 받은 목록(보관함·옛 서버). */
    private var fetched by mutableStateOf<ChatList?>(null)

    /** [fetched]를 받은 차례 번호([ChatRowChanges.begin]) — 그 뒤에 끝난 변경만 얹는다. */
    private var seen by mutableStateOf(0)

    /** 공통 먼저 바꾼 것(어느 목록에서 바꾸든 바뀌면 다시 그린다). */
    private var marks by mutableStateOf(changes.state.value)

    init {
        scope.launch(start = CoroutineStart.UNDISPATCHED) { changes.state.collect { marks = it } }
    }

    /** 저장소 값(저장소가 바뀌면 [run]이 맞춘다). */
    private var shared by mutableStateOf(store?.state?.value)
    private var clock by mutableStateOf(now())

    /**
     * 저장소로 그린다 — 보관함이 아니고 저장소가 세션 요약을 든다(이 길을 아는 서버). 저장소는 그리핀 세션만 들어,
     * 소속을 붙여 연 목록([SCOPE_PARAMS], #571)은 서버 목록을 그린다 — 칸(줄 ⋮·밀기·앱 바 단추)도 서버가 그 소속에 맞춰 채우거나 비운다.
     */
    private val fromStore: Boolean get() = !archive && !scoped && shared?.sessions != null

    private val scoped get() = params.keys.any { it in SCOPE_PARAMS }

    /**
     * 홈 최근 대화 탭에 받은 쪽수(LEADER-1474, UX-482) — 처음 1(최근 7일 줄), [more]마다 하나씩 7일보다 오래된 열린 세션 [RECENT_PAGE]개가 붙는다.
     * 이 상태가 스택의 화면에 붙어 있어 대화를 열었다 돌아와도·배경 새로 받기에도 그대로다. 그리핀을 새로 열면(새 상태) 1부터.
     */
    var pages by mutableStateOf(1)
        private set

    /** [more]가 서버에 묻는 중(줄 자리에 스피너). 저장소에 이미 든 줄로 붙일 때는 묻지 않아 켜지지 않는다. */
    var moreLoading by mutableStateOf(false)
        private set

    /** 서버에 물을 params — 홈이면 받은 쪽수(pages)도(서버 HOME_MORE_VERSION, 찾기 범위도 불러온 줄까지). */
    private fun asked(pages: Int = this.pages): Map<String, String> = if (params.isEmpty() && pages > 1) params + ("pages" to pages.toString()) else params

    private val built by derivedStateOf { shared?.takeIf { fromStore }?.let { chatListFrom(it, params, clock, pages) } }

    val data: ChatList? get() = if (fromStore) built else fetched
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

    private val _events = Channel<ChatListEvent>(Channel.BUFFERED)
    val events: Flow<ChatListEvent> = _events.receiveAsFlow()

    fun toast(message: String) {
        _events.trySend(ChatListEvent.Toast(message))
    }

    private val fetching = Mutex()
    private val wake = Channel<Unit>(Channel.CONFLATED)

    /** 받는다: 홈·세션 목록은 저장소를 다시 받고(옛 서버면 아래 옛 길로), 보관함은 서버 목록을. */
    suspend fun load(quiet: Boolean = true) = fetching.withLock {
        if (!quiet) loading = true
        try {
            if (store != null && !archive && !scoped && !store.unsupported) {
                store.refresh()
                shared = store.state.value
                clock = now()
                if (fromStore) {
                    error = null
                    return@withLock
                }
            }
            val seq = changes.begin()
            val got = repo.list(asked())
            fetched = got
            seen = seq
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
        if (store != null && !archive && !scoped) {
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
        repo.list(asked(), q).hits
    } catch (e: CancellationException) {
        throw e
    } catch (e: ApiException) {
        onError(e)
        null
    }

    /**
     * 최근 대화 탭 끝 [더 보기](LEADER-1474): 다음 쪽(오래된 열린 세션 [RECENT_PAGE]개)을 붙인다. 받는 동안 또 부르면 무시한다.
     * 저장소로 그리면 저장소에 든 줄로 바로 붙이고, 모자라면 저장소가 서버에서 더 받는다([GriffinData.reach]). 옛 길이면 서버 목록을 pages로 다시 받는다.
     * 못 받으면 쪽수는 그대로(줄은 [더 보기] 버튼으로 남는다)이고 목록 실패 알림을 그대로 낸다.
     */
    suspend fun more() {
        if (moreLoading) return
        val next = pages + 1
        moreLoading = true
        try {
            if (fromStore) {
                val st = shared ?: return
                store?.reach(recentNeed(st, clock, next))
                shared = store?.state?.value
            } else fetching.withLock {
                val seq = changes.begin()
                fetched = repo.list(asked(next))
                seen = seq
            }
            pages = next
        } catch (e: CancellationException) {
            throw e
        } catch (e: ApiException) {
            onError(e)
        } finally {
            moreLoading = false
        }
    }

    /** 이 목록이 거르는 레포(r) 또는 backend(b). 보관함 표시(archive)는 뺀다. */
    private val where: Map<String, String> get() = params - "archive"

    private val archive get() = "archive" in params

    /** 그리는 세션 줄 = 서버 줄에 공통 먼저 바꾼 것을 얹은 것([ChatRowChanges.rows]). 저장소로 그리면 저장소가 이미 얹었다. */
    fun rows(d: ChatList): List<SessionRow> = if (fromStore) d.sessions else ChatRowChanges.rows(marks, d.sessions, params, seen)

    /** 얹었는데 서버 목록에 아직 없는 줄 — [⋮]는 서버 줄이 올 때까지 쓰지 않는다. */
    fun unsynced(sid: Int): Boolean =
        if (fromStore) store?.unsynced(sid) == true else changes.unsynced(marks, sid, data?.sessions.orEmpty(), seen)

    /** 동작 [name]을 서버에 묻기 전에 먼저 바꾼다(계정 공통 저장소에 — 같은 세션을 보이는 모든 목록에 함께 보인다). 바꾼 것을 돌려준다. */
    private fun guess(sid: Int, name: String): List<Guess> {
        val d = data ?: return emptyList()
        val s = store?.takeIf { shared?.sessions != null }
        if (fromStore && s != null) return when (name) {
            "archive" -> listOfNotNull(s.hide(sid)?.let(::StoreGuess))
            "reopen" -> listOfNotNull(s.reshow(sid)?.let(::StoreGuess))
            else -> emptyList()
        }
        val now = rows(d)
        val at = now.indexOfFirst { it.id == sid }
        val row = now.getOrNull(at)
        return when (name) {
            "archive" -> if (row == null) emptyList() else listOf(RowGuess(changes.hide(row, archive, where, now.getOrNull(at + 1)?.id)))
            // 보관함 [다시 시작]: 보관함에서 빼고 세션 목록에 얹는다 — 저장소로 그리면 저장소에(보관함 줄의 요약으로), 아니면 그 레포·backend 목록에
            "reopen" -> if (archive) {
                if (row == null) return emptyList()
                val back = if (s != null) row.summary?.let { StoreGuess(s.show(it)) } else where.takeIf { it.isNotEmpty() }?.let { RowGuess(changes.show(row, it)) }
                listOfNotNull(RowGuess(changes.hide(row, archive = true)), back)
            } else listOfNotNull(changes.reshow(sid)?.let(::RowGuess))
            else -> emptyList()
        }
    }

    /**
     * 레포 추가 시트가 레포를 더했다 — 저장소로 그리면 이미 얹었으니(DV-957) 다시 받지 않는다. 옛 길이면 조용히 다시 받는다(알림을 기다리지 않고 새 줄을 바로).
     */
    fun repoAdded() {
        if (!fromStore) scope.launch { load() }
    }

    /** 그리는 레포 줄 = 서버 줄에서 먼저 뺀 것(LEADER-791)을 뺀 것. 저장소로 그리면 저장소가 이미 뺐다. */
    fun repoRows(d: ChatList): List<RepoRow> = if (fromStore) d.repos else ChatRowChanges.repos(marks, d.repos, seen)

    /**
     * 레포 줄 [⋮] 목록에서 빼기(LEADER-791) — 전용 길 `DELETE /api/cc/repos/{id}`(DV-957). 응답 전에 줄을 먼저 빼고,
     * 실패하면 되돌린 뒤 서버 이유(없으면 기본 글)를 알린다. 저장소로 그리면 저장소에서 빼고, 서버 줄은 cc 이벤트(repos)가 맞춘다(다시 받지 않는다).
     */
    fun dropRepo(rid: Int) {
        val key = "r$rid:delete"
        if (busy[key] == true) return
        busy[key] = true
        val stored = fromStore && store != null
        val change: Guess = if (stored) StoreGuess(store!!.dropRepo(rid)) else RowGuess(changes.dropRepo(rid))
        work.launch {
            try {
                deleteRepo(rid)
                change.done()
                if (!stored) load()
            } catch (e: CancellationException) {
                change.undo()
                throw e
            } catch (e: ApiException) {
                change.undo()
                onError(e)
                _events.send(ChatListEvent.Toast(e.message.ifBlank { "레포를 빼지 못했어요. 다시 해 주세요" }))
            } finally {
                busy.remove(key)
            }
        }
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
                r.toast?.let { _events.send(ChatListEvent.Toast(it, r.undo?.label, r.undo?.action, sid)) }
                r.open?.let { _events.send(ChatListEvent.Open(it)) }
                // 보관함 [다시 시작]은 줄을 이미 뺐다 — 다시 받지 않는다(DV-957). 다음 받기가 서버를 따른다
                if (!fromStore && !(archive && name == "reopen" && guessed.isNotEmpty())) load()
            } catch (e: CancellationException) {
                guessed.forEach { it.undo() }
                throw e
            } catch (e: ApiException) {
                if (guessed.isNotEmpty()) returned[sid] = (returned[sid] ?: 0) + 1
                guessed.forEach { it.undo() }
                onError(e)
                _events.send(ChatListEvent.Toast(if (name == "archive") e.message.ifBlank { "보관하지 못했어요. 다시 해 주세요" } else e.message))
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
internal fun ChatListScreen(
    state: ChatListState,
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
    if (live) RunWhileStarted(state) { state.run(invalidations) }
    val d = state.data
    val frame = LocalSnackbar.current
    val snackbar = frame?.host ?: remember { SnackbarHostState() }
    @Suppress("DEPRECATION")
    val clipboard = LocalClipboardManager.current
    var menu by remember { mutableStateOf<SessionRow?>(null) }
    var repoMenu by remember { mutableStateOf<RepoRow?>(null) }
    var homeMenu by remember { mutableStateOf(false) }
    var addingRepo by remember { mutableStateOf(false) }
    var confirm by remember { mutableStateOf<Pair<Int, ChatDo>?>(null) }
    var repoConfirm by remember { mutableStateOf<Pair<Int, ChatDo>?>(null) }
    val reposAction = LocalReposAction.current
    // 누르면 할 일: 화면 열기(레포 추가는 시트 — LEADER-791) · 클립보드 · 그 줄 세션의 동작(확인이 있으면 먼저 묻는다)
    val perform: (ChatDo, Int?) -> Unit = { a, sid ->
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
                is ChatListEvent.Toast -> launch {
                    val undo = e.undo
                    if (undo == null || e.undoLabel == null) snackbar.showSnackbar(e.message, withDismissAction = true)
                    else if (snackbar.showUndo(e.message, e.undoLabel)) perform(undo, e.sid)
                }
                is ChatListEvent.Open -> perform(e.action, null)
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
            // 이 목록 전용 노바(UX-375 — 롤플레이 홈 `[노바][보관함]`): 서버가 대상을 줄 때만, 서버 actions 앞에
            d?.nova?.takeIf { !d.off }?.let { NovaButton(it, onOpen) }
            d?.actions.orEmpty().forEach { a ->
                IconButton(onClick = { a.action?.let { perform(it, null) } }, modifier = Modifier.testTag("list-action-${a.icon}")) {
                    Icon(MoonletIcons.named(a.icon) ?: MoonletIcons.ChevronRight, contentDescription = a.label)
                }
            }
            // 레포 목록은 입구를 [⋮] 하나에 모은다 — 엔진이 늘어도 상단 바 아이콘은 하나(LEADER-755).
            // 그 바로 왼쪽에 [노바](그리핀 노바 새 대화, LEADER-889 · UX-232 — 메뉴가 버튼을 직접 넣는다, 공통 토글 없음)
            if (!sessionList && d != null && !d.off) {
                NovaButton(CHAT_LIST_ROUTE, onOpen)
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
                            if (a.op == "delete") {
                                if (a.confirm != null) repoConfirm = row.id to a else state.dropRepo(row.id)
                            } else perform(a, null)
                        })
                    }
                }
            }
        }
    }
    if (addingRepo && reposAction != null) {
        RepoAddSheet(reposAction, onClose = { addingRepo = false }) { message, _ ->
            addingRepo = false
            message?.let(state::toast)
            state.repoAdded()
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
                TextButton(onClick = { repoConfirm = null; state.dropRepo(rid) }, Modifier.testTag("repo-confirm")) { Text("확인") }
            },
            dismissButton = { TextButton(onClick = { repoConfirm = null }) { Text("취소") } },
        )
    }
}

@Composable
private fun ListBody(
    d: ChatList,
    state: ChatListState,
    listState: LazyListState,
    sessionList: Boolean,
    opened: Pair<String, Map<String, String>>?,
    perform: (ChatDo, Int?) -> Unit,
    openRepoMenu: (RepoRow) -> Unit,
    openMenu: (SessionRow) -> Unit,
) {
    val c = MoonletTheme.colors
    val search = state.search
    val home = !sessionList
    val recentTab = home && state.tab == HOME_RECENT
    val reposTab = home && !recentTab
    // 거르기 칸은 세션 목록과 홈 최근 대화 탭에(LEADER-860). 레포 탭은 칸도 거르기도 없다 — 값은 홈 state에 남아 돌아오면 다시 건다
    val searchable = sessionList || recentTab
    val filter = if (searchable) search.filter else SearchFilter()
    val words = filter.words
    // 입력을 멈추면 서버에 대화 내용까지 찾기를 묻는다(SDUI 렌더러 16과 같다). 더 치면 앞 물음은 버린다.
    // [더 보기]로 쪽수가 오르면 찾기 범위(불러온 줄)도 넓어져 다시 묻는다(LEADER-1474)
    if (searchable) LaunchedEffect(searchable, search.open, search.query, state.pages) {
        val asked = search.words
        if (asked.isEmpty()) return@LaunchedEffect
        delay(SEARCH_DELAY_MS)
        state.find(search.query.trim())?.let { search.hits = SearchHits(asked, it) }
    }
    // 서버 줄 + 먼저 얹은 줄(새 세션)·먼저 뺀 줄(보관하기) — UX-156 낙관적 업데이트.
    // 병합·거르기는 목록(d)·먼저 바꾼 것(state 안의 상태)·거르기 조건이 바뀔 때만 다시 센다 — 다시 구성될 때마다 세지 않는다(#601)
    val rows by remember(state, d, filter) {
        derivedStateOf {
            val shown = state.rows(d)
            if (filter.words.isEmpty()) shown else shown.filter { s ->
                filter.words.all { it in s.filter.lowercase() } || filter.hits[s.id.toString()] != null
            }
        }
    }
    // 맨 위를 보던 중 맨 위에 줄이 생기면 그 줄이 보이게 맨 위에 머문다 — LazyColumn은 key로 보던 줄을 지켜 새 줄이 위로 숨는다(UX-156)
    val head = remember { arrayOfNulls<Int>(1) }
    val first = rows.firstOrNull()?.id
    if (first != head[0]) {
        val atTop = Snapshot.withoutReadObservation { listState.firstVisibleItemIndex == 0 && listState.firstVisibleItemScrollOffset == 0 }
        if (atTop && head[0] != null) listState.requestScrollToItem(0)
        head[0] = first
    }
    // [더 보기] 줄이 보이면 다음 쪽을 받는다 — 스크롤 없이 처음부터 보여도(대화 [이전 보기]와 같은 규칙, issue #572).
    // 거르는 중에는 저절로 받지 않는다(맞는 줄이 적으면 끝까지 연달아 받아 버린다 — 버튼만). 실패하면 쪽수가 그대로라 다시 돌지 않고 버튼으로 남는다
    val scope = rememberCoroutineScope()
    val moreAt = d.recentMore?.takeIf { recentTab }?.pages
    if (moreAt != null && words.isEmpty()) LaunchedEffect(listState, moreAt) {
        // 방금 붙인 줄이 배치된 뒤에 본다 — 앞 쪽의 배치(아직 [더 보기]가 보이던)를 읽고 끝까지 연달아 받지 않게
        withFrameNanos { }
        // 화면 안에 걸친 것만 센다 — 자리를 옮기는 애니메이션(animateItem) 동안은 화면 밖으로 밀린 줄도 visibleItemsInfo에 남는다
        snapshotFlow {
            val info = listState.layoutInfo
            info.visibleItemsInfo.any { it.key == RECENT_MORE && it.offset < info.viewportEndOffset && it.offset + it.size > info.viewportStartOffset }
        }.first { it }
        state.more()
    }
    val barInset = LocalBottomBarInset.current
    // 줄도 떠 있는 버튼도 화면 끝에서 Inset.PAGE — 화면 틀 안쪽 여백(ScreenSide)을 통째로 벗어난다(SDUI 목록과 같은 자리, DV-804)
    Box(Modifier.fillMaxSize().bleed(ScreenSide)) {
        LazyColumn(
            Modifier.fillMaxSize().testTag("griffin-list-rows"),
            state = listState,
            // 아래 여백은 떠 있는 버튼([+ 새 세션]·[+ 레포 추가]) 위 끝 + fade 위 여백 — 맨 끝 줄이 가리지도 옅어지지도 않게(LEADER-755·862)
            contentPadding = insetPadding(LocalTopBarInset.current, bottom = barInset + Space.LG + FloatingHeight + BottomFadeAbove),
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
            // 최근 대화 탭 끝 [더 보기](LEADER-1474, UX-482 — 대화 [이전 보기]와 같은 모양): 받는 중이면 스피너, 아니면 글 버튼.
            // 거르지 않을 때는 보이면 저절로 받는다(아래 LaunchedEffect), 거르는 중에는 눌러야 받는다
            val more = d.recentMore?.takeIf { recentTab }
            if (more != null) {
                val top = gap()
                item(key = RECENT_MORE) {
                    Box(Modifier.animateItem().padding(top = top).padding(horizontal = Inset.PAGE).fillMaxWidth().padding(vertical = Space.XS)
                        .testTag("recent-more"), contentAlignment = Alignment.Center) {
                        if (state.moreLoading) CircularProgressIndicator(Modifier.size(20.dp), strokeWidth = 2.dp)
                        else TextButton(onClick = { scope.launch { state.more() } }) { Text(more.label) }
                    }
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
        // 떠 있는 버튼·거르기 칸(같은 자리·같은 높이)·탭 바 뒤로 줄이 바탕색에 옅어지며 들어간다 — 한 겹, 맨 위 것 기준(LEADER-862)
        val fab = if (recentTab) d.recentFab else d.fab
        val floatingTop = if (fab != null || searchable) searchBottom(barInset) + FloatingHeight else 0.dp
        BottomFade(c.bg, barInset, floatingTop)
        // 스낵바(보관·고정 되돌리기 등)는 🔍·[+ 새 세션] 위에 뜬다(UX-447)
        ReportFloatingTop(floatingTop)
        // 거르는 동안 [+ 새 세션]·[+ 새 대화]는 치우고 아래 칸만 둔다(SDUI 목록과 같다). [+ 레포 추가]는 레포 탭에서만(UX-154) — 칸이 없어 안 숨는다,
        // 최근 대화 탭은 [+ 새 대화](같은 자리 — LEADER-791. 옛 서버는 주지 않아 없다).
        // 치우고 돌릴 때는 SDUI 목록처럼 흐려지며 작아졌다가 돌아온다(issue #603) — 그림자 몫만큼 넓힌 판을 offset으로 되돌린다
        fab?.let { f ->
            FloatingIn(!(searchable && search.open), Modifier.align(Alignment.BottomEnd).padding(end = Inset.PAGE, bottom = searchBottom(barInset))
                .offset(FAB_SHADOW, FAB_SHADOW)) { pad -> Fab(f, pad) { a -> whenShown { perform(a, null) }() } }
        }
        if (searchable) ScreenSearch(SEARCH_SPEC, search, Modifier.align(Alignment.BottomStart).padding(horizontal = Inset.PAGE).padding(bottom = searchBottom(barInset)))
    }
}

/** 홈 탭(LEADER-776): 최근 대화(처음 고른 탭) · 레포. */
internal const val HOME_RECENT = "recent"
internal const val HOME_REPOS = "repos"
private val HOME_TABS = listOf(HOME_RECENT to "최근 대화", HOME_REPOS to "레포")

/** 레포 줄이 없는 기능의 [ChatListState.deleteRepo] — 그리핀 창구의 기본과 같은 거절. */
private val NO_REPOS: suspend (Int) -> Unit = { throw ApiException(404, "레포를 빼지 못했어요") }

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
internal fun HomeMenuSheet(title: String, cards: List<List<SheetItem>>, run: (ChatDo) -> Unit, close: () -> Unit) =
    SheetFrame(title, close) {
        cards.forEach { card -> SheetCard { card.forEach { SheetRow(it, run) } } }
        LocalGriffinAlpha.current?.let { AlphaModeCard(it) }
    }

@Composable
private fun Fab(f: ListAction, modifier: Modifier, perform: (ChatDo) -> Unit) {
    FloatingAction(f.label, { f.action?.let(perform) }, modifier.testTag("list-fab"), icon = MoonletIcons.named(f.icon))
}

/** 두 칸에서 오른쪽에 열린 화면의 줄을 칠한다(SDUI 목록 DV-655와 같은 accentSoft). */
@Composable
private fun Modifier.selectedRow(opened: Pair<String, Map<String, String>>?, action: ChatDo?): Modifier {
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
            Box(Modifier.size(MARK).pulse(true).background(c.statusLive, CircleShape).testTag("mark-running"))
        }
        "error" -> Icon(MoonletIcons.Warning, contentDescription = "에러", tint = c.danger, modifier = Modifier.size(12.dp))
        else -> {}
    }
}

private val MARK = 10.dp
