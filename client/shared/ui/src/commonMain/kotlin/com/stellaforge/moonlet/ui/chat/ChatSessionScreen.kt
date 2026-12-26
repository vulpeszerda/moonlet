package com.stellaforge.moonlet.ui.chat

import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.FastOutSlowInEasing
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.slideInVertically
import androidx.compose.animation.slideOutVertically
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.foundation.shape.RoundedCornerShape
import com.stellaforge.moonlet.ui.common.AlertDialog
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.runtime.snapshotFlow
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.runtime.withFrameNanos
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.input.key.Key
import androidx.compose.ui.input.key.KeyEvent
import androidx.compose.ui.input.key.KeyEventType
import androidx.compose.ui.input.key.isAltPressed
import androidx.compose.ui.input.key.isCtrlPressed
import androidx.compose.ui.input.key.isMetaPressed
import androidx.compose.ui.input.key.isShiftPressed
import androidx.compose.ui.input.key.key
import androidx.compose.ui.input.key.onPreviewKeyEvent
import androidx.compose.ui.input.key.type
import androidx.compose.ui.layout.SubcomposeLayout
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.platform.LocalClipboardManager
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.platform.LocalWindowInfo
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.DpSize
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LocalLifecycleOwner
import com.stellaforge.moonlet.core.ScreenLink
import com.stellaforge.moonlet.core.chat.AskCard
import com.stellaforge.moonlet.core.chat.Band
import com.stellaforge.moonlet.core.chat.ChatDo
import com.stellaforge.moonlet.core.chat.ChatItem
import com.stellaforge.moonlet.core.chat.ChatView
import com.stellaforge.moonlet.core.chat.Waiting
import com.stellaforge.moonlet.core.chat.WaitingItem
import com.stellaforge.moonlet.core.ui.DEFAULT_SKELETON
import com.stellaforge.moonlet.ui.common.LocalBottomBarInset
import com.stellaforge.moonlet.ui.common.LocalChromeVisibility
import com.stellaforge.moonlet.ui.common.LocalSnackbar
import com.stellaforge.moonlet.ui.common.LocalTopBarInset
import com.stellaforge.moonlet.ui.common.ScreenContentPadding
import com.stellaforge.moonlet.ui.common.ScreenEdge
import com.stellaforge.moonlet.ui.common.ScreenScaffold
import com.stellaforge.moonlet.ui.common.ScreenSide
import com.stellaforge.moonlet.ui.common.insetPadding
import com.stellaforge.moonlet.ui.common.scrolledState
import com.stellaforge.moonlet.ui.components.BadgedIconButton
import com.stellaforge.moonlet.ui.components.BottomFade
import com.stellaforge.moonlet.ui.components.BottomFadeAbove
import com.stellaforge.moonlet.ui.components.ButtonVariant
import com.stellaforge.moonlet.ui.components.EmptyState
import com.stellaforge.moonlet.ui.components.KeyedRows
import com.stellaforge.moonlet.ui.components.MoonletButton
import com.stellaforge.moonlet.ui.components.MoonletDropdownMenu
import com.stellaforge.moonlet.ui.components.StatusIndicator
import com.stellaforge.moonlet.ui.components.StatusStyle
import com.stellaforge.moonlet.ui.components.bleed
import com.stellaforge.moonlet.ui.components.floatingEdge
import com.stellaforge.moonlet.ui.components.floatingShadow
import com.stellaforge.moonlet.ui.components.NovaButton
import com.stellaforge.moonlet.ui.components.glyphNamed
import com.stellaforge.moonlet.ui.components.showUndo
import com.stellaforge.moonlet.ui.griffin.listState
import com.stellaforge.moonlet.ui.sdui.AnswerChip
import com.stellaforge.moonlet.ui.sdui.AnswerComposer
import com.stellaforge.moonlet.ui.sdui.ChatComposer
import com.stellaforge.moonlet.ui.sdui.DecisionComposer
import com.stellaforge.moonlet.ui.sdui.FAB_SHADOW
import com.stellaforge.moonlet.ui.sdui.FILLER_KEY
import com.stellaforge.moonlet.ui.sdui.FloatingIn
import com.stellaforge.moonlet.ui.sdui.JumpToBottom
import com.stellaforge.moonlet.ui.sdui.LocalBodyWidth
import com.stellaforge.moonlet.ui.sdui.QueueIn
import com.stellaforge.moonlet.ui.sdui.SEARCH_ANIM_MS
import com.stellaforge.moonlet.ui.sdui.SelectableText
import com.stellaforge.moonlet.ui.sdui.SkeletonBody
import com.stellaforge.moonlet.ui.sdui.StickBottom
import com.stellaforge.moonlet.ui.sdui.ToolChip
import com.stellaforge.moonlet.ui.sdui.OocInput
import com.stellaforge.moonlet.ui.sdui.composerBottom
import com.stellaforge.moonlet.ui.sdui.copyNotice
import com.stellaforge.moonlet.ui.sdui.dismissComposerOnTap
import com.stellaforge.moonlet.ui.sdui.dockHeightLimit
import com.stellaforge.moonlet.ui.sdui.enterSends
import com.stellaforge.moonlet.ui.sdui.keepLinksWhole
import com.stellaforge.moonlet.ui.sdui.rememberPlusTiles
import com.stellaforge.moonlet.ui.sdui.rememberStickBottom
import com.stellaforge.moonlet.ui.sdui.stickBottom
import com.stellaforge.moonlet.ui.sdui.whenShown
import com.stellaforge.moonlet.ui.theme.Inset
import com.stellaforge.moonlet.ui.theme.IconSize
import com.stellaforge.moonlet.ui.components.RoundIconButton
import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.gestures.awaitFirstDown
import androidx.compose.foundation.gestures.waitForUpOrCancellation
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.input.pointer.PointerEventPass
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.text.font.FontWeight
import com.stellaforge.moonlet.ui.theme.MoonletIcons
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.theme.Radius
import com.stellaforge.moonlet.ui.theme.ReadingText
import com.stellaforge.moonlet.ui.theme.Space
import com.stellaforge.moonlet.ui.theme.keepWords
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.launch
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject

/** 그림·파일 링크의 상대 주소("/api/cc/file?…")를 풀 서버 주소(집 Wi-Fi면 LAN). */
internal val LocalChatBase = staticCompositionLocalOf { "" }

/** 이 화면이 그리는 route — 앱이 SDUI 대신 이 화면을 연다(LEADER-704). 옛 앱은 같은 route를 SDUI로 받는다. */
internal const val CHAT_SESSION_ROUTE = "admin.cc/session"

/** 본문 줄 key(서버 줄 key와 겹치지 않는 이름). */
/** 입력창 칩 type — 롤플레이 OOC 칩(UX-371, 서버 cc_view OOC_TOOL). */
internal const val OOC_TOOL = "ooc"
private const val ARCHIVED = "#archived"
private const val CHIPS = "#chips"
private const val MORE = "#more"
private const val LIVE = "#live"
private const val EMPTY = "#empty"

/**
 * 네이티브 그리핀 대화 화면(집주인 지시 LEADER-704). 지금 SDUI 대화(렌더러 25)와 같은 자리·같은 동작:
 * 상단 바(제목 · 상태·레포 부제 · [⋮] 세션 메뉴) → 대화(보관 카드 · 칩 · [이전 보기] · 지난 대화 · 지금 턴 · 질문 카드) →
 * 대화 왼쪽 위 tf 진행 버튼(LEADER-781) · 입력창 바로 위 대기 말풍선 → 맨 아래 떠 있는 두 줄 카드 입력창.
 * [onOpen]: 앱 안 화면(route·params)을 지금 탭 스택에 쌓는다. [onOpenUrl]: 바깥 주소를 브라우저로. [onLeave]: 보관한 뒤 목록으로.
 */
@OptIn(ExperimentalLayoutApi::class)
@Composable
internal fun ChatSessionScreen(
    session: ChatSession,
    invalidations: Flow<Set<String>>,
    listState: LazyListState,
    baseUrl: String,
    onBack: (() -> Unit)?,
    onOpen: (String, Map<String, String>) -> Unit,
    onOpenUrl: (String) -> Unit,
    onLeave: () -> Unit,
    onClose: (() -> Unit)? = null,
    onFold: (() -> Unit)? = null,
    live: Boolean = true,
    /** 다른 화면 안에 끼워 넣을 때 머리 줄 대신 그릴 것(브리핑 기사 상세 노바 시트 — 시트가 제 머리를 그린다). null이면 화면 머리 줄. */
    header: (@Composable () -> Unit)? = null,
) {
    if (live) RunWhileStarted(session) { session.run(invalidations) }
    val v = session.view
    val frame = LocalSnackbar.current
    val snackbar = frame?.host ?: remember { SnackbarHostState() }
    @Suppress("DEPRECATION")
    val clipboard = LocalClipboardManager.current
    var sheet by remember { mutableStateOf<ChatSheet?>(null) }
    var confirm by remember { mutableStateOf<ChatDo?>(null) }
    // 글 안 링크: 이 대화 안 답 참조면 그 답으로(LEADER-754), 앱 안 주소면 그 화면, 아니면 브라우저(SDUI open_url과 같다)
    val openLink: (String) -> Unit = remember(session, onOpen, onOpenUrl) {
        { url ->
            val ref = answerRef(url)
            if (ref != null && ref.first == session.sid) session.goToAnswer(ref.second)
            else ScreenLink.parse(url)?.let { onOpen(it.route, it.params) } ?: onOpenUrl(url)
        }
    }
    val perform: (ChatDo) -> Unit = { d -> session.perform(d) { confirm = it } }
    val copy: (String, String) -> Unit = { text, message ->
        clipboard.setText(AnnotatedString(text))
        copyNotice(message)?.let { m -> session.toast(m) }
    }
    LaunchedEffect(session) {
        session.events.collect { e ->
            when (e) {
                is ChatSessionEvent.Toast -> launch {
                    val undo = e.undo
                    if (undo == null || e.undoLabel == null) snackbar.showSnackbar(e.message, withDismissAction = true)
                    else if (snackbar.showUndo(e.message, e.undoLabel)) session.perform(undo)
                }
                is ChatSessionEvent.Copy -> copy(e.text, e.message.orEmpty())
                is ChatSessionEvent.Open -> onOpen(e.route, e.params)
                is ChatSessionEvent.OpenUrl -> openLink(e.url)
                ChatSessionEvent.Back -> onLeave()
            }
        }
    }
    CompositionLocalProvider(LocalChatBase provides baseUrl) {
        ReadingText(true) {
            ScreenScaffold(
                title = session.title ?: "",
                loading = session.loading,
                error = session.error,
                onBack = onBack,
                leading = onFold?.let { fold -> { IconButton(onClick = fold) { Icon(MoonletIcons.PanelClose, contentDescription = "왼쪽 칸 접기") } } },
                actions = {
                    // 대화 안 찾기(LEADER-724 3) — 다시 누르면 닫는다
                    if (v != null && !v.off) IconButton(onClick = { if (session.find.open) session.find.close() else session.find.open = true },
                        modifier = Modifier.testTag("find-open")) {
                        Icon(MoonletIcons.Search, contentDescription = "대화에서 찾기")
                    }
                    // 이 세션 전용 노바(UX-366 — 롤플레이 세션의 페르소나·씬 도우미): 서버가 대상을 줄 때만, DS 규칙대로 [⋮] 바로 왼쪽
                    val nova = v?.nova
                    if (v != null && !v.off && nova != null) NovaButton(nova, onOpen)
                    if (v != null && !v.off) IconButton(onClick = { sheet = ChatSheet.Menu }, modifier = Modifier.testTag("session-menu")) {
                        Icon(MoonletIcons.MoreVert, contentDescription = "세션 메뉴")
                    }
                    onClose?.let { IconButton(onClick = it) { Icon(MoonletIcons.Close, contentDescription = "닫기") } }
                },
                scrolled = v != null && listState.scrolledState(),
                subtitle = v?.subtitle,
                titleIcon = glyphNamed(v?.glyph), // 노바 대화: [←] [노바 문양] 제목(UX-232)
                header = header,
            ) {
                when {
                    v == null -> if (session.error == null) Box(Modifier.padding(ScreenContentPadding)) { SkeletonBody(DEFAULT_SKELETON) }
                    v.off -> Column(Modifier.padding(ScreenContentPadding)) {
                        EmptyState("세션 엔진이 꺼져 있어요", icon = MoonletIcons.Terminal, error = true)
                        Text("이 맥에서 Claude Code를 띄우는 세션 엔진이 아직 설치되지 않았거나 멈춰 있어요. 엔진이 다시 뜨면 이 화면이 저절로 이어져요.".keepWords(),
                            style = MaterialTheme.typography.bodySmall, color = MoonletTheme.colors.textMuted)
                    }
                    else -> Conversation(v, session, listState, openLink, copy, perform) { s -> sheet = s }
                }
            }
            sheet?.let { s -> ChatSheetHost(s, session.title.orEmpty(), v?.menu.orEmpty(), { n, a -> session.op(n, a) }, { sheet = it }, perform) }
            confirm?.let { d ->
                AlertDialog(
                    onDismissRequest = { confirm = null },
                    text = { Text(d.confirm.orEmpty().keepWords()) },
                    confirmButton = { TextButton(onClick = { confirm = null; session.perform(d, confirmed = true) }) { Text("확인") } },
                    dismissButton = { TextButton(onClick = { confirm = null }) { Text("취소") } },
                )
            }
        }
    }
}

/** 화면 본문: 대화 목록 + 입력창 자리. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun Conversation(
    v: ChatView,
    session: ChatSession,
    listState: LazyListState,
    open: OpenLink,
    copy: (String, String) -> Unit,
    perform: (ChatDo) -> Unit,
    openSheet: (ChatSheet) -> Unit,
) {
    val c = MoonletTheme.colors
    val density = LocalDensity.current
    // 답하는 중에 보낸 글은 대화 흐름에 끼지 않고 입력창 위 대기열에 뜬다(LEADER-656·730)
    val shown = session.pending.filterNot { it.inQueue }
    val queued = session.pending.filter { it.inQueue }
    // 대화 화면은 폰 탭 바를 치운다(DV-411) — SDUI 대화 화면과 같다
    LocalChromeVisibility.current?.let { chrome ->
        DisposableEffect(chrome) {
            chrome.chatScreen = true
            onDispose { chrome.chatScreen = false }
        }
    }
    val keys = buildList {
        if (v.closed) add(ARCHIVED)
        if (v.chips.isNotEmpty()) add(CHIPS)
        if (v.more) add(MORE)
        v.items.forEach { add(it.key) }
        if (v.live != null) add(LIVE)
        v.asks.forEach { add("ask:${it.id}") }
        shown.forEach {
            if (it.divider != null) add(it.dividerKey)
            add(it.key)
        }
        if (v.empty != null && shown.isEmpty()) add(EMPTY)
    }
    // 다시 열면 마지막에 보던 자리로(LEADER-724 3) — 목록에서 다시 들어와도, 앱을 껐다 켜도. 맨 아래에서 떠났고 그 뒤 새 답이 없으면
    // 늘 그렇듯 맨 아래부터, 새 답이 왔으면 떠날 때 보던 자리부터(LEADER-886 — 어디부터 새 답인지 찾지 않게)
    val restore = remember(session) { session.takeRestore() }
    val stick = rememberStickBottom(listState, startTop = restore != null)
    stick.keys = keys
    var restored by remember(session) { mutableStateOf(false) }
    LaunchedEffect(session) {
        if (restore != null) {
            stick.hush = true
            val stale = session.stale
            restoreSpot(restore, stick, listState, settled = !stale)
            // 기기에 둔 대화(떠날 때의 것)로 열었으면 새 답을 받은 뒤 한 번 더 맞춘다 — 옛 대화는 아래가 짧아 그 자리까지 못 내려갔을 수 있다.
            // 그새 사람이 움직였으면 그 자리를 둔다
            if (stale) {
                withFrameNanos {}
                val at = listState.firstVisibleItemIndex to listState.firstVisibleItemScrollOffset
                snapshotFlow { session.stale }.first { !it }
                laidOut()
                if (at == listState.firstVisibleItemIndex to listState.firstVisibleItemScrollOffset) restoreSpot(restore, stick, listState, settled = true)
            }
            withFrameNanos {}
            stick.resume()
        }
        restored = true
    }
    // 되돌리기 전의 자리(맨 위)로 덮어쓰지 않게 되돌린 뒤부터 적는다
    if (restored) LaunchedEffect(session, listState) {
        snapshotFlow { scrollSpot(listState) }.collect(session::keepScroll)
    }
    // 화면을 연 채 앱을 배경으로 보냈다 돌아와도 같다(LEADER-886): 배경 동안 온 답을 따라 내려가지 않고, 돌아와 받은 뒤 새 답이 없으면 다시 따라간다
    val lifecycle = LocalLifecycleOwner.current.lifecycle
    LaunchedEffect(session, stick, lifecycle) {
        var seen: Int? = null
        lifecycle.currentStateFlow.collect { now ->
            val shown = now.isAtLeast(Lifecycle.State.STARTED)
            if (!shown && seen == null) {
                seen = session.fresh
                stick.away()
            } else if (shown && seen != null) {
                val before = seen!!
                seen = null
                snapshotFlow { session.fresh }.first { it > before }
                laidOut()
                stick.resume()
            }
        }
    }
    val find = session.find
    val word = if (find.open) findWord(find.query) else ""
    val hits = remember(v.items, word) { findHits(v.items, word) }
    var findHeight by remember { mutableStateOf(0) }
    // 글이 바뀌어 고른 줄이 빠지면 가장 최근 맞은 줄로
    LaunchedEffect(hits) { if (find.at !in hits) find.at = hits.lastOrNull() }
    LaunchedEffect(find.at) {
        val key = find.at ?: return@LaunchedEffect
        // 접힌 도구 묶음 안에서 맞았으면 펼쳐 보인다
        v.items.firstOrNull { it.key == key && it.type == "tools" }?.let {
            if (session.unfolded[key] != true && word !in findWord(it.title)) session.toggleFold(key)
        }
        val i = keys.indexOf(key)
        if (i >= 0) listState.animateScrollToItem(i, -findHeight)
    }
    val markOf = { key: String -> if (word.isEmpty()) FindMark() else FindMark(word, key == find.at) }
    // 답 참조를 누르면(LEADER-754) 그 답 첫 줄을 상단 바 바로 아래로(찾기와 같은 방식) 옮기고, 그 답 덩어리 뒤를 accent_soft로 칠했다가 지운다
    var flashKeys by remember { mutableStateOf<Set<String>>(emptySet()) }
    val flash = remember { Animatable(0f) }
    LaunchedEffect(session.jump) {
        val key = session.jump?.first ?: return@LaunchedEffect
        val answer = answerKeys(v.items, key)
        val i = answer.firstOrNull()?.let(keys::indexOf) ?: -1
        if (i < 0) return@LaunchedEffect
        flashKeys = answer.toSet()
        flash.snapTo(1f)
        withFrameNanos {} // 앞 대화를 받아 온 뒤면 [이전 보기]의 자리 되돌리기가 먼저 끝나게 — 그 스크롤이 이 이동을 끊지 않는다
        listState.animateScrollToItem(i)
        flash.animateTo(0f, tween(FLASH_MILLIS))
        flashKeys = emptySet()
    }
    val gapPx = with(density) { 12.dp.toPx() }
    val flashOf = { key: String ->
        if (key in flashKeys) Modifier.drawBehind {
            // 줄 사이 틈까지 덮어 한 덩어리로 보이게 위아래로 틈의 반씩 넓힌다
            drawRect(c.accentSoft.copy(alpha = flash.value), Offset(0f, -gapPx / 2), Size(size.width, size.height + gapPx))
        } else Modifier
    }
    val jump = rememberCoroutineScope()
    // 상단 바 몫은 배치 때 읽는다(#601) — 대화 화면이 상단 바가 숨는 동안 매 프레임 다시 구성되지 않게
    val barTop = LocalTopBarInset.current
    val rowGap = 12.dp
    // 보낸 뒤 새 pin(방금 보낸 내 말 줄)을 맨 위에 붙인다(LEADER-643). 앞 메시지 끝이 상단 바 아래끝에 닿게(LEADER-680·686)
    val lift = with(density) { (ScreenEdge - rowGap).coerceAtLeast(0.dp).roundToPx() }
    // 보내자마자 띄운 말풍선을 먼저 붙이고, 서버의 내 말 줄이 오면 붙임만 그 줄로 넘긴다(LEADER-724 1).
    // 내 말 바로 위에 시간 구분선이 있으면 그 구분선 줄을 붙인다 — 말풍선 위에 미리 그린 구분선과 같은 자리라 넘길 때 움직이지 않는다(LEADER-780)
    val serverPin = v.pin?.let { p -> "time:" + p.removePrefix("ev:") }?.takeIf { it in keys } ?: v.pin
    val pin = shown.lastOrNull()?.pinKey ?: serverPin
    // 말풍선이 서버 줄로 바뀌는 그 배치에서 첫 줄을 서버 줄로 잡는다 — 옛 번호 자리로 한 프레임 튀지 않게(LEADER-880)
    stick.pinned?.let { held -> if (held.startsWith(PENDING_PREFIX) && held !in keys) stick.anchor(held, pin, keys.indexOf(pin)) }
    LaunchedEffect(stick, pin) {
        val held = stick.pinned
        if (held != null && held.startsWith(PENDING_PREFIX) && held !in keys) stick.handOver(held, pin, keys.indexOf(pin))
        else stick.onPin(pin, keys.indexOf(pin), lift)
    }
    rememberOlder(v, session, listState, keys)
    val focus = LocalFocusManager.current
    val barInset = LocalBottomBarInset.current
    val spot = LocalSnackbar.current
    if (spot != null) DisposableEffect(spot) { onDispose { spot.composerHeight = 0.dp } }
    val waiting = v.waiting.orEmpty(queued)
    ComposerLayout(
        Modifier.fillMaxSize().onPreviewKeyEvent { screenKey(it, session) },
        composer = {
            Column(
                Modifier.fillMaxWidth()
                    // 스낵바는 화면 틀(Shell)에 있어 같은 측정 단계에 못 든다 — 그쪽만 크기를 적어 알린다
                    .onSizeChanged { size -> spot?.composerHeight = with(density) { size.height.toDp() } }
                    .padding(bottom = composerBottom(barInset)),
            ) {
                QueueIn(waiting) { WaitingQueue(it, session, Modifier.fillMaxWidth()) }
                v.reconnecting?.let { Dock(it) }
                // 대기열로 보낸 글도 붙이기를 건다 — 그 글이 실제 턴이 되어 새 내 말 줄(새 pin)이 오면 그때 붙인다. 그 전에는 pin이 그대로라
                // 아무 일도 없다(LEADER-730). 걸지 않으면 그 턴은 맨 아래를 따라갔다(LEADER-1477).
                // 선택지 카드 답은 새 내 말 줄이 없어 붙일 줄이 없다 — 지금 자리를 지킨다
                Composer(v, session, open, perform, openSheet, onAnswer = stick::stay) { stick.arm(serverPin) }
            }
        },
    ) { composerHeight -> Box(Modifier.fillMaxSize()) {
        Box(Modifier.fillMaxSize().dismissComposerOnTap(focus).closePickOnTap(session)) {
            LazyColumn(
                Modifier.fillMaxSize().bleed(ScreenSide).stickBottom(stick, listState).testTag("griffin-list"),
                state = listState,
                verticalArrangement = Arrangement.spacedBy(rowGap),
                contentPadding = insetPadding(barTop, ScreenEdge, composerHeight + BottomFadeAbove),
            ) {
                if (v.closed) item(key = ARCHIVED) { Page { ArchivedCard(session) } }
                if (v.chips.isNotEmpty()) item(key = CHIPS) {
                    Page {
                        FlowRow(horizontalArrangement = Arrangement.spacedBy(Space.SM), verticalArrangement = Arrangement.spacedBy(Space.SM)) {
                            v.chips.forEach { chip ->
                                MoonletButton(chip.label, { perform(chip.action ?: return@MoonletButton) }, variant = ButtonVariant.TONAL,
                                    icon = MoonletIcons.named(chip.icon))
                            }
                        }
                    }
                }
                if (v.more) item(key = MORE) {
                    Page {
                        Box(Modifier.fillMaxWidth().padding(vertical = Space.XS).testTag("load-more"), contentAlignment = Alignment.Center) {
                            if (session.loadingMore) CircularProgressIndicator(Modifier.size(20.dp), strokeWidth = 2.dp)
                            else TextButton(onClick = session::loadMore) { Text("이전 보기") }
                        }
                    }
                }
                // [✎ 수정] 중(LEADER-1228): 고치는 말 아래 지워질 대화는 흐리게(알파 0.4)
                val editAt = session.editing?.key?.let { k -> v.items.indexOfFirst { it.key == k } } ?: -1
                v.items.forEachIndexed { i, it ->
                    // 줄 하나 = 고르기 범위 하나 — 내 말·답도 끌어(폰은 길게 눌러) 고른다(LEADER-742, 말풍선 메뉴는 없앴다)
                    item(key = it.key, contentType = it.type) {
                        CompositionLocalProvider(LocalFindMark provides markOf(it.key)) {
                            val dim = if (editAt in 0 until i) Modifier.alpha(EDIT_DIM).testTag("edit-dim") else Modifier
                            Page(flashOf(it.key).then(dim)) { SelectableText { ChatRow(it, session, open, copy) } }
                        }
                    }
                }
                v.live?.let { live -> item(key = LIVE) { Page { SelectableText { LiveRows(live, session, open, copy) } } } }
                v.asks.forEach { ask -> item(key = "ask:${ask.id}") { Page { AskCardView(ask, session, onAnswer = stick::stay) } } }
                shown.forEach { p ->
                    p.divider?.let { label ->
                        item(key = p.dividerKey, contentType = "time") {
                            Page { SelectableText { ChatRow(ChatItem(p.dividerKey, "time", label = label), session, open, copy) } }
                        }
                    }
                    item(key = p.key, contentType = "user") { Page { SelectableText { PendingBubble(p, session, open, copy) } } }
                }
                if (shown.isEmpty()) v.empty?.let { g -> item(key = EMPTY) { GreetingView(g) } }
                // 붙인 내 말이 답이 짧아도 맨 위에 머물게 목록 끝을 채우는 빈 칸
                if (stick.pinned != null) item(key = FILLER_KEY) { Spacer(Modifier.height(with(density) { stick.filler.toDp() })) }
            }
            // 카드 입력창(그 위 대기 말풍선·다시 연결 띠까지) 뒤로 대화가 바탕색에 옅어지며 들어간다 — 입력창 아래로 비치지 않는다(LEADER-862·690)
            BottomFade(c.bg, barInset, composerHeight)
            // "맨 아래로"는 [+ 새 세션]과 같은 움직임으로 생기고 사라진다(issue #603, SDUI와 같다)
            FloatingIn(stick.jumpShown, Modifier.align(Alignment.BottomCenter).padding(bottom = composerHeight + Space.SM).offset(y = FAB_SHADOW)) { pad ->
                JumpToBottom(onClick = whenShown { jump.launch { stick.jump(animate = true) } }, modifier = pad)
            }
        }
        // 찾기 칸은 위에서 칸 높이 절반만큼 내려오며 나타나고 거꾸로 사라진다. 같은 자리의 tf 진행 버튼과 엇갈려 바뀐다(issue #603)
        val gap = with(density) { Space.SM.roundToPx() }
        AnimatedVisibility(find.open, Modifier.align(Alignment.TopCenter).padding(insetPadding(barTop, Space.SM)).padding(horizontal = Inset.PAGE),
            enter = fadeIn(tween(SEARCH_ANIM_MS)) + slideInVertically(tween(SEARCH_ANIM_MS, easing = FastOutSlowInEasing)) { -it / 2 },
            exit = fadeOut(tween(SEARCH_ANIM_MS)) + slideOutVertically(tween(SEARCH_ANIM_MS, easing = FastOutSlowInEasing)) { -it / 2 }) {
            FindBar(find, hits, Modifier.onSizeChanged { findHeight = it.height + gap * 2 })
        }
        // tf 진행은 대화 왼쪽 위에 뜬 버튼(LEADER-781) — 찾기 칸이 열려 있으면 같은 자리라 흐려지며 숨긴다
        v.band?.let { band ->
            AnimatedVisibility(!find.open, Modifier.align(Alignment.TopStart).padding(insetPadding(barTop, Space.SM)).padding(start = Inset.PAGE),
                enter = fadeIn(tween(SEARCH_ANIM_MS)), exit = fadeOut(tween(SEARCH_ANIM_MS))) {
                TfBand(band, perform, Modifier)
            }
        }
    } }
}

private enum class ComposerSlot { Composer, Body }

/**
 * 입력창을 먼저 재고, 그 높이로 본문(대화 목록의 아래 여백·[↓] 자리)을 같은 측정 단계에서 잰다(issue #599).
 * 입력창 높이를 onSizeChanged로 상태에 적어 목록이 읽으면 다음 프레임에야 따라와, 여러 줄 입력·키보드·대기 말풍선이 바뀌는 동안
 * 목록 끝과 [↓]가 한 프레임 늦게 움직였다. 본문을 깔고 그 위 바닥 가운데에 입력창을 얹는다.
 */
@Composable
internal fun ComposerLayout(
    modifier: Modifier = Modifier,
    composer: @Composable () -> Unit,
    body: @Composable (composerHeight: Dp) -> Unit,
) {
    SubcomposeLayout(modifier) { cs ->
        val bar = subcompose(ComposerSlot.Composer, composer).map { it.measure(cs.copy(minWidth = 0, minHeight = 0)) }
        val barHeight = bar.maxOfOrNull { it.height } ?: 0
        // 본문 폭은 같은 측정 단계에서 넘긴다 — 카드 여러 열(grid, 렌더러 43)이 열 수를 한 프레임 늦지 않게 고른다
        val width = cs.maxWidth.takeIf { cs.hasBoundedWidth }?.toDp()
        val main = subcompose(ComposerSlot.Body) {
            CompositionLocalProvider(LocalBodyWidth provides width) { body(barHeight.toDp()) }
        }.map { it.measure(cs) }
        val w = cs.maxWidth
        val h = cs.maxHeight
        layout(w, h) {
            main.forEach { it.place(0, 0) }
            bar.forEach { it.place((w - it.width) / 2, h - it.height) }
        }
    }
}

/**
 * 기기에 둘 스크롤 자리(LEADER-724 3): 보이는 첫 대화 줄(서버 key)과 그 줄 위끝에서 내려 본 양(px, [LazyListState.scrollToItem]의 scrollOffset).
 * 맨 아래면 마지막으로 보인 대화 줄도 적는다([ScrollSpot.end], LEADER-886) — 다음에 열 때 그 뒤에 새 답이 왔는지 본다.
 * 앱이 붙인 줄(# 머리·질문 카드)은 다음에 없을 수 있어 건너뛴다. 보이는 대화 줄이 없으면 null(맨 아래부터).
 */
private fun scrollSpot(state: LazyListState): ScrollSpot? {
    // visibleItemsInfo에는 화면 위로 벗어난 줄(고르기 칸이 붙잡아 둔 것)도 끼므로 첫 보이는 줄부터 본다(LEADER-742)
    val shown = state.layoutInfo.visibleItemsInfo.filter { it.index >= state.firstVisibleItemIndex }
    val first = shown.firstOrNull() ?: return null
    val rows = shown.filter { (it.key as? String)?.let(::savedRow) == true }
    val row = rows.firstOrNull() ?: return null
    val end = if (state.canScrollForward) null else rows.last().key as String
    return ScrollSpot(row.key as String, state.firstVisibleItemScrollOffset - (row.offset - first.offset), end)
}

/**
 * 방금 바뀐 대화가 목록에 배치될 때까지 기다린다. 프레임 시작(withFrameNanos)은 그 프레임의 구성·배치보다 앞이라, 한 프레임만 기다리면
 * 줄 key([StickBottom.keys])와 "아래 남음"이 아직 옛 대화의 것이다 — 다음 프레임 시작이면 배치를 마쳤다.
 */
private suspend fun laidOut() {
    withFrameNanos {}
    withFrameNanos {}
}

/** 다음에도 있을 서버 대화 줄인가 — 앱이 붙인 줄(# 머리)·질문 카드는 아니다. */
private fun savedRow(key: String) = !key.startsWith("#") && !key.startsWith("ask:")

/**
 * 기기에 둔 자리로 간다. 맨 아래에서 떠났고([ScrollSpot.end]) 그 뒤에 새 줄(답·지금 턴·질문 카드)이 없으면 맨 아래로, 그 밖에는 보던 첫 줄 자리로.
 * 그 줄이 지금 대화에 없으면 맨 아래로. [settled]가 아니면(기기에 둔 옛 대화 — 새 답을 아직 못 받음) 맨 아래로 가 따라가기를 켜지 않고
 * 보던 줄 자리로만 간다 — 받은 뒤 다시 부른다.
 */
private suspend fun restoreSpot(spot: ScrollSpot, stick: StickBottom, state: LazyListState, settled: Boolean) {
    val keys = stick.keys
    val end = spot.end?.let(keys::indexOf) ?: -1
    val newer = spot.end == null || end < 0 || keys.subList(end + 1, keys.size).any { !it.startsWith(PENDING_PREFIX) }
    val i = keys.indexOf(spot.anchor)
    when {
        i >= 0 && (newer || !settled) -> state.scrollToItem(i, spot.offset)
        settled -> stick.jump()
    }
}

/** 본문 한 덩이의 자리: 칸 폭을 다 쓰고 좌우에 화면 여백(SDUI PageColumn과 같다). */
@Composable
private fun Page(modifier: Modifier = Modifier, content: @Composable () -> Unit) {
    Box(modifier.fillMaxWidth().padding(horizontal = Inset.PAGE)) { content() }
}

/** 답 참조로 옮겨 간 답을 칠한 면이 사라지는 시간(LEADER-754, 약 1.2초). */
internal const val FLASH_MILLIS = 1200

/**
 * [이전 보기](SDUI load_more, LEADER-612·628): 그 줄이 한 번 화면 밖에 있다가 보이면 옛 대화 한 쪽을 더 받는다(처음 열 때 한꺼번에 그려진 것으로는 부르지 않는다).
 * 다만 맨 아래인 채로 그 줄이 보이면(대화가 화면을 다 못 채움) 스크롤 없이 받고, 다 찰 때까지 한 쪽씩 잇는다 — 서버가 more를 끄거나(MAX_PAGES) 받기에 실패하면 멈춘다(issue #572).
 * 받는 동안 보이는 대화 줄을 모두 앵커로 적어 두고, 새 쪽이 오면 그중 남은 첫 줄을 같은 자리로 되돌린다 — 위에 옛 대화가 붙어도 보던 자리가 튀지 않는다.
 * 페이지 경계 줄(첫 시각 구분선 time:·도구 묶음 tools:)은 옛 대화가 붙으면 key가 바뀌거나 사라지므로 한 줄만 적으면 되돌리지 못한다(LEADER-628).
 */
@Composable
private fun rememberOlder(v: ChatView, session: ChatSession, listState: LazyListState, keys: List<String>) {
    var want by remember { mutableStateOf<Int?>(null) }
    val anchor = remember { arrayOfNulls<List<Pair<String, Int>>>(1) }
    val latest by rememberUpdatedState(v)
    // 직접 누른 [이전 보기]도 같은 앵커를 쓴다
    val pages = session.pages
    LaunchedEffect(pages) { if (session.loadingMore && want == null) want = pages }
    LaunchedEffect(listState) {
        snapshotFlow {
            val w = want
            if (w == null || latest.pages >= w) return@snapshotFlow null
            listState.layoutInfo.visibleItemsInfo
                .mapNotNull { info -> (info.key as? String)?.takeIf { !it.startsWith("#") }?.let { it to info.offset } }
                .takeIf { it.isNotEmpty() }
        }.collect { if (it != null) anchor[0] = it }
    }
    if (v.more) LaunchedEffect(listState, v.pages) {
        var hidden = false
        snapshotFlow {
            val shown = listState.layoutInfo.visibleItemsInfo
            // 목록이 맨 아래인데 [이전 보기]가 보인다 = 대화가 화면을 다 못 채웠다 — 스크롤하지 않아도 앞을 받는다(issue #572)
            if (shown.isEmpty()) null else shown.any { it.key == MORE } to !listState.canScrollForward
        }.collect { state ->
            val (visible, short) = state ?: return@collect
            when {
                !visible -> hidden = true
                (hidden || short) && !session.loadingMore -> {
                    hidden = false
                    session.loadMore()
                }
            }
        }
    }
    LaunchedEffect(v) {
        val w = want ?: return@LaunchedEffect
        if (v.pages < w) {
            if (!session.loadingMore) want = null // 못 받음 — 다음에 다시
            return@LaunchedEffect
        }
        want = null
        val seen = anchor[0] ?: return@LaunchedEffect
        anchor[0] = null
        val a = seen.firstOrNull { it.first in keys } ?: return@LaunchedEffect
        listState.scrollToItem(keys.indexOf(a.first), -a.second)
    }
}

/**
 * 서버 대기열 뒤에 보내자마자 띄운 대기 글([PendingSend.inQueue])을 붙인다(LEADER-730). 아직 서버에 없는 글은 id가 음수라 [취소]가 없다.
 * 대기 글은 보낸 id(cid)를 실어 서버 말풍선이 같은 cid로 오면 같은 줄로 이어진다(issue #603) — 이미 서버에 실린 글은 다시 붙이지 않는다.
 * 둘 다 없으면 null(대기열을 그리지 않는다).
 */
internal fun Waiting?.orEmpty(queued: List<PendingSend>): Waiting? {
    val landed = this?.items.orEmpty().mapNotNullTo(HashSet()) { it.cid }
    val mine = queued.filter { it.cid !in landed }.mapIndexed { i, p ->
        WaitingItem(-1 - i, p.text, p.files.map { it.name }, cid = p.cid, ooc = p.ooc.ifEmpty { null })
    }
    if (mine.isEmpty()) return this
    return (this ?: Waiting()).let { it.copy(items = it.items + mine) }
}

/** 대기 말풍선 줄 key: 보낸 id(cid)가 있으면 그것 — 보내자마자 띄운 말풍선이 서버 말풍선으로 바뀌어도 움직이지 않는다(issue #603). */
internal val WaitingItem.rowKey: String get() = cid?.let { "c:$it" } ?: "w:$id"

/**
 * 답하는 중에 보낸 대기 말풍선(LEADER-656, Claude 앱): 입력창 바로 위 오른쪽 말풍선, 말풍선마다 [취소](LEADER-700),
 * 맨 아래 줄에만 [지금 보내기](도는 턴에 바로 넣을 수 있을 때 — 기다리는 글을 모두 보낸다. 모든 엔진 같은 뜻, LEADER-739).
 * 바로 넣을 길이 없는 엔진은 [지금 보내기]가 지금 답을 멈추고 보낸다 — 버튼 바로 왼쪽에 [Waiting.nowNote](#595, UX-190).
 * 멈추는 중이면 버튼 없이 그 글만. 글은 남는 너비를 채워 끝 정렬, 길면 두 줄로 접힌다(버튼을 밀지 않게).
 * 말풍선과 그 아래 버튼 줄이 한 줄([KeyedRows]) — 새 말풍선은 펼쳐지고, 빠진 것은 접히며(그동안 눌리지 않는다) 나머지가 밀린다(issue #603).
 */
@Composable
private fun WaitingQueue(w: Waiting, session: ChatSession, modifier: Modifier) {
    Column(modifier.testTag("screen-queue")) {
        KeyedRows(w.items.mapIndexed { i, item -> item.rowKey to @Composable { WaitingRow(w, i, item, session) } }) {
            Spacer(Modifier.height(Space.XS))
        }
    }
}

/** 대기 말풍선 하나와 그 아래 버튼 줄([취소] · 맨 아래면 옆 글·[지금 보내기]). */
@Composable
private fun WaitingRow(w: Waiting, i: Int, item: WaitingItem, session: ChatSession) {
    val type = MaterialTheme.typography
    Column(verticalArrangement = Arrangement.spacedBy(Space.XS)) {
        // 롤플레이 OOC 지시(UX-371): 대화 기록과 같은 점선 블록을 말풍선 위에
        item.ooc?.takeIf { it.isNotBlank() }?.let { o ->
            Row(Modifier.fillMaxWidth().padding(start = Space.XXL), horizontalArrangement = Arrangement.End) { OocBlock(o) }
        }
        if (item.ooc.isNullOrBlank() || item.text.isNotEmpty() || item.files.isNotEmpty()) Row(Modifier.fillMaxWidth().padding(start = Space.XXL), horizontalArrangement = Arrangement.End) {
            Column(Modifier.background(MaterialTheme.colorScheme.surfaceContainerHigh, RoundedCornerShape(Radius.LG))
                .padding(horizontal = Space.MD, vertical = Space.SM), verticalArrangement = Arrangement.spacedBy(Space.XS)) {
                if (item.text.isNotEmpty()) Text(item.text.keepWords(), style = type.bodyLarge, color = MoonletTheme.colors.text, maxLines = 6, overflow = TextOverflow.Ellipsis)
                item.files.forEach { Text("📎 $it", style = type.labelMedium, color = MoonletTheme.colors.textMuted, maxLines = 1) }
            }
        }
        val note = if (i == w.items.lastIndex) w.nowNote else ""
        val last = i == w.items.lastIndex && w.now
        if (item.id >= 0 || last || note.isNotEmpty()) Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.End,
            verticalAlignment = Alignment.CenterVertically) {
            if (item.id >= 0) {
                val cancelKey = session.busyKey("cancel_waiting", buildJsonObject { put("id", JsonPrimitive(item.id)) })
                MoonletButton("취소", { session.cancelWaiting(item.id) }, variant = ButtonVariant.TEXT, loading = session.busy[cancelKey] == true)
            }
            if (note.isNotEmpty()) Text(note.keepWords(), Modifier.weight(1f).testTag("queue-now-note"), style = type.labelMedium,
                color = MoonletTheme.colors.textMuted, textAlign = TextAlign.End, maxLines = 2, overflow = TextOverflow.Ellipsis)
            if (last) MoonletButton("지금 보내기", { session.op("send_now") }, variant = ButtonVariant.TEXT,
                loading = session.busy[session.busyKey("send_now")] == true)
        }
    }
}

/**
 * 입력창 바로 위 떠 있는 버블(SDUI dock, LEADER-587·590): 엔진에 다시 연결하는 중 안내. tf 진행은 좌상단 [TfBand]로 옮겼다(LEADER-781).
 * 대화는 버블 뒤로 흐르고, 높이는 화면의 30% + 머리 줄까지 — 넘으면 안에서 스크롤한다.
 */
@Composable
private fun Dock(reconnecting: String) {
    val c = MoonletTheme.colors
    val shape = RoundedCornerShape(Radius.LG)
    Surface(
        Modifier.fillMaxWidth().padding(top = Space.SM).dockHeightLimit().floatingShadow(shape, c.isDark).testTag("screen-dock"),
        shape = shape, color = c.surfaceRaised, contentColor = c.text, border = floatingEdge(c),
    ) {
        Row(Modifier.padding(horizontal = Space.MD, vertical = Space.XS), horizontalArrangement = Arrangement.spacedBy(Space.SM),
            verticalAlignment = Alignment.CenterVertically) {
            Icon(MoonletIcons.Refresh, contentDescription = null, tint = c.textMuted)
            Text(reconnecting.keepWords(), style = MaterialTheme.typography.bodySmall, modifier = Modifier.weight(1f))
        }
    }
}

/**
 * tf 진행(LEADER-582 → 587 → 590 → 781): 대화 왼쪽 위에 뜬 둥근 버튼(진행 중 개수 배지 — 내 답을 기다리는 일이 있으면 노랑).
 * 누르면 버튼 아래로 드롭다운 목록: 지시마다 [상태 점(내 답 기다림은 노란 알약) · 번호 · 담당] / 제목 두 줄까지(LEADER-797), 누르면 그 tf 티켓.
 * 접기 없이 모든 행, 맨 아래 [이 대화의 tf 지시 모두 보기]. 폭 = 화면 − 32dp(최대 360dp), 높이는 화면의 50%까지 — 넘으면 안에서 스크롤.
 */
@Composable
private fun TfBand(band: Band, perform: (ChatDo) -> Unit, modifier: Modifier) {
    val c = MoonletTheme.colors
    val type = MaterialTheme.typography
    var open by remember { mutableStateOf(false) }
    val window = with(LocalDensity.current) { LocalWindowInfo.current.containerSize.let { DpSize(it.width.toDp(), it.height.toDp()) } }
    val go = { d: ChatDo -> open = false; perform(d) }
    Box(modifier) {
        BadgedIconButton(MoonletIcons.Tree, "tf 진행 중 ${band.count}개", band.count, { open = true }, Modifier.testTag("tf-band"),
            tone = if (band.asks > 0) "human" else "accent")
        MoonletDropdownMenu(open, { open = false },
            Modifier.width((window.width - 32.dp).coerceIn(0.dp, 360.dp)).heightIn(max = window.height * 0.5f).testTag("tf-band-menu")) {
            band.rows.forEach { r ->
                Column(Modifier.fillMaxWidth().clickable(enabled = r.action != null) { r.action?.let(go) }
                    .padding(horizontal = Space.LG, vertical = Space.SM)) {
                    Row(horizontalArrangement = Arrangement.spacedBy(Space.SM), verticalAlignment = Alignment.CenterVertically) {
                        if (r.ask) StatusIndicator("내 답", "human") else StatusIndicator("", r.tone, StatusStyle.DOT)
                        Text(if (r.who.isEmpty()) r.id else "${r.id} · ${r.who}", style = type.labelSmall, color = c.textMuted,
                            maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f))
                    }
                    Text(r.title, style = type.bodyMedium, color = c.text, maxLines = 2, overflow = TextOverflow.Ellipsis)
                }
            }
            band.all?.let { all ->
                Box(Modifier.padding(horizontal = Space.SM)) { MoonletButton("이 대화의 tf 지시 모두 보기", { go(all) }, variant = ButtonVariant.TEXT) }
            }
        }
    }
}

/** [✎ 수정] 중 아래 대화를 흐리게 하는 알파(UX-374 "0.4 정도"). */
internal const val EDIT_DIM = 0.4f

/**
 * [✎ 수정] 중 입력창 바로 위 띠(LEADER-1228·UX-374): 연필 · "메시지 수정 중"(굵게) + "보내면 이 메시지부터 아래 대화가 지워져요" · 오른쪽 ✕(32dp 원).
 * 기존 답하기 입력창 머리([com.stellaforge.moonlet.ui.sdui.AnswerComposer])와 같은 부품·색(accentSoft 면, ✕ 원)을 쓴다.
 */
@Composable
private fun EditBand(onCancel: () -> Unit) {
    val c = MoonletTheme.colors
    val type = MaterialTheme.typography
    Row(Modifier.fillMaxWidth().padding(top = Space.SM).background(c.accentSoft, RoundedCornerShape(Radius.MD))
        .padding(start = Space.MD, end = Space.XS, top = Space.XS, bottom = Space.XS).testTag("edit-band"),
        horizontalArrangement = Arrangement.spacedBy(Space.SM), verticalAlignment = Alignment.CenterVertically) {
        Icon(MoonletIcons.Edit, contentDescription = null, tint = c.textMuted, modifier = Modifier.size(IconSize.M))
        Column(Modifier.weight(1f)) {
            Text("메시지 수정 중", style = type.labelMedium, fontWeight = FontWeight.Bold, color = c.text)
            Text("보내면 이 메시지부터 아래 대화가 지워져요", style = type.labelSmall, color = c.textMuted)
        }
        RoundIconButton(MoonletIcons.Close, "수정 그만두기", onCancel, Modifier.testTag("edit-cancel"),
            container = c.surfaceRaised, content = c.text, size = 32.dp, iconSize = 18.dp)
    }
}

/**
 * 목록에서 말풍선 밖을 누르면 뜬 [✎ 수정]을 닫는다(UX-374 안 C). 글 고르기 칸(SelectionContainer)이 마우스 누름을 소비해 소비 여부로는
 * 못 가른다 — 같은 누름에서 말풍선이 [ChatSession.pick]을 불렀으면(횟수가 바뀜) 두고, 아니면 닫는다. 끌기(스크롤·고르기)는 누름이 아니다.
 */
private fun Modifier.closePickOnTap(session: ChatSession): Modifier = pointerInput(session) {
    awaitEachGesture {
        val down = awaitFirstDown(requireUnconsumed = false, pass = PointerEventPass.Final)
        if (session.picked == null) return@awaitEachGesture
        val before = session.picks
        var moved = false
        do {
            val e = awaitPointerEvent(PointerEventPass.Final)
            val c = e.changes.firstOrNull { it.id == down.id } ?: break
            if ((c.position - down.position).getDistance() > viewConfiguration.touchSlop) moved = true
        } while (c.pressed)
        if (!moved && session.picks == before) session.picked = null
    }
}

/** 맨 아래 두 줄 카드 입력창(공용 [ChatComposer] — SDUI 그리핀 입력창과 같은 부품). 칩은 모델·브랜치 바텀시트, [+]는 사진·파일 타일 + 대화 설정. */
@Composable
private fun Composer(
    v: ChatView,
    session: ChatSession,
    open: OpenLink,
    perform: (ChatDo) -> Unit,
    openSheet: (ChatSheet) -> Unit,
    onAnswer: () -> Unit,
    onSend: () -> Unit,
) {
    val spec = v.composer
    // 그리핀이 답을 기다리면 이 자리가 답하기 입력창(issue #621). 여럿이면 먼저 온 것부터 하나씩. 쓰던 글(session.text)은 그대로 남는다
    val asks = v.asks.filter { it.inComposer }
    // 열린 tf 결정도 이 자리에서 답한다(LEADER-920 안 B). 그리핀 질문과 함께면 질문 먼저, 하나씩("질문 N개 중 1"). X로 닫은 결정은 빼고
    val decisions = v.items.filter { it.inComposer && it.ticket !in session.tfClosed }.distinctBy { it.ticket }
    val count = asks.size + decisions.size
    if (asks.isNotEmpty() && !spec.disabled) return AnswerBar(asks.first(), count, session, onAnswer)
    if (decisions.isNotEmpty() && !spec.disabled) return TfAnswerBar(decisions.first(), count, session)
    val attach = spec.attach
    val tiles = attach?.let { a -> rememberPlusTiles(a.max) { picked -> session.attach(picked, a.max, a.chunk) } }
    // [✎ 수정] 중(LEADER-1228·UX-374): 입력창 바로 위 띠 — 보내면 그 말부터 아래가 지워진다는 것을 미리 알린다. ✕ = 그만두기
    if (session.editing != null) EditBand { session.cancelEdit() }
    ChatComposer(
        text = session.text,
        onText = { session.text = keepLinksWhole(session.text, it) },
        placeholder = spec.placeholder,
        hint = spec.hint,
        enabled = !spec.disabled,
        files = session.files,
        onRemoveFile = session::removeFile,
        attach = attach != null,
        tiles = tiles,
        room = attach != null && session.files.size < attach.max,
        plusMenu = if (spec.plus.isEmpty()) null else ({ close -> PlusMenu(spec.plus) { close(); perform(it) } }),
        // 롤플레이 OOC(UX-371): 서버가 칩 type "ooc"를 실은 대화에만 — 칩·지시 칸은 입력창이 그린다(서버 동작 없음)
        ooc = if (spec.tools.orEmpty().none { it.type == OOC_TOOL }) null
        else OocInput(session.ooc, { session.ooc = it }, session.oocOpen, { session.oocOpen = it }),
        tools = spec.tools.orEmpty().filter { it.type != OOC_TOOL }.map { tool ->
            { m: Modifier ->
                ToolChip(tool.label, m) {
                    when {
                        tool.type == "model" && tool.choices.isNotEmpty() -> openSheet(ChatSheet.Model(tool))
                        tool.type == "branch" -> openSheet(ChatSheet.Branch(tool))
                        else -> tool.action?.let(perform)
                    }
                }
            }
        },
        sending = session.sending,
        onSend = { onSend(); session.send() },
        onStop = if (spec.stop) ({ session.op("stop") }) else null,
        onOpenLink = open,
        modifier = Modifier.testTag("griffin-composer"),
        focusAsks = session.focusAsks,
        startOpen = session.composerOpen,
        onKey = { e, send -> composerKey(e, session, send) },
        // 키보드로 쓰는 기기(Enter로 보내는 데스크톱·웹)만 안내를 붙인다. 폰은 화면 키보드라 붙이지 않는다 — `!` 안내만 폰에도
        footer = composerFooter(session.text.text, spec.bang, enterSends,
            suggest = session.suggestion != null && session.text.text.isEmpty() && session.files.isEmpty()),
        // 입력어 추천(LEADER-973·UX-267 A안) — 보일 조건(Claude·턴 끝·대기열 없음)은 서버가, 빈 입력창인지는 입력창이 본다
        suggestion = session.suggestion,
    )
}

/**
 * 답하기 입력창(issue #621, [AnswerComposer]): 선택지 = 버튼 줄 + (직접 답을 받으면) 글 칸·↑, 허락 = 명령 미리보기 + 한 줄 버튼 3개.
 * X = 답하지 않음(엔진이 10분 무응답과 같게 닫는다 — 선택지는 "답하지 않았다", 허락은 거부). 질문이 여럿이면 머리에 "질문 N개 중 1".
 */
@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun AnswerBar(ask: AskCard, count: Int, session: ChatSession, onAnswer: () -> Unit) {
    val permission = ask.kind == "permission"
    fun args(vararg more: Pair<String, JsonPrimitive>) = buildJsonObject { put("ask", JsonPrimitive(ask.id)); more.forEach { (k, x) -> put(k, x) } }
    // 답하면 입력창으로 보낸 것처럼 답을 따라 맨 아래로 내려가지 않는다(LEADER-1477, [StickBottom.stay])
    fun answer(choice: String) {
        onAnswer()
        session.op("answer", args("choice" to JsonPrimitive(choice)))
    }
    val loading = session.busy.keys.any { (it.startsWith("answer:") || it.startsWith("dismiss:")) && "\"ask\":${ask.id}" in it }
    val key = "ask_${ask.id}"
    val head = if (permission) "그리핀이 허락을 구해요" else "그리핀이 물어요"
    AnswerComposer(
        label = if (count > 1) "$head · 질문 ${count}개 중 1" else head,
        question = ask.questionText.keepWords(),
        onDismiss = { session.op("dismiss", args()) },
        modifier = Modifier.testTag("griffin-composer"),
        tinted = !permission,
        preview = ask.summary.takeIf { permission && it.isNotEmpty() },
        note = if (permission) "항상: 이 세션 안 같은 도구·경로는 다시 묻지 않아요".keepWords() else null,
        draft = if (!permission && ask.free) session.drafts[key].orEmpty() else null,
        onDraft = { session.drafts[key] = it },
        onSend = {
            onAnswer()
            session.op("answer", args("free" to JsonPrimitive(1), "text" to JsonPrimitive(session.drafts[key].orEmpty()))) { session.drafts.remove(key) }
        },
        sending = loading,
        enabled = !loading,
    ) {
        // 셋을 한 줄에(360dp 폰에서 한 칸 약 95dp) — 안쪽 여백을 줄이고, 로딩 원 대신 흐리게(원이 들어가면 글이 두 줄로 넘친다)
        if (permission) Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(Space.SM)) {
            val pad = PaddingValues(horizontal = Space.SM, vertical = Space.SM)
            MoonletButton("한 번 허용", { answer("allow") }, Modifier.weight(1f), enabled = !loading, padding = pad)
            MoonletButton("항상 허용", { answer("always") }, Modifier.weight(1f), variant = ButtonVariant.OUTLINED, enabled = !loading, padding = pad)
            MoonletButton("거부", { answer("deny") }, Modifier.weight(1f), variant = ButtonVariant.OUTLINED, enabled = !loading, padding = pad)
        } else FlowRow(horizontalArrangement = Arrangement.spacedBy(Space.SM), verticalArrangement = Arrangement.spacedBy(Space.SM)) {
            ask.choices.forEach { MoonletButton(it, { answer(it) }, variant = ButtonVariant.OUTLINED, enabled = !loading) }
        }
    }
}

/**
 * tf 결정 답하기 입력창(LEADER-920 안 B, [DecisionComposer]): 머리 "<번호>에 답하기"(질문이 여럿이면 "· 질문 N개 중 1") + 제목 · 칩 ·
 * 글 칸 · [+] 그림·동영상(tf 답 자리에 맡김) · ↑ = 칩 없이 보낸 답(서버가 준 free, "다른 방향"). X = 보통 입력창(결정은 열린 채 —
 * 대화 안 결정 기록을 누르면 다시).
 */
@Composable
private fun TfAnswerBar(item: ChatItem, count: Int, session: ChatSession) {
    val key = "tfnote_${item.ticket}"
    val loading = session.busy.keys.any { it.startsWith("tf_answer:") && item.ticket in it }
    val head = item.label.ifEmpty { "${item.ticket}에 답하기" }
    DecisionComposer(
        label = if (count > 1) "$head · 질문 ${count}개 중 1" else head,
        question = item.title.keepWords(),
        onClose = { session.tfClosed.add(item.ticket) },
        chips = item.chips.map { ch -> AnswerChip(ch.label, ch.recommended) { session.tfAnswer(item, ch.choice) } },
        text = session.drafts[key].orEmpty(),
        onText = { session.drafts[key] = it },
        placeholder = if (item.free == "다른 방향") "덧붙일 말 · 다른 방향이면 여기에" else "덧붙일 말",
        files = session.tfFiles,
        onRemoveFile = session::tfRemoveFile,
        onAdd = { picked -> session.tfAttach(picked, item.maxFiles.takeIf { it > 0 } ?: 5, item.chunk) },
        max = item.maxFiles.takeIf { it > 0 } ?: 5,
        onFree = item.free?.let { free -> { session.tfAnswer(item, free) } },
        sending = loading,
        modifier = Modifier.testTag("griffin-composer"),
    )
}

/** 입력창 아래 안내 줄: `!`로 시작하는 글이면(LEADER-740) [BANG_HINT](키보드 기기는 `· Esc 중지`), 아니면 키보드 기기만 [SHORTCUTS]. */
internal fun composerFooter(text: String, bang: Boolean, keyboard: Boolean, suggest: Boolean = false): String? = when {
    bang && text.trimStart().startsWith("!") -> if (keyboard) "$BANG_HINT · Esc 중지" else BANG_HINT
    keyboard && suggest -> "$SHORTCUTS$SUGGEST_HINT" // 입력어 추천이 보일 때만(UX-267)
    keyboard -> SHORTCUTS
    else -> null
}

internal const val SUGGEST_HINT = " · Tab 추천 넣기"

internal const val BANG_HINT = "셸 명령으로 바로 실행해요"

/**
 * 입력창 아래에 붙이는 단축키 안내(LEADER-724 4). 안내가 붙는 기기는 Enter로 보내니 Enter·Shift+Enter를 적는다(UP-235).
 * ⌘/Ctrl+Enter 보내기는 동작만 남기고 안내에서는 뺀다.
 */
internal const val SHORTCUTS = "Enter 보내기 · Shift+Enter 줄바꿈 · Esc 중지 · ↑ 마지막 글 고치기 · ⌘/Ctrl+F 찾기"

private fun KeyEvent.command(): Boolean = isMetaPressed || isCtrlPressed

/**
 * 입력 칸 단축키(LEADER-724 4): ⌘/Ctrl+Enter 보내기(폰에 붙인 키보드에서도) · 빈 입력 칸의 ↑ 마지막 글 고치기([ChatSession.recallLast]).
 * 쓴 키면 참. 나머지(Enter·Shift+Enter 등)는 입력창이 지금처럼 처리한다.
 */
internal fun composerKey(e: KeyEvent, session: ChatSession, send: () -> Unit): Boolean = when {
    (e.key == Key.Enter || e.key == Key.NumPadEnter) && e.command() -> {
        if (e.type == KeyEventType.KeyDown) send()
        true
    }
    e.key == Key.DirectionUp && e.type == KeyEventType.KeyDown && !e.command() && !e.isShiftPressed && !e.isAltPressed &&
        session.text.text.isEmpty() && session.files.isEmpty() -> session.recallLast()
    else -> false
}

/**
 * 화면 단축키(LEADER-724 4): ⌘/Ctrl+F 대화에서 찾기 · Esc 답 중지(돌고 있을 때). 찾기 칸이 열려 있으면 Esc는 찾기 칸이 닫는다.
 * 화면 안 어디에 포커스가 있든(입력창·찾기 칸) 먼저 본다.
 */
internal fun screenKey(e: KeyEvent, session: ChatSession): Boolean {
    if (e.type != KeyEventType.KeyDown) return false
    return when {
        e.key == Key.F && e.command() -> {
            session.find.open = true
            session.find.focusAsks++
            true
        }
        // [✎ 수정] 중이면 Esc는 수정 그만두기(UX-374) — 중지보다 먼저(수정은 답 만드는 중엔 시작되지 않지만, 시작 뒤 다른 기기가 보낼 수 있다)
        e.key == Key.Escape && !session.find.open && session.editing != null -> {
            session.cancelEdit()
            true
        }
        e.key == Key.Escape && !session.find.open && session.view?.composer?.stop == true -> {
            session.op("stop")
            true
        }
        else -> false
    }
}
