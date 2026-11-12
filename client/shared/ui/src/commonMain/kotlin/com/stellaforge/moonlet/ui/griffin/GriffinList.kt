package com.stellaforge.moonlet.ui.griffin

import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Text
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.Stable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.platform.LocalClipboardManager
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.core.griffin.GriffinDo
import com.stellaforge.moonlet.core.griffin.GriffinList
import com.stellaforge.moonlet.core.griffin.GriffinRepository
import com.stellaforge.moonlet.core.griffin.ListAction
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
import com.stellaforge.moonlet.ui.components.ListGroup
import com.stellaforge.moonlet.ui.components.ListRow
import com.stellaforge.moonlet.ui.components.LocalListRowSide
import com.stellaforge.moonlet.ui.components.SwipeRow
import com.stellaforge.moonlet.ui.components.MoonletButton
import com.stellaforge.moonlet.ui.components.ButtonVariant
import com.stellaforge.moonlet.ui.components.SectionHeader
import com.stellaforge.moonlet.ui.components.StatusIndicator
import com.stellaforge.moonlet.ui.components.StatusStyle
import com.stellaforge.moonlet.ui.components.bleed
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

/**
 * 알파 목록 하나의 상태(LEADER-724 4). 화면 스택의 그 화면(UiEntry)에 붙어 있어 다른 탭에 갔다 와도 거른 글·스크롤이 남는다.
 * 데이터는 서버 `cc_view.home`·`sessions`, 갱신은 대화 화면처럼 웹소켓 ui 주제 알림([run]).
 */
@Stable
internal class GriffinListState(
    private val repo: GriffinRepository,
    val params: Map<String, String>,
    private val scope: CoroutineScope,
    private val onError: (ApiException) -> Unit = {},
) {
    var data by mutableStateOf<GriffinList?>(null)
        private set
    var error by mutableStateOf<String?>(null)
        private set
    var loading by mutableStateOf(false)
        private set

    /** 세션 목록 왼쪽 아래 거르기(SDUI 화면 search와 같은 부품·같은 모양). */
    val search = ScreenSearchState()

    /** 누른 줄 동작(세션 번호:이름) → 응답을 기다리는 중. */
    val busy = mutableStateMapOf<String, Boolean>()

    private val _events = Channel<GriffinListEvent>(Channel.BUFFERED)
    val events: Flow<GriffinListEvent> = _events.receiveAsFlow()

    fun toast(message: String) {
        _events.trySend(GriffinListEvent.Toast(message))
    }

    private val fetching = Mutex()
    private val wake = Channel<Unit>(Channel.CONFLATED)

    suspend fun load(quiet: Boolean = true) = fetching.withLock {
        if (!quiet) loading = true
        try {
            data = repo.list(params)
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

    /** 화면이 보이는 동안: 처음 받고, 목록 주제(admin.cc) 알림이 오면 다시 받는다. refresh(초)가 있으면 그동안 알림이 없을 때도. */
    suspend fun run(invalidations: Flow<Set<String>>) = coroutineScope {
        val pending = mutableSetOf<String>()
        launch {
            invalidations.collect { topics ->
                pending += topics
                wake.trySend(Unit)
            }
        }
        load(quiet = data != null)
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

    /** 밀어서 보관한 뒤 응답을 기다리는 세션 — 목록에서 바로 뺀다(줄이 빠지고 아래 줄이 올라온다, DV-877). 실패하면 다시 넣는다. */
    val hidden = mutableStateMapOf<Int, Boolean>()

    /** 밀어서 보관이 실패해 돌아온 횟수(세션별) — 바뀌면 그 줄의 밀기 상태를 새로 그려 바로 제자리로 돌린다. */
    val returned = mutableStateMapOf<Int, Int>()

    /**
     * 세션 [sid]의 동작 하나(목록 [⋮]의 보관하기 · 밀어서 보관 · 알림의 되돌리기). 대화 화면과 같은 서버 동작을 부르고, 끝나면 목록을 다시 받는다.
     * [hide]면(밀어서 보관) 응답을 기다리지 않고 그 줄을 먼저 뺀다.
     */
    fun op(sid: Int, name: String, args: JsonObject, hide: Boolean = false) {
        val key = "$sid:$name"
        if (busy[key] == true) return
        busy[key] = true
        if (hide) hidden[sid] = true
        scope.launch {
            try {
                val r = repo.op(sid, name, args)
                r.toast?.let { _events.send(GriffinListEvent.Toast(it, r.undo?.label, r.undo?.action, sid)) }
                r.open?.let { _events.send(GriffinListEvent.Open(it)) }
                load()
            } catch (e: CancellationException) {
                throw e
            } catch (e: ApiException) {
                if (hide) returned[sid] = (returned[sid] ?: 0) + 1
                onError(e)
                _events.send(GriffinListEvent.Toast(e.message))
            } finally {
                busy.remove(key)
                if (hide) hidden.remove(sid) // 성공이면 다시 받은 목록에 이미 없다
            }
        }
    }
}

/**
 * 알파의 레포 목록·세션 목록(LEADER-724 4 — 넓은 화면 두 칸의 왼쪽 칸). SDUI 목록(admin.cc · admin.cc/repo)과 같은 줄·같은 입구:
 * 레포 목록 = "답을 기다려요" → 레포(열린 세션 수·실행 중·질문 대기), 상단 바 [⋮] 하나(대화·예약 작업·레포 관리·알파 모드 시트),
 * 떠 있는 [+ 레포 추가](LEADER-755).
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
    var homeMenu by remember { mutableStateOf(false) }
    var confirm by remember { mutableStateOf<Pair<Int, GriffinDo>?>(null) }
    // 누르면 할 일: 화면 열기 · 클립보드 · 그 줄 세션의 동작(확인이 있으면 먼저 묻는다)
    val perform: (GriffinDo, Int?) -> Unit = { a, sid ->
        when {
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
            else -> ListBody(d, state, listState, sessionList, opened, perform) { menu = it }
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
}

@Composable
private fun ListBody(
    d: GriffinList,
    state: GriffinListState,
    listState: LazyListState,
    sessionList: Boolean,
    opened: Pair<String, Map<String, String>>?,
    perform: (GriffinDo, Int?) -> Unit,
    openMenu: (SessionRow) -> Unit,
) {
    val c = MoonletTheme.colors
    val search = state.search
    val filter = if (sessionList) search.filter else SearchFilter()
    val words = filter.words
    // 입력을 멈추면 서버에 대화 내용까지 찾기를 묻는다(SDUI 렌더러 16과 같다). 더 치면 앞 물음은 버린다.
    if (sessionList) LaunchedEffect(search.open, search.query) {
        val asked = search.words
        if (asked.isEmpty()) return@LaunchedEffect
        delay(SEARCH_DELAY_MS)
        state.find(search.query.trim())?.let { search.hits = SearchHits(asked, it) }
    }
    val shown = if (state.hidden.isEmpty()) d.sessions else d.sessions.filter { state.hidden[it.id] != true }
    val rows = if (words.isEmpty()) shown else shown.filter { s ->
        words.all { it in s.filter.lowercase() } || filter.hits[s.id.toString()] != null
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
            if (d.waiting.isNotEmpty()) {
                val top = gap()
                item(key = "#waiting-head") { Box(Modifier.animateItem().padding(top = top).padding(horizontal = Inset.PAGE)) { SectionHeader("답을 기다려요 · ${d.waiting.size}") } }
                rowGroup(d.waiting, gap(), { "w:${it.id}" }) { w ->
                    ListRow(w.title, overline = w.overline, supporting = w.detail,
                        leading = { Icon(MoonletIcons.Chat, contentDescription = null, tint = c.accent) },
                        trailing = { if (w.asks > 0) StatusIndicator("질문 ${w.asks}", "human") else Icon(MoonletIcons.ChevronRight, contentDescription = null) },
                        modifier = Modifier.selectedRow(opened, w.action),
                        onClick = w.action?.let { a -> { perform(a, w.id) } })
                }
            }
            if (d.repos.isNotEmpty()) rowGroup(d.repos, gap(), { "r:${it.id}" }) { r ->
                ListRow(r.name, supporting = r.detail, large = true,
                    leading = { Icon(MoonletIcons.Folder, contentDescription = null, tint = if (r.active) c.accent else c.textMuted) },
                    trailing = {
                        Row(horizontalArrangement = Arrangement.spacedBy(Space.SM), verticalAlignment = Alignment.CenterVertically) {
                            if (r.running > 0) StatusIndicator("실행 ${r.running}", "live", StatusStyle.DOT_TEXT)
                            if (r.asking > 0) StatusIndicator("질문 ${r.asking}", "human")
                            Icon(MoonletIcons.ChevronRight, contentDescription = null)
                        }
                    },
                    modifier = Modifier.selectedRow(opened, r.action).testTag("repo-${r.id}"),
                    onClick = r.action?.let { a -> { perform(a, null) } })
            }
            if (words.isNotEmpty() && rows.isEmpty()) {
                val top = gap()
                item(key = "#nohit") {
                    Box(Modifier.animateItem().padding(top = top).padding(horizontal = Inset.PAGE)) { EmptyState("‘${search.query.trim()}’에 맞는 것이 없어요", icon = MoonletIcons.Search) }
                }
            }
            if (rows.isNotEmpty()) rowGroup(rows, gap(), { "s:${it.id}" }) { s ->
                val excerpt = filter.hits[s.id.toString()]?.let { highlightWords(it, words, SpanStyle(background = c.accentSoft)) }
                val row = @Composable {
                    ListRow(s.title, supporting = s.detail, mark = true, excerpt = excerpt,
                        leading = { StateMark(s.state) },
                        trailing = {
                            IconButton(onClick = { openMenu(s) }, modifier = Modifier.testTag("row-menu-${s.id}")) {
                                Icon(MoonletIcons.MoreVert, contentDescription = "세션 메뉴")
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
                             { state.op(s.id, act.op!!, act.args, hide = true) }, row)
                }
            }
            d.empty?.takeIf { words.isEmpty() }?.let { e ->
                val top = gap()
                item(key = "#empty") {
                    Box(Modifier.animateItem().padding(top = top).padding(horizontal = Inset.PAGE)) {
                        EmptyState(e.title, icon = MoonletIcons.named(e.icon), button = e.button?.let { b ->
                            { MoonletButton(b.label, { b.action?.let { perform(it, null) } }, variant = ButtonVariant.TONAL, icon = MoonletIcons.named(b.icon)) }
                        })
                    }
                }
            }
            d.note?.let { n ->
                val top = gap()
                item(key = "#note") {
                    Text(n.keepWords(), style = MaterialTheme.typography.bodySmall, color = c.textMuted, modifier = Modifier.animateItem().padding(top = top).padding(horizontal = Inset.PAGE))
                }
            }
        }
        // 거르는 동안 [+ 새 세션]은 치우고 아래 칸만 둔다(SDUI 목록과 같다)
        d.fab?.takeIf { !search.open }?.let { f -> Fab(f, Modifier.align(Alignment.BottomEnd).padding(end = Inset.PAGE, bottom = searchBottom(barInset))) { perform(it, null) } }
        if (sessionList) ScreenSearch(SEARCH_SPEC, search, Modifier.align(Alignment.BottomStart).padding(horizontal = Inset.PAGE).padding(bottom = searchBottom(barInset)))
    }
}

private val SEARCH_SPEC = JsonObject(mapOf("placeholder" to JsonPrimitive("세션 필터링")))

/** 목록 묶음 사이 간격(예전 LazyColumn spacedBy와 같은 값 — 이제 묶음 경계에만 둔다, DV-877). */
private val BLOCK_GAP = 12.dp

/**
 * 전폭 목록 묶음([ListGroup]과 같은 모양)을 줄마다 LazyColumn 줄 하나로 편다(DV-877): 줄이 생기면 페이드인, 빠지면 페이드아웃,
 * 순서가 바뀌면 미끄러져 옮긴다. 줄 사이 0.5dp 구분선은 줄이 위에 직접 긋고(묶음의 첫 줄만 빼고), [top]은 묶음 위 간격이다.
 */
private fun <T> LazyListScope.rowGroup(rows: List<T>, top: Dp, key: (T) -> String, row: @Composable (T) -> Unit) =
    itemsIndexed(rows, key = { _, r -> key(r) }) { i, r ->
        Column(Modifier.animateItem().padding(top = if (i == 0) top else 0.dp)) {
            if (i > 0) HorizontalDivider(Modifier.padding(start = Inset.PAGE), thickness = 0.5.dp, color = MoonletTheme.colors.line)
            CompositionLocalProvider(LocalListRowSide provides Inset.PAGE) { row(r) }
        }
    }

/**
 * 레포 목록 [⋮] 시트(LEADER-755, UX-149): 서버가 준 카드(① 레포 없는 대화 ② 예약 작업·레포 관리 — 엔진이 없으면 ①은 오지 않는다),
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
