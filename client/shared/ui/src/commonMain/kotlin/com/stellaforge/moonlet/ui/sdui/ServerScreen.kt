package com.stellaforge.moonlet.ui.sdui

import androidx.compose.animation.AnimatedContent
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.ContentTransform
import androidx.compose.animation.EnterTransition
import androidx.compose.animation.ExitTransition
import androidx.compose.animation.core.FastOutSlowInEasing
import androidx.compose.animation.core.snap
import androidx.compose.animation.core.tween
import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.gestures.awaitFirstDown
import androidx.compose.foundation.gestures.drag
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.ui.input.pointer.pointerHoverIcon
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.input.pointer.positionChange
import androidx.compose.ui.unit.Dp
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.scaleIn
import androidx.compose.animation.scaleOut
import androidx.compose.animation.slideInHorizontally
import androidx.compose.animation.slideOutHorizontally
import androidx.compose.ui.unit.Constraints
import androidx.compose.ui.unit.constrainHeight
import androidx.compose.ui.unit.constrainWidth
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.Icon
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.IconButton
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.SideEffect
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.runtime.saveable.Saver
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.layout.layout
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.platform.LocalClipboardManager
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.platform.LocalUriHandler
import androidx.compose.ui.platform.UriHandler
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.ViewModel
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.viewModelScope
import androidx.lifecycle.viewmodel.compose.viewModel
import androidx.navigationevent.NavigationEventInfo
import androidx.navigationevent.compose.NavigationBackHandler
import androidx.navigationevent.compose.rememberNavigationEventState
import com.stellaforge.moonlet.core.MoonletCore
import com.stellaforge.moonlet.core.ScreenLink
import com.stellaforge.moonlet.core.approval.Approvals
import com.stellaforge.moonlet.core.model.Menu
import com.stellaforge.moonlet.core.network.ApiException
import com.stellaforge.moonlet.core.ui.ServerUiRepository
import com.stellaforge.moonlet.core.ui.UiScreen
import com.stellaforge.moonlet.ui.news.ArticleLayout
import com.stellaforge.moonlet.ui.news.LocalArticleArea
import com.stellaforge.moonlet.ui.news.LocalArticleLayout
import com.stellaforge.moonlet.ui.common.AlertDialog
import com.stellaforge.moonlet.ui.common.LocalBottomBarInset
import com.stellaforge.moonlet.ui.common.LocalChromeVisibility
import com.stellaforge.moonlet.ui.common.LocalFrameBackground
import com.stellaforge.moonlet.ui.common.LocalPaneMoving
import com.stellaforge.moonlet.ui.common.LocalSnackbar
import com.stellaforge.moonlet.ui.common.ReportFloatingTop
import com.stellaforge.moonlet.ui.common.LocalTopBar
import com.stellaforge.moonlet.ui.common.LocalTopBarInset
import com.stellaforge.moonlet.ui.common.TopBarState
import com.stellaforge.moonlet.ui.common.ScreenContentPadding
import com.stellaforge.moonlet.ui.common.ScreenEdge
import com.stellaforge.moonlet.ui.common.insetPadding
import com.stellaforge.moonlet.ui.common.ScreenSide
import com.stellaforge.moonlet.ui.common.ScreenScaffold
import com.stellaforge.moonlet.ui.common.TrackScreen
import com.stellaforge.moonlet.ui.common.scrolledState
import com.stellaforge.moonlet.ui.components.BottomFade
import com.stellaforge.moonlet.ui.components.BottomFadeAbove
import com.stellaforge.moonlet.ui.components.EmptyState
import com.stellaforge.moonlet.ui.components.FloatingAction
import com.stellaforge.moonlet.ui.components.FloatingHeight
import com.stellaforge.moonlet.ui.components.LocalListRowSide
import com.stellaforge.moonlet.ui.components.bleed
import com.stellaforge.moonlet.ui.components.floatingEdge
import com.stellaforge.moonlet.ui.components.floatingShadow
import com.stellaforge.moonlet.ui.components.showUndo
import com.stellaforge.moonlet.ui.theme.Inset
import com.stellaforge.moonlet.ui.theme.ReadingText
import com.stellaforge.moonlet.ui.theme.MoonletIcons
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.theme.Radius
import com.stellaforge.moonlet.ui.theme.Space
import com.stellaforge.moonlet.core.ui.DEFAULT_SKELETON
import com.stellaforge.moonlet.ui.chat.CHAT_NEW_ROUTE
import com.stellaforge.moonlet.ui.chat.CHAT_SESSION_ROUTE
import com.stellaforge.moonlet.ui.chat.ChatScreens
import com.stellaforge.moonlet.ui.chat.ComposerLayout
import com.stellaforge.moonlet.ui.chat.ROLEPLAY_MENU
import com.stellaforge.moonlet.ui.chat.chatRoute
import com.stellaforge.moonlet.ui.claude.UsageScreens
import com.stellaforge.moonlet.ui.files.FILES_MENU
import com.stellaforge.moonlet.ui.files.LIBRARY_MENU
import com.stellaforge.moonlet.ui.files.LibraryScreens
import com.stellaforge.moonlet.ui.files.FilesScreens
import com.stellaforge.moonlet.ui.news.NewsScreens
import com.stellaforge.moonlet.ui.preview.PreviewScreens
import com.stellaforge.moonlet.ui.preview.inAppTarget
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.flow.receiveAsFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.withTimeoutOrNull
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.decodeFromJsonElement
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject

private val UiJson = Json { ignoreUnknownKeys = true }
private val INPUT_TYPES = setOf("text_field", "switch", "checkbox", "chips", "image_picker")

/** 실시간 갱신으로 다시 그려도 사용자가 넣은 값을 지키는 입력(쓰던 글·고른 사진). */
private val KEPT_TYPES = setOf("text_field", "image_picker")

/** 하위 화면을 누른 뒤 이만큼 안에 응답이 오면 뼈대 없이 바로 보여 준다. */
private const val SKELETON_DELAY_MS = 120L

/** 되살린 화면을 버리는 응답(#596): 잘못된 화면(지워진 세션 등 — 서버 UiError)·권한 없음·없는 화면. */
private val GONE_STATUS = setOf(400, 403, 404, 410)

/** 떠 있는 버튼이 흐려지며 사라지는 동안 그림자가 잘리지 않게 둘러 두는 여백. */
internal val FAB_SHADOW = 16.dp

/** dock 높이 한도: 화면(본문 자리) 높이의 30% + 머리 줄 하나. 넘으면 dock 안에서 스크롤한다(LEADER-587). */
private const val DOCK_SHARE = 0.3f
private val DOCK_HEAD = 48.dp

/** 받은 높이(본문 자리 전체)의 [DOCK_SHARE] + [DOCK_HEAD]까지만 쓴다. BoxWithConstraints는 목록 스크롤 상태를 흔들어 쓰지 않는다. */
internal fun Modifier.dockHeightLimit(): Modifier = layout { measurable, constraints ->
    val cap = if (constraints.hasBoundedHeight) (constraints.maxHeight * DOCK_SHARE + DOCK_HEAD.roundToPx()).toInt() else constraints.maxHeight
    val placeable = measurable.measure(constraints.copy(maxHeight = minOf(cap, constraints.maxHeight)))
    layout(placeable.width, placeable.height) { placeable.place(0, 0) }
}

/** SDUI가 주는 "/api/…" 같은 상대 주소를 서버 주소 기준으로 푼다. */
internal fun resolveUrl(baseUrl: String, url: String): String =
    if (url.startsWith("/") && !url.startsWith("//")) baseUrl.trimEnd('/') + url else url

/** 파일 받기도 앱이 고른 LAN·Tailscale 경로로 연다. 서명 쿼리는 그대로 두고 일반 링크는 공개 주소를 쓴다. */
internal fun resolveBrowserUrl(publicBase: String, currentBase: String, url: String): String {
    val file = url.substringBefore('?').substringBefore('#') in setOf("/api/cc/file", "/api/tf/attachment", "/api/studio/file")
    return resolveUrl(if (file) currentBase.ifBlank { publicBase } else publicBase, url)
}

/** 바깥(브라우저·메일 앱)으로 여는 주소의 스킴 허용 목록(#829). `file:`·UNC(`\\host`)·`intent:` 같은 것은 열지 않는다. */
private val BROWSER_SCHEMES = setOf("http", "https", "mailto")

/** [url](이미 서버 주소로 푼 절대 주소)을 바깥에서 열어도 되나. 앱 안 링크(moonlet://)와 상대 주소는 부르는 쪽이 먼저 따로 처리한다. */
internal fun isBrowsable(url: String): Boolean {
    val scheme = url.substringBefore(':', "")
    return scheme.lowercase() in BROWSER_SCHEMES
}

/** 허용 목록([isBrowsable])에 드는 주소만 바깥에서 연다. 아니면 조용히 무시한다(#829). */
internal fun UriHandler.openBrowsable(url: String) {
    if (isBrowsable(url)) runCatching { openUri(url) }
}

/**
 * 뒤로 가기 스택의 화면 하나. 입력 값(폼)은 화면마다 따로 둔다. [skeleton]은 화면을 받기 전에 그릴 뼈대.
 * [screens]는 그 메뉴 스택에 등록한 앱 화면들 — 이 route가 그중 하나면 SDUI로 받지 않고 앱 화면으로 그린다(#582).
 */
internal class UiEntry(
    val route: String, params: Map<String, String>, val skeleton: List<String> = DEFAULT_SKELETON, screens: NativeScreens? = null,
) {
    /** 이 화면을 연 링크(route · 처음 params). 두 칸에서 목록의 어느 줄이 열려 있는지 칠하는 데 쓴다(DV-655). */
    val link: Pair<String, Map<String, String>> = route to params
    var params by mutableStateOf(params)
    var screen by mutableStateOf<UiScreen?>(null)
    val form = mutableStateMapOf<String, JsonElement>()

    /** 화면마다 스크롤 위치를 따로 둔다(하위 화면에 들어갔다 돌아와도 보던 곳에 있게). */
    val listState = LazyListState()

    /** 화면 search(렌더러 15)의 거르기 — 세션에 들어갔다 돌아와도 거른 목록 그대로. */
    val search = ScreenSearchState()

    /** 사용자가 고친 입력 칸. 실시간 갱신으로 다시 그려도 쓰던 글을 날리지 않으려고 기억한다. */
    val dirty = mutableSetOf<String>()

    /** 이어 받는 중인 load_more 노드의 key(렌더러 21). 그동안 그 줄은 스피너, 다른 load_more는 부르지 않는다. */
    var more by mutableStateOf<String?>(null)

    /** 렌더러 33 seen: 1초 넘게 보였고 아직 서버에 안 보낸 노드의 seen 글. 화면을 떠날 때 한 번 보낸다([ServerScreenViewModel.flushSeen]). */
    val seen = mutableSetOf<String>()

    /** 이 화면에서 이미 보낸 seen — 화면이 스택에 있는 동안 같은 노드를 두 번 세지 않는다. */
    val seenSent = mutableSetOf<String>()

    /** 앱이 직접 그리는 화면이면 그 종류(그리핀 메뉴 스택의 그리핀 화면 등, DV-804·LEADER-743). 앱이 모르는 route는 null — SDUI로 그린다. */
    // 메뉴에 등록한 앱 화면, 없으면 어느 메뉴 스택에서든 쌓는 앱 화면(미리보기 웹뷰 — 그리핀 탭 [⋮] → 미리보기 → 줄, UX 명세 DV-22131)
    val kind: NativeKind? = screens?.kind(route, params) ?: PreviewScreens.kind(route, params)

    /** 앱 화면의 상태(쓰던 글·붙인 파일). 처음 그릴 때 [kind]가 만들고, 화면 스택에 붙여 두어 다른 탭에 갔다 와도 남는다. */
    var native: NativeScreen? = null
        private set

    /** 이 화면이 그 자리에서 바꿔 든 화면(새 세션 → 대화, LEADER-741). 그 둘 사이는 전환 없이 바꿔 그리고, 대화는 새 세션 화면이 넘긴 것으로 첫 프레임을 채운다. */
    var replaced: UiEntry? = null

    /** 앱 화면 상태를 처음 한 번 만든다([make] — 보통 [kind]의 create). 앱 화면이 아니면 null. */
    fun native(make: () -> NativeScreen?): NativeScreen? = native ?: kind?.let { make()?.also { native = it } }

    private var own: CoroutineScope? = null

    /** 이 화면의 수명 — 스택에서 빠지면 [dispose]가 끝낸다([NativeHost.scope], #582). [parent]는 메뉴 스택의 수명. */
    fun scope(parent: CoroutineScope): CoroutineScope =
        own ?: CoroutineScope(parent.coroutineContext + SupervisorJob(parent.coroutineContext[Job])).also { own = it }

    /** 스택에서 빠졌다: 이 화면의 조회·검색·파일 맡기기를 멈춘다. 이미 누른 서버 동작은 메뉴 스택 수명이라 그대로 간다. */
    fun dispose() {
        (own ?: CoroutineScope(Job()).also { own = it }).cancel()
    }

    /**
     * 조회 번호(#583): 배경 갱신·메뉴 재진입·뒤로 가기·load_more가 같은 화면을 함께 받을 수 있다. 응답은 시작한 순서로만 반영한다 —
     * 늦게 시작한 조회가 이미 반영됐으면 먼저 시작한 조회의 늦은 응답은 버린다. 늦게 시작한 조회가 실패했으면 먼저 시작한 것이라도 반영한다.
     */
    private var started = 0L
    private var applied = 0L

    /** 조회를 시작한다. 받은 번호를 [accept]에 넘긴다. */
    fun begin(): Long = ++started

    /** 지금까지 시작한 마지막 조회 번호. [appliedAfter]와 함께 "이 뒤에 시작한 조회가 반영됐나"를 본다. */
    val lastStarted: Long get() = started

    /** [mark] 뒤에 시작한 조회의 응답이 반영됐는가. */
    fun appliedAfter(mark: Long): Boolean = applied > mark

    /**
     * [ticket] 조회가 [sent] params로 받은 [next]를 반영한다. 버리면 false:
     * 더 늦게 시작한 조회가 이미 반영됐거나, 보낸 뒤 params(load_more의 페이지 범위 등)가 바뀌었다 — 옛 범위로 새 범위를 덮지 않는다.
     */
    fun accept(ticket: Long, sent: Map<String, String>, next: UiScreen, keepEdits: Boolean): Boolean {
        if (ticket <= applied || sent != params) return false
        applied = ticket
        show(next, keepEdits)
        return true
    }

    /** 서버가 준 값으로 폼을 채운다. [keepEdits]면 사용자가 고치던 글 입력 칸은 그대로 둔다. */
    fun show(next: UiScreen, keepEdits: Boolean) {
        val inputs = buildMap {
            (next.body + next.actions).forEach { collectInputs(it, this) }
            // 맨 아래 입력창(렌더러 8)도 글 입력 칸이다 — 보낸 뒤 다시 그리면 비고, 실시간 갱신에는 쓰던 글이 남는다.
            next.composer?.let { c -> c.str("id")?.let { put(it, "text_field" to (c["value"] ?: JsonPrimitive(""))) } }
            // 입력창의 첨부 칸(렌더러 9 attach, image_picker)도 — 보낸 뒤 비고, 실시간 갱신에는 고른 파일이 남는다.
            next.composer?.get("attach")?.let { collectInputs(it, this) }
        }
        val kept = if (keepEdits) {
            inputs.keys.filter { id -> id in dirty && form.containsKey(id) && inputs[id]?.first in KEPT_TYPES }.associateWith { form.getValue(it) }
        } else {
            emptyMap()
        }
        // 바뀐 칸만 고친다(같은 응답이 다시 와도 입력 칸을 비웠다 채우며 다시 그리지 않게).
        (form.keys - inputs.keys).forEach { form.remove(it) }
        inputs.forEach { (id, typed) ->
            val value = kept[id] ?: typed.second
            if (form[id] != value) form[id] = value
        }
        dirty.retainAll(kept.keys)
        params = next.params
        if (next != screen) screen = next
    }
}

/** 입력 노드의 id → (타입, 초기값). 자식·leading/trailing 등 어디에 있든 찾는다. */
private fun collectInputs(element: JsonElement, out: MutableMap<String, Pair<String, JsonElement>>) {
    when (element) {
        is JsonObject -> {
            val id = element.str("id")
            val value = element["value"]
            if (element.type in INPUT_TYPES && id != null && value != null) out[id] = element.type to value
            element.values.forEach { collectInputs(it, out) }
        }
        is JsonArray -> element.forEach { collectInputs(it, out) }
        else -> {}
    }
}

internal sealed interface UiEvent {
    /** [action]: {"label", "command"} — 있으면 실행 취소 같은 버튼이 붙은 토스트(렌더러 3). */
    data class Toast(val message: String, val action: JsonObject? = null) : UiEvent
    data class OpenUrl(val url: String) : UiEvent
    data class OpenMenu(val key: String, val route: String? = null, val params: Map<String, String> = emptyMap()) : UiEvent {
        /** route가 있으면 지금 스택에 쌓을 화면(LEADER-594), 없으면 null(메뉴 첫 화면 — 탭을 옮긴다). */
        val link: ScreenLink? get() = route?.let { ScreenLink(key, it, params) }
    }

    /** 글을 클립보드에 넣고 [message]를 띄운다(렌더러 5, moonlet #145). */
    data class Copy(val text: String, val message: String?) : UiEvent

    /** 기기 공유 시트로 [url]을 보낸다 — 없는 기기는 복사 + "링크를 복사했어요"(렌더러 33). */
    data class Share(val url: String, val title: String?) : UiEvent
}

/** open_menu 명령 → 이벤트. 렌더러 12: route·params가 있으면 그 메뉴의 그 화면까지(그리핀 ↔ tf 티켓, AR-32). */
internal fun openMenuEvent(command: JsonObject): UiEvent.OpenMenu? {
    val key = command.str("key") ?: return null
    val params = command.obj("params")?.mapNotNull { (k, v) -> v.text?.let { k to it } }?.toMap().orEmpty()
    return UiEvent.OpenMenu(key, command.str("route"), params)
}

/** [label]: 확인 버튼 글(call의 confirm_label, 없으면 "확인" — DV-14883 "턴 N에서 새 롤플레이를 열까요?" [열기]). */
internal class PendingConfirm(val message: String, val commands: List<JsonObject>, val origin: UiEntry? = null, val label: String? = null)

/**
 * 메뉴 키 → 그 메뉴의 화면 스택. 화면 틀이 탭을 누른 순간 그 메뉴를 첫 화면으로 되돌리는 데 쓴다(LEADER-575).
 * 다른 탭에 있는 동안에도 스택(ViewModel)은 살아 있으니, 그려지기 전에 비워 하위 화면이 잠깐 보이지 않는다.
 */
internal class MenuStacks(restored: Map<String, List<Pair<String, Map<String, String>>>> = emptyMap()) {
    private val stacks = mutableMapOf<String, ServerScreenViewModel>()

    /**
     * 프로세스가 다시 만들어지기 전 메뉴마다 쌓여 있던 하위 화면 링크(#596). 그 메뉴 스택을 처음 만들 때 [take]가 한 번 꺼내 간다.
     * 아직 안 연 메뉴의 것은 다음 저장에도 그대로 실린다.
     */
    private val pending = restored.toMutableMap()

    fun register(key: String, vm: ServerScreenViewModel) {
        stacks[key] = vm
        pending.remove(key)
    }

    fun take(key: String): List<Pair<String, Map<String, String>>> = pending.remove(key).orEmpty()

    /** 메뉴마다 쌓인 화면(아래 → 위). 그리핀 화면 보기가 화면 정보로 보낸다(LEADER-1029). 상태로 읽혀 쌓이면 다시 센다. */
    fun entries(): Map<String, List<UiEntry>> = stacks.mapValues { it.value.stack.toList() }

    /** [key] 메뉴의 맨 위 화면. */
    fun top(key: String): UiEntry? = stacks[key]?.stack?.lastOrNull()

    fun toRoot(key: String) {
        stacks[key]?.toRoot()
    }

    /** 저장할 것: 메뉴 → 첫 화면 위 화면들의 링크(route·처음 params — 세션 번호 등). 쓰던 글·고른 파일은 싣지 않는다. */
    fun links(): Map<String, List<Pair<String, Map<String, String>>>> =
        (pending + stacks.mapValues { it.value.links() }).filterValues { it.isNotEmpty() }

    companion object {
        /** Android가 프로세스를 끝냈다 다시 만들 때 화면 스택을 되살린다(#596). 회전처럼 ViewModel이 살아 있으면 [take]를 부르지 않아 쓰이지 않는다. */
        val Saver: Saver<MenuStacks, String> = Saver(save = { encodeLinks(it.links()) }, restore = { MenuStacks(decodeLinks(it)) })
    }
}

internal fun encodeLinks(links: Map<String, List<Pair<String, Map<String, String>>>>): String = JsonObject(links.mapValues { (_, stack) ->
    JsonArray(stack.map { (route, params) ->
        JsonObject(mapOf("route" to JsonPrimitive(route), "params" to JsonObject(params.mapValues { JsonPrimitive(it.value) })))
    })
}).toString()

internal fun decodeLinks(text: String): Map<String, List<Pair<String, Map<String, String>>>> = runCatching {
    Json.parseToJsonElement(text).jsonObject.mapValues { (_, stack) ->
        stack.jsonArray.mapNotNull { link ->
            val o = link as? JsonObject ?: return@mapNotNull null
            o.str("route")?.let { it to o.obj("params")?.mapNotNull { (k, v) -> v.text?.let { k to it } }?.toMap().orEmpty() }
        }
    }
}.getOrDefault(emptyMap())

internal val LocalMenuStacks = staticCompositionLocalOf<MenuStacks?> { null }

/** 메뉴 하나의 서버 정의 화면 스택. 명령(call·navigate·back …)을 순서대로 실행한다. */
internal class ServerScreenViewModel(
    private val repo: ServerUiRepository,
    rootRoute: String,
    /** 이 스택에 등록한 앱 화면들(그리핀 메뉴 스택이면 그리핀 화면, LEADER-743). null이면 모두 SDUI. */
    private val screens: NativeScreens? = null,
    /** 프로세스가 다시 만들어지기 전 첫 화면 위에 쌓여 있던 화면들의 링크([MenuStacks.Saver], #596). 바로 쌓고 [reopen]으로 아직 열리는지 본다. */
    restored: List<Pair<String, Map<String, String>>> = emptyList(),
    /** 명령 stock_key를 실행할 곳(렌더러 38). 없으면 그 명령을 건너뛴다. */
    private val approvals: Approvals? = null,
    /** 스택에 쌓지 않고 다른 창에서 여는 화면(데스크톱 읽기 창, LEADER-1518) — 열었으면 true. */
    private val elsewhere: (String, Map<String, String>) -> Boolean = { _, _ -> false },
    /** 요청 실패를 이용 기록에 남긴다(route, 오류). */
    private val onError: (String, ApiException) -> Unit = { _, _ -> },
) : ViewModel() {
    val stack = mutableStateListOf(UiEntry(rootRoute, emptyMap(), repo.skeleton(rootRoute), screens))
    val current: UiEntry get() = stack.last()

    /** 첫 화면 위 화면들의 링크 — 프로세스가 끝나도 되살리려고 저장한다(#596). */
    fun links(): List<Pair<String, Map<String, String>>> = stack.drop(1).map { it.link }

    /** 여는 중인 하위 화면. 그동안 또 누른 navigate는 무시한다(두 번 눌러 두 화면이 쌓이지 않게). */
    private var opening: UiEntry? = null

    /** 응답을 기다리는 서버 액션(화면·이름·인자). 그동안 같은 버튼을 또 누르면 무시한다(두 번 눌러 tf 지시가 둘 생겼다 — moonlet tf DV-151). */
    private val calling = mutableMapOf<Triple<UiEntry, String, JsonObject>, Boolean>()

    /**
     * 칩 고르기([LATEST_WINS])가 진행 중인 같은 호출에 뒤따랐을 때 그 마지막 폼(LEADER-1245). 버리지 않고 두었다가,
     * 앞 호출이 끝나면 그 응답(이제 옛 값)은 그리지 않고 이 폼으로 한 번 더 보낸다 — 마지막 누름이 이긴다.
     */
    private val again = mutableMapOf<Triple<UiEntry, String, JsonObject>, Map<String, JsonElement>>()

    /**
     * 넓은 창의 두 칸(DV-655 → 집주인 지시 LEADER-691): 켜져 있으면 맨 위 화면이 오른쪽 칸, 그 바로 아래(직전 화면)가 왼쪽 칸이다.
     * 한 칸씩 밀린다 — A → B → C로 열면 `A` → `A | B` → `B | C`, 뒤로 가면 `A | B`. 왼쪽 칸에서 연 화면은 오른쪽 칸을 바꾼다(쌓지 않음).
     * 화면 틀이 폭을 재어 정한다. 스택은 한 칸일 때와 같아 창을 좁히면 맨 위 화면이 그대로 보인다.
     */
    var twoPane by mutableStateOf(false)

    /** 사람이 왼쪽 칸을 접었는지(LEADER-691). 접으면 왼쪽 칸이 사라진다(띠 없음, LEADER-692). 사람이 직접 접었으니 이동해도 그대로 둔다. */
    var leftCollapsed by mutableStateOf(false)

    /** 두 칸의 왼쪽 칸 화면(맨 위 바로 아래). 한 칸이거나 화면이 하나뿐이면 null. */
    val left: UiEntry? get() = if (twoPane && stack.size > 1) stack[stack.lastIndex - 1] else null

    /** 지금 보이는 화면인가: 맨 위 화면, 두 칸이면 왼쪽 칸도(접혀 있어도 — 펼치면 바로 최신이게). */
    fun isShown(entry: UiEntry): Boolean = entry === current || entry === left

    /** 지금 보이는 화면들(두 칸이면 왼쪽 칸 + 맨 위). */
    private fun shownEntries(): List<UiEntry> = listOfNotNull(left, current)

    var loading by mutableStateOf(false)
        private set
    var error by mutableStateOf<String?>(null)
        private set
    var confirm by mutableStateOf<PendingConfirm?>(null)
        private set

    /** 열린 바텀시트(명령 sheet, 렌더러 12). 지금 화면 위에 그 화면의 폼·액션으로 그린다. 화면이 바뀌면 닫는다. */
    var sheet by mutableStateOf<Pair<UiEntry, JsonObject>?>(null)
        private set

    fun closeSheet() {
        sheet = null
    }

    /**
     * 입력창이 고른 파일 하나를 맡긴다(렌더러 12 image_picker upload): 지금 화면의 액션 [action]을 form[id] = [file]로 부른다.
     * 결과 명령 중 attached를 돌려준다. 실패하면 알림을 띄우고 null.
     */
    suspend fun upload(entry: UiEntry, action: String, id: String, file: JsonObject): JsonObject? = try {
        repo.action(entry.route, entry.params, action, JsonObject(emptyMap()), mapOf(id to JsonArray(listOf(file))))
            .effects.firstOrNull { it.type == "attached" }
    } catch (e: ApiException) {
        onError(entry.route, e)
        _events.send(UiEvent.Toast("${file.str("name").orEmpty()}: ${e.message}"))
        null
    }

    /**
     * 화면 search action(렌더러 16, DV-577): 지금 화면의 액션 [action]을 args {q}로 부르고, 결과 명령 search_hits의 hits를 돌려준다.
     * 실패하면 기록만 남기고 null — 치는 동안 알림을 띄우지 않는다(목록은 filter로 거른 그대로).
     */
    suspend fun search(entry: UiEntry, action: String, q: String): Map<String, String>? = try {
        repo.action(entry.route, entry.params, action, JsonObject(mapOf("q" to JsonPrimitive(q))), emptyMap())
            .effects.firstOrNull { it.type == "search_hits" }?.obj("hits")
            ?.mapNotNull { (k, v) -> v.text?.let { k to it } }?.toMap()
    } catch (e: ApiException) {
        onError(entry.route, e)
        null
    }

    private val _events = Channel<UiEvent>(Channel.BUFFERED)
    val events = _events.receiveAsFlow()

    /** 받았지만 아직 다시 불러오지 않은 갱신 주제. 받는 쪽은 모으기만 하고, 불러오기는 [refreshLoop]가 한다. */
    private val pendingTopics = mutableSetOf<String>()
    private val wake = Channel<Unit>(Channel.CONFLATED)

    /** 이 메뉴가 지금 보이는가([shown]·[hidden]). ViewModel은 화면을 그릴 때 만드니 처음은 보이는 것으로 둔다. */
    private val visible = MutableStateFlow(true)

    init {
        val reopened = restored.map { (route, params) -> UiEntry(route, params, repo.skeleton(route), screens) }
        stack.addAll(reopened)
        viewModelScope.launch { fetch(stack.first(), keepEdits = false) }
        if (reopened.isNotEmpty()) viewModelScope.launch { reopen(reopened) }
        // 받는 자리에서 화면을 불러오며 기다리면, 그동안 온 알림이 공용 버퍼에서 밀려 사라질 수 있다 —
        // 그리핀 턴 끝 알림을 놓쳐 '생각 중'이 남았다(DV-480). 그래서 받기는 모으기만 하고 바로 돌아온다.
        viewModelScope.launch {
            repo.invalidations.collect { topics ->
                pendingTopics += topics
                wake.trySend(Unit)
            }
        }
        viewModelScope.launch { refreshLoop() }
    }

    /**
     * 모인 주제가 지금 화면에 걸리면 다시 불러온다. 불러오는 동안 온 알림은 다음 바퀴에 한 번으로 묶인다.
     * 화면이 refresh(초)를 주면 그동안 알림이 없을 때도 다시 불러온다(놓친 알림의 안전망).
     */
    private suspend fun refreshLoop() {
        while (true) {
            // 숨은 동안은 기다리기만 한다 — 다른 탭이나 배경에서 주기 조회를 하지 않는다(#597). 돌아오면 [shown]이 한 번 새로 받는다.
            visible.first { it }
            val every = shownEntries().mapNotNull { it.screen?.refresh?.takeIf { s -> s > 0 } }.minOrNull()
            val woke = if (every == null) {
                wake.receive()
                true
            } else {
                withTimeoutOrNull(every * 1000L) { wake.receive() } != null
            }
            val topics = pendingTopics.toSet().also { pendingTopics.clear() }
            if (!visible.value) continue
            // 배경 갱신은 로딩 표시 없이 지금 화면을 둔 채 바꾼다(주기적으로 번쩍이지 않게). 두 칸이면 목록도 같이.
            for (entry in shownEntries()) {
                val topicsOnScreen = entry.screen?.topics.orEmpty()
                if (!woke || ServerUiRepository.ALL_TOPICS in topics || topicsOnScreen.any { it in topics }) {
                    fetch(entry, keepEdits = true, quiet = true)
                }
            }
        }
    }

    /**
     * 명령을 차례로 실행한다. [quiet]면 위쪽 로딩을 켜지 않는다 — 누른 버튼·줄이 제자리에 로딩을 그릴 때(LEADER-502, [Press]).
     * 돌려준 일은 누른 자리가 끝날 때까지 기다리는 데 쓴다.
     */
    fun run(commands: List<JsonObject>, quiet: Boolean = false, origin: UiEntry? = null): Job =
        viewModelScope.launch { if (commands.isNotEmpty()) execute(commands, quiet, origin ?: current) }

    /** 이 메뉴를 처음 연 뒤인지. 처음은 init이 불러온다. */
    private var shownBefore = false

    /**
     * 메뉴 화면이 다시 보인다(다른 메뉴에 갔다 옴). 새로고침 버튼이 없으니(LEADER-600) 보던 화면을 조용히 새로 받는다 —
     * 놓친 갱신·남아 있던 오류를 여기서 푼다. 실패하면 보던 화면을 둔다(#300).
     */
    fun shown() {
        // 숨은 동안 모인 알림은 아래 새로 받기가 덮는다 — 돌아오자마자 같은 화면을 두 번 받지 않게.
        pendingTopics.clear()
        visible.value = true
        if (shownBefore) shownEntries().forEach { viewModelScope.launch { fetch(it, keepEdits = true, quiet = true) } }
        shownBefore = true
    }

    /**
     * 메뉴 화면이 안 보인다(다른 탭으로 옮김, 앱이 배경으로 감 — #597). 주기 조회·알림으로 다시 받기를 멈춘다.
     * 스택·초안·스크롤은 그대로 두고, 이미 보낸 액션·업로드는 끝까지 간다(멈추는 것은 [refreshLoop]뿐).
     */
    fun hidden() {
        visible.value = false
        wake.trySend(Unit) // 기다리던 주기를 깨워 숨은 것을 보게 한다
        stack.forEach(::flushSeen)
    }

    /**
     * 렌더러 33 seen: [entry]에 모인 '1초 넘게 보인 노드'를 그 화면 액션 seen {ids}로 한 번 보낸다 — 화면을 떠날 때(다른 화면·탭·배경).
     * 보던 중에 보내면 서버가 그 자리에서 순서를 바꿀 수 있어 떠날 때만 보낸다. 결과 명령은 쓰지 않고, 실패해도 알리지 않는다(다음에 또 센다).
     */
    fun flushSeen(entry: UiEntry) {
        val ids = (entry.seen - entry.seenSent).toList()
        entry.seen.clear()
        if (ids.isEmpty()) return
        entry.seenSent += ids
        val args = JsonObject(mapOf("ids" to JsonArray(ids.map(::JsonPrimitive))))
        viewModelScope.launch {
            try {
                repo.action(entry.route, entry.params, "seen", args, emptyMap())
            } catch (e: ApiException) {
                entry.seenSent -= ids.toSet()
                onError(entry.route, e)
            }
        }
    }

    /** 바깥에서 화면 하나를 연다 — 서버가 주는 navigate 명령과 같다. [origin]은 연 화면(두 칸의 왼쪽 목록이면 오른쪽 칸을 바꾼다). */
    fun open(route: String, params: Map<String, String>, origin: UiEntry? = null) {
        run(listOf(JsonObject(mapOf(
            "type" to JsonPrimitive("navigate"),
            "route" to JsonPrimitive(route),
            "params" to JsonObject(params.mapValues { JsonPrimitive(it.value) }),
        ))), origin = origin)
    }

    fun back() {
        if (stack.size <= 1) return
        val left = stack.removeAt(stack.lastIndex)
        left.dispose()
        // 뼈대만 보이던 화면에서 나왔으면 늦게 올 응답은 버리고 다른 화면을 바로 열 수 있게 한다.
        if (left === opening) opening = null
        // 하위 화면에서 바꾼 내용이 보이도록 돌아온 화면은 새로 불러온다(보던 화면은 그대로 둔 채).
        viewModelScope.launch { fetch(current, keepEdits = true, quiet = true) }
    }

    /** 메뉴 첫 화면만 남기고 쌓인 하위 화면을 비운다 — 사람이 탭·사이드바에서 이 메뉴를 누를 때(집주인 지시 LEADER-575). */
    fun toRoot() {
        if (stack.size <= 1) return
        stack.subList(1, stack.size).forEach { it.dispose() }
        stack.removeRange(1, stack.size)
        opening = null
        sheet = null
        confirm = null
        viewModelScope.launch { fetch(current, keepEdits = true, quiet = true) }
    }

    /**
     * 되살린 화면들([restored])이 아직 열리는지 서버에 묻는다(#596). SDUI 화면은 받은 화면으로 채우고, 앱 화면은 열리는지만 본다(데이터는 제가 받는다).
     * 지워졌거나 권한이 없는 화면([GONE_STATUS])이 있으면 그 화면부터 위를 빼 — 남은 맨 위(없으면 메뉴 첫 화면)로 돌아간다.
     * 연결이 안 되는 등 다른 실패는 화면을 둔다(다시 연결되면 평소처럼 다시 받는다).
     */
    private suspend fun reopen(entries: List<UiEntry>) {
        val gone = coroutineScope {
            entries.map { entry ->
                async {
                    try {
                        val screen = repo.screen(entry.route, entry.params)
                        if (entry.kind == null) entry.show(screen, keepEdits = false)
                        false
                    } catch (e: ApiException) {
                        onError(entry.route, e)
                        if (e.status !in GONE_STATUS && entry.kind == null && entry === current) error = e.message
                        e.status in GONE_STATUS
                    }
                }
            }.awaitAll().indexOf(true)
        }
        if (gone < 0) return
        val drop = entries.drop(gone).filter { it in stack }
        if (drop.isEmpty()) return
        drop.forEach { it.dispose() }
        stack.removeAll(drop)
        error = null
        fetch(current, keepEdits = true, quiet = true)
    }

    fun answerConfirm(accepted: Boolean) {
        val pending = confirm ?: return
        confirm = null
        if (accepted) run(pending.commands, origin = pending.origin?.takeIf { it in stack })
    }

    /**
     * [origin]은 명령을 낸 화면이다 — 두 칸에서는 맨 위 화면이 아니라 왼쪽 목록일 수 있다(DV-655).
     * 화면을 연 뒤의 명령은 연 화면에 한다(한 칸일 때 맨 위 화면에 하던 것과 같다).
     * [answered]는 이 명령들이 그 화면의 서버 액션 응답일 때 그 화면([call]만 준다). 화면 노드·시트·토스트·확인 창 뒤의 명령은 [run]으로 와서 null이다.
     */
    private suspend fun execute(commands: List<JsonObject>, quiet: Boolean = false, origin: UiEntry = current, answered: UiEntry? = null) {
        var at = origin
        var swap = false
        suspend fun open(route: String, params: Map<String, String>): Boolean =
            elsewhere(route, params) || navigate(route, params, quiet, at, inPlace = swap).also { swap = false; if (it) at = current }
        for ((index, command) in commands.withIndex()) {
            when (command.type) {
                "call" -> {
                    val message = command.str("confirm")
                    if (message != null) {
                        // 확인을 받은 뒤 이 명령(확인 없이)부터 나머지를 이어서 실행한다.
                        confirm = PendingConfirm(message, listOf(JsonObject(command - "confirm")) + commands.drop(index + 1), at,
                            label = command.str("confirm_label"))
                        return
                    }
                    if (!call(command, quiet, at)) return
                }
                "navigate" -> {
                    val route = command.str("route") ?: continue
                    val params = command.obj("params")?.mapNotNull { (k, v) -> v.text?.let { k to it } }?.toMap().orEmpty()
                    if (!open(route, params)) return
                }
                // 두 칸의 왼쪽 칸이 낸 back은 오른쪽 칸을 닫지 않는다(뒤로는 오른쪽 칸의 일이다).
                // 새 세션의 [뒤로 · 그 대화 열기]는 빼고 쌓지 않고 그 자리에서 바꾼다(LEADER-741) — 서버 명령은 그대로라 옛 앱도 지금처럼 대화로 간다.
                "back" -> if (at === current && swapsInPlace(at.route, commands.getOrNull(index + 1))) swap = true else if (at !== left) back()
                "reload" -> fetch(at, keepEdits = true, pressed = quiet)
                "render" -> command.obj("screen")
                    ?.let { runCatching { UiJson.decodeFromJsonElement<UiScreen>(it) }.getOrNull() }
                    // 동작이 돌려준 화면이 가장 새것이다 — 그 앞에 시작한 조회의 늦은 응답이 덮지 않게 번호를 받아 반영한다(#583)
                    ?.let { at.accept(at.begin(), at.params, it, keepEdits = false) }
                "toast" -> command.str("message")?.let { _events.send(UiEvent.Toast(it, command.obj("action"))) }
                // 화면 안 링크는 다른 메뉴의 화면이어도 지금 탭 스택에 쌓는다 — 뒤로 가면 이 화면으로 돌아온다(집주인 지시 LEADER-594).
                // route 없는 open_menu(메뉴 첫 화면 — 홈·'전체'의 메뉴 줄)만 탭을 옮긴다. 알림은 화면 틀이 그 메뉴 탭에서 연다(openRequests).
                // web(렌더러 45 — 미리보기): 웹뷰가 있는 기기는 그 앱 화면을 쌓고, 없으면 url을 지금처럼 브라우저로
                "open_url" -> command.str("url")?.let { url ->
                    val link = command.inAppTarget() ?: ScreenLink.parse(url)?.let { it.route to it.params }
                    if (link == null) _events.send(UiEvent.OpenUrl(url)) else if (!open(link.first, link.second)) return
                }
                "open_menu" -> openMenuEvent(command)?.let { event ->
                    val link = event.link
                    if (link == null) _events.send(event) else if (!open(link.route, link.params)) return
                }
                "copy" -> command.str("text")?.let { _events.send(UiEvent.Copy(it, command.str("message"))) }
                "share" -> command.str("url")?.let { _events.send(UiEvent.Share(it, command.str("title"))) }
                "sheet" -> sheet = at to command
                "stock_key" -> if (at === answered && isStockRoute(at.route)) stockKey(command, quiet, at)
                // 모르는 명령은 건너뛴다(새 명령을 서버가 먼저 써도 구버전 앱이 멈추지 않게).
            }
        }
    }

    /**
     * 하위 화면을 연다. [SKELETON_DELAY_MS] 안에 응답이 오면 받은 화면을 바로 쌓고(빠른 응답에 뼈대가 번쩍이지 않게, #25),
     * 늦으면 먼저 쌓아 뼈대를 그린 뒤 응답으로 채운다. 실패하면 쌓았던 화면을 빼고 알림. 이어서 다음 명령을 실행할지 돌려준다.
     * 두 칸에서 왼쪽 칸([origin])이 열면 오른쪽 칸을 그 화면으로 바꾼다(macOS 메일·Slack처럼 — DV-655).
     * [inPlace]면 맨 위 화면을 그 자리에서 이 화면으로 바꾼다(새 세션 → 대화, LEADER-741). 못 열면 맨 위 화면을 되돌린다.
     */
    private suspend fun navigate(
        route: String, params: Map<String, String>, quiet: Boolean = false, origin: UiEntry = current, inPlace: Boolean = false,
    ): Boolean {
        if (opening != null) return false
        val from = current
        val entry = UiEntry(route, params, repo.skeleton(route), screens)
        val replace = origin === left
        fun place() {
            val at = stack.indexOf(from)
            if (inPlace && at >= 0) {
                entry.replaced = from
                stack[at] = entry
                // 바뀐 화면에 알린다 — 새 세션이면 세션 목록·홈 최근 대화에 서버보다 먼저 줄을 얹는다(UX-156, LEADER-791)
                from.native?.replacedBy(entry.kind)
                // 빠진 화면 아래(세션 목록)는 back처럼 새로 받는다 — 두 칸이면 새 세션 줄이 생긴다
                stack.getOrNull(at - 1)?.let { below -> viewModelScope.launch { fetch(below, keepEdits = true, quiet = true) } }
            } else {
                // 두 칸 왼쪽 칸이 연 화면이 오른쪽 칸을 바꾼다 — 빠진 화면은 되살리지 않는다
                if (replace && stack.remove(from)) from.dispose()
                stack.add(entry)
            }
            error = null
        }
        fun unplace() {
            val i = stack.indexOf(entry)
            if (i < 0) return
            entry.dispose()
            if (entry.replaced === from) stack[i] = from else stack.removeAt(i)
        }
        opening = entry
        try {
            return coroutineScope {
                val loaded = async { load(entry, keepEdits = false, quiet = quiet) }
                withTimeoutOrNull(SKELETON_DELAY_MS) { loaded.join() }
                // 기다리는 동안 다른 화면으로 옮겨 갔으면 엉뚱한 곳에 쌓지 않는다.
                if (current !== from) {
                    loaded.cancel()
                    return@coroutineScope false
                }
                if (!loaded.isCompleted) place()
                val failure = loaded.await()
                if (failure != null) {
                    unplace()
                    _events.send(UiEvent.Toast(failure))
                    return@coroutineScope false
                }
                if (entry !in stack) {
                    // 빨리 왔으면 여기서 쌓는다. 뼈대 동안 뒤로 갔으면 이미 빠졌으니 버린다.
                    if (current !== from || opening !== entry) return@coroutineScope false
                    place()
                    wake.trySend(Unit) // load가 깨웠을 때는 아직 앞 화면이었다 — 쌓은 화면의 refresh로 다시 잰다(#894)
                }
                // 그 자리에서 바꿨으면 이제 빠진 화면을 끝낸다(못 열면 되돌려야 해서 여기까지 둔다). 넘겨줄 것(말풍선·초안)은 상태에 남아 대화가 처음 그릴 때 꺼내 간다
                entry.replaced?.takeIf { it !in stack }?.dispose()
                entry === current
            }
        } finally {
            if (opening === entry) opening = null
        }
    }

    /** 서버 액션을 호출하고 돌아온 명령을 실행한다. 실패하면 알림만 띄우고 false. [quiet]면 위쪽 로딩을 켜지 않는다. */
    private suspend fun call(
        command: JsonObject, quiet: Boolean = false, origin: UiEntry = current, form: Map<String, JsonElement> = origin.form.toMap(),
    ): Boolean {
        val name = command.str("name") ?: return true
        val entry = origin
        val args = command.obj("args") ?: JsonObject(emptyMap())
        val key = Triple(entry, name, args)
        if (key in calling) {
            // 같은 버튼을 또 누르면 버린다(두 번 보내지 않게). 칩을 또 고른 것만 끝난 뒤 마지막 값으로 다시 보낸다(LEADER-1245).
            if (command.bool(LATEST_WINS) == true) again[key] = form
            return false
        }
        calling[key] = quiet
        if (!quiet) loading = true
        var newer: Map<String, JsonElement>? = null
        val result = try {
            repo.action(entry.route, entry.params, name, args, form)
        } catch (e: ApiException) {
            onError(entry.route, e)
            _events.send(UiEvent.Toast(e.message))
            return false
        } finally {
            calling.remove(key)
            newer = again.remove(key)
            loading = calling.values.any { !it }
        }
        // 호출하는 동안 다른 화면으로 옮겨 갔으면(그 화면이 안 보이면) 결과를 엉뚱한 화면에 덮어쓰지 않는다.
        if (!isShown(entry)) return true
        // 그사이 칩을 다른 값으로 또 골랐으면 이 응답(옛 값의 화면)은 그리지 않는다 — 그리면 칩이 앞 칸으로 돌아간다.
        newer?.takeIf { it != form }?.let { return call(command, quiet, entry, it) }
        execute(result.effects, quiet, entry, answered = entry)
        return true
    }

    /**
     * 명령 stock_key(렌더러 38, AR-57): 지문 뒤의 열쇠로 서명해 그 화면의 액션 next로 보낸다. 폼은 싣지 않는다.
     * 사람이 취소했거나 지문 창이 이미 떠 있으면, 기다리는 동안 화면을 떠났으면 보내지 않는다. 액션은 다시 보내지 않고,
     * 응답을 못 받으면 화면을 새로 받아 실제 상태를 보인다.
     */
    private suspend fun stockKey(command: JsonObject, quiet: Boolean, entry: UiEntry) {
        val next = command.str("next") ?: return
        if (!isShown(entry)) return
        val answer = approvals?.run(command) ?: return
        if (!isShown(entry) || !visible.value) return
        val args = JsonObject(command.obj("carry").orEmpty() + answer)
        val send = JsonObject(mapOf("type" to JsonPrimitive("call"), "name" to JsonPrimitive(next), "args" to args))
        if (!call(send, quiet, entry, form = emptyMap())) fetch(entry, keepEdits = true, quiet = true)
    }

    /**
     * load_more(렌더러 21, AR-41): 노드의 params를 화면 params에 덮어 같은 화면을 have와 함께 조용히 다시 받는다 — 화면을 새로 쌓지 않는다
     * (집주인 지적 LEADER-612: [이전 보기]가 같은 화면을 스택에 덮어 쌓았다). 한 번에 하나. 실패하면 params를 되돌린다(다음에 다시 부른다).
     */
    fun loadMore(entry: UiEntry, node: JsonObject) {
        val key = node.str("key") ?: return
        if (entry.more != null) return
        val add = node.obj("params")?.mapNotNull { (k, v) -> v.text?.let { k to it } }?.toMap().orEmpty()
        val before = entry.params
        entry.more = key
        entry.params = before + add
        val mark = entry.lastStarted
        entry.scope(viewModelScope).launch {
            try {
                // 그 사이 시작한 다른 조회(배경 갱신 등)가 새 params로 반영됐으면 되돌리지 않는다(#583)
                if (load(entry, keepEdits = true, quiet = true) != null && !entry.appliedAfter(mark)) entry.params = before
            } finally {
                entry.more = null
            }
        }
    }

    /** [pressed]면 누른 자리가 로딩을 그리므로 위쪽 로딩만 끄고, 실패는 [quiet](배경 갱신)와 달리 알린다(LEADER-502). */
    private suspend fun fetch(entry: UiEntry, keepEdits: Boolean, quiet: Boolean = false, pressed: Boolean = false) {
        val failure = load(entry, keepEdits, quiet || pressed)
        // 배경 갱신 실패는 보던 화면을 둔 채 넘긴다 — 다음 갱신·새로고침이 다시 시도한다(#300). 보여줄 화면이 없을 때만 알린다.
        if (quiet && failure != null && entry.screen != null) return
        if (entry === current) error = failure
    }

    /** 화면을 불러와 [entry]에 채운다. 실패하면 오류 문구를 돌려준다. [quiet]면 로딩 표시를 켜지 않는다. */
    private suspend fun load(entry: UiEntry, keepEdits: Boolean, quiet: Boolean = false): String? {
        // 앱 화면은 제 데이터를 스스로 받는다([NativeScreen])
        if (entry.kind != null) return null
        if (!quiet) loading = true
        val ticket = entry.begin()
        val sent = entry.params
        return try {
            // 지금 보이는 화면을 have로 — 바뀐 노드만 받는다(렌더러 21, AR-41). 받은 것은 have에 합친 전체 화면이다.
            // 그 사이 더 늦게 시작한 조회가 반영됐거나 params가 바뀌었으면 버린다(#583) — 실패가 아니니 null.
            if (entry.accept(ticket, sent, repo.screen(entry.route, sent, entry.screen), keepEdits)) {
                wake.trySend(Unit) // 새 화면의 refresh 간격으로 다시 잰다
            }
            null
        } catch (e: ApiException) {
            onError(entry.route, e)
            e.message
        } finally {
            if (!quiet) loading = false
        }
    }
}

/**
 * 메뉴 하나의 화면 스택. 그리핀 메뉴 스택은 앱이 아는 그리핀 화면(목록·보관함·대화 — LEADER-724 4, DV-804)을 네이티브로 그린다(LEADER-743).
 * 하단 탭·데스크톱 사이드바·푸시·앱 안 링크가 모두 이 스택으로 연다. 앱이 모르는 route(서버에 새로 생긴 그리핀 화면, tf 화면 등)는 SDUI로 그린다.
 */
internal fun menuStack(
    repo: ServerUiRepository, key: String,
    restored: List<Pair<String, Map<String, String>>> = emptyList(),
    approvals: Approvals? = null,
    elsewhere: (String, Map<String, String>) -> Boolean = { _, _ -> false },
    onError: (String, ApiException) -> Unit = { _, _ -> },
) = ServerScreenViewModel(repo, key, screens = MENU_SCREENS[key], onError = onError, restored = restored, approvals = approvals, elsewhere = elsewhere)

/** 명령 stock_key를 실행해도 되는 화면인가(주식 메뉴와 그 하위). */
private fun isStockRoute(route: String): Boolean = route == "stock" || route.startsWith("stock/")

/**
 * 메뉴 키 → 그 메뉴 스택에 등록한 앱 화면(#582). 새 기능의 앱 화면은 여기 한 줄로 등록한다 — 화면 틀은 그 안을 모른다.
 * tf 메뉴에도 그리핀 화면을 등록한다(#571): tf 모듈 화면이 그리핀 목록·새 대화·대화를 그 스택에 쌓아 열고, 뒤로 가면 tf 화면으로 돌아온다.
 * tf 화면은 그리핀 route를 그 스택에서 열지 않는다(그리핀 대화 링크는 그리핀 메뉴로 옮겨 간다 — open_menu) — 지금 tf 화면은 그대로다.
 */
internal val MENU_SCREENS: Map<String, NativeScreens> =
    mapOf(Menu.GRIFFIN to ChatScreens, TF_MENU to ChatScreens, Menu.ADMIN_USAGE to UsageScreens, // AI 사용량 안 Claude 로그인(UP-262)
        FILES_MENU to FilesScreens, // 파일 탐색기 — 메뉴 전체가 앱 화면(AR-51, UX-262 안 B)
        LIBRARY_MENU to LibraryScreens, // 서재 — 텍스트·만화 뷰어 입구(LEADER-1054, UX-304 안 B). 폴더·미리보기는 '파일' 화면을 그대로
        NEWS_MENU to NewsScreens, // 브리핑 기사 상세(웹뷰 + 노바 시트, LEADER-987 ② · UX-273) — 피드는 SDUI
        CALC_MENU to ChatScreens, // 계산기 [노바] → 노바 새 대화·대화(LEADER-1051) — 계산기 화면(calc·calc/form·calc/result)은 SDUI
        STOCK_MENU to ChatScreens, // 주식 [노바] → 노바 새 대화·대화(LEADER-1141, UX-334) — 주식 화면(stock·stock/…)은 SDUI 그대로
        com.stellaforge.moonlet.ui.novel.NOVEL_MENU to com.stellaforge.moonlet.ui.novel.NovelScreens, // 소설 — 이어 읽는 뷰어만 앱 화면(LEADER-1507)
        ROLEPLAY_MENU to ChatScreens) // 롤플레이 — 그리핀 목록·새 대화·대화 화면을 빌린다(UX 명세 DV-5532, 첫 화면 roleplay = 목록)

/**
 * 서버가 앱 바 [노바](`chat/new?scope=nova`)를 다는 메뉴(서버 `ui/screens/news.py`·`calc.py`·`stock.py` `_nova_button`).
 * 여기 있는 메뉴는 [MENU_SCREENS]에 노바 대화 앱 화면이 등록돼 있어야 한다 — 빠지면 SDUI 그리핀 새 세션(레포 고르기)이 뜬다(LEADER-1051).
 * 서버에 노바 버튼 메뉴를 더하면 여기에도 더한다(`NovaMenuScreensTest`).
 */
internal val NOVA_BUTTON_MENUS = setOf(NEWS_MENU, CALC_MENU, STOCK_MENU)

/** 브리핑 메뉴 키(서버 catalog "news"). */
private const val NEWS_MENU = "news"

/** 부동산 계산기 메뉴 키(서버 catalog "calc"). */
private const val CALC_MENU = "calc"

/** 주식 메뉴 키(서버 catalog "stock"). */
private const val STOCK_MENU = "stock"

/** tf 메뉴 키(서버 메뉴 "tf"). */
private const val TF_MENU = "tf"

/**
 * [key]가 그려져 있고 앱이 보이는(STARTED 이상 — Android·iOS 앞, 데스크톱 창이 최소화 안 됨) 동안 [onShown], 벗어나면 [onHidden].
 * 그려지지 않게 되면(다른 탭으로 옮김) 숨은 것으로 본다(#597).
 */
@Composable
internal fun ShownWhileStarted(key: Any, onShown: () -> Unit, onHidden: () -> Unit) {
    val lifecycle = LocalLifecycleOwner.current.lifecycle
    val shown by rememberUpdatedState(onShown)
    val hidden by rememberUpdatedState(onHidden)
    DisposableEffect(key, lifecycle) {
        if (!lifecycle.currentState.isAtLeast(Lifecycle.State.STARTED)) hidden()
        // 붙이는 순간 지금 상태까지의 이벤트(ON_START 등)가 바로 온다 — 처음 그릴 때의 onShown이 여기서 불린다.
        val observer = LifecycleEventObserver { _, event ->
            when (event) {
                Lifecycle.Event.ON_START -> shown()
                Lifecycle.Event.ON_STOP -> hidden()
                else -> Unit
            }
        }
        lifecycle.addObserver(observer)
        onDispose {
            lifecycle.removeObserver(observer)
            hidden()
        }
    }
}

/**
 * 서버가 내려준 화면을 그리는 범용 화면. 전용 화면이 없는 메뉴는 모두 여기로 온다.
 * 화면 구성·동작은 서버(server/moonlet_server/ui/screens/)가 정하므로 앱 배포 없이 바꿀 수 있다.
 */
@Composable
internal fun ServerScreen(core: MoonletCore, menu: Menu, onOpenMenu: (String) -> Unit) {
    val menuStacks = LocalMenuStacks.current
    val readWindow = com.stellaforge.moonlet.ui.reader.LocalDesktopViewer.current?.novel
    // 스택을 처음 만들 때만(앱을 새로 켰거나 Android가 프로세스를 끝냈다 다시 만듦) 저장해 둔 하위 화면을 되살린다(#596)
    val vm = viewModel(key = "sdui:${menu.key}") {
        menuStack(
            core.ui, menu.key, onError = core.usage::apiError, restored = menuStacks?.take(menu.key).orEmpty(), approvals = core.approvals,
            elsewhere = { route, params -> readWindow?.navigate(route, params) == true },
        )
    }
    remember(vm, menuStacks) { menuStacks?.register(menu.key, vm) }
    val entry = vm.current
    // 스낵바는 화면 틀이 한 곳에 둔다 — 탭 바를 따라 움직이고 입력창을 가리지 않는다(DV-444). 틀이 없을 때만 여기 둔다.
    val frameSnackbar = LocalSnackbar.current
    val snackbar = frameSnackbar?.host ?: remember { SnackbarHostState() }
    val uriHandler = LocalUriHandler.current
    // 새 LocalClipboard는 ClipEntry를 플랫폼마다 따로 만들어야 해서, 글 한 줄 복사는 공용 코드 하나로 되는 옛 API로 둔다.
    @Suppress("DEPRECATION")
    val clipboard = LocalClipboardManager.current
    val sharer = rememberUpdatedState(rememberSharer())
    // 그림·영상은 지금 고른 주소(집 Wi-Fi면 LAN)로 받는다. 주소가 바뀌면 새로 만든다(AR-36).
    val base by core.route.base.collectAsState()
    // 머문 시간은 맨 위 화면의 route로 잰다(새 SDUI 화면을 만들어도 따로 할 일이 없다).
    TrackScreen(core.usage, entry.route)
    // 하위 화면으로 옮기거나 뒤로 가도(route가 바뀌면) 상단 바·탭 바가 숨은 채로 남지 않는다(moonlet #224).
    val chrome = LocalChromeVisibility.current
    LaunchedEffect(entry.route) { chrome?.show() }
    // 이 메뉴가 그려져 있고 앱이 보이는(STARTED) 동안만 자동 조회한다. 탭을 옮기거나 배경으로 가면 멈추고, 돌아오면 한 번 새로 받는다(#597).
    ShownWhileStarted(vm, vm::shown, vm::hidden)

    LaunchedEffect(vm) {
        vm.events.collect { event ->
            when (event) {
                is UiEvent.Toast -> launch {
                    val label = event.action?.str("label")
                    val commands = event.action?.commands("command").orEmpty()
                    if (label == null || commands.isEmpty()) snackbar.showSnackbar(event.message, withDismissAction = true)
                    else if (snackbar.showUndo(event.message, label)) vm.run(commands)
                }
                // 앱 안 화면 링크(moonlet://)·route가 있는 open_menu는 지금 스택에 쌓아 여기 오지 않는다(execute, LEADER-594).
                is UiEvent.OpenUrl -> uriHandler.openBrowsable(resolveBrowserUrl(core.apiBaseUrl, core.route.current, event.url))
                is UiEvent.OpenMenu -> onOpenMenu(event.key)
                is UiEvent.Copy -> {
                    clipboard.setText(AnnotatedString(event.text))
                    // Android 13+는 시스템이 복사 표시를 띄우니 Moonlet 스낵바는 뺀다(UP-155).
                    copyNotice(event.message)?.let { launch { snackbar.showSnackbar(it, withDismissAction = true) } }
                }
                is UiEvent.Share -> sharer.value?.share(event.url, event.title) ?: run {
                    clipboard.setText(AnnotatedString(event.url))
                    copyNotice(SHARE_COPIED)?.let { launch { snackbar.showSnackbar(it, withDismissAction = true) } }
                }
            }
        }
    }
    // 알림 등에서 이 메뉴의 화면을 열어 달라고 하면 navigate처럼 쌓는다(한 번만).
    // 이미 맨 위가 그 화면이면(되살린 화면과 같은 알림을 다시 누름 등) 또 쌓지 않는다(#596).
    LaunchedEffect(vm) {
        core.openRequests.collect { link ->
            if (link?.menu == menu.key && core.openRequests.compareAndSet(link, null) && vm.current.link != link.route to link.params) {
                vm.open(link.route, link.params)
            }
        }
    }
    // 하위 화면이 있으면 시스템 뒤로 가기(Android 뒤로, 웹 브라우저 뒤로 등)로 한 단계 돌아간다.
    NavigationBackHandler(
        state = rememberNavigationEventState(NavigationEventInfo.None),
        isBackEnabled = vm.stack.size > 1,
        onBackCompleted = vm::back,
    )

    /** 한 칸 화면 하나. [side]는 칸이 보여야 할 화면(맨 위)이다. 아니면 사라지는 중이다. */
    @Composable
    fun Entry(shown: UiEntry, side: UiEntry?) {
        val shownScreen = shown.screen
        val leaving = shown !== side
        // 렌더러 33 seen: 이 화면에서 떠나면(다른 화면을 열거나 뒤로) 모인 것을 보낸다
        if (shown.kind == null) DisposableEffect(shown) { onDispose { vm.flushSeen(shown) } }
        LeavingScreen(leaving = leaving) {
            shown.native { shown.kind?.create(NativeHost(core, vm, shown)) }?.let { native ->
                return@LeavingScreen native.Content(NativeChrome(
                    onBack = if (vm.stack.firstOrNull() !== shown && side === entry) ({ if (shown === vm.current) vm.back() }) else null))
            }
            ServerScreenContent(
                screen = shownScreen,
                // 뼈대 동안 하위 화면 제목은 비워 둔다(제목은 내용이라 기기에 저장하지 않는다).
                title = shownScreen?.title ?: if (vm.stack.firstOrNull() !== shown) "" else menu.title,
                skeleton = shown.skeleton,
                scope = rememberEntryScope(vm, shown, base, core),
                listState = shown.listState,
                search = shown.search,
                loading = vm.loading && shown === entry,
                error = vm.error.takeIf { shown === entry },
                // 사라지는 중인 화면의 뒤로 버튼은 모양만 남기고 누름은 무시한다(두 번 눌려 두 단계 빠지지 않게).
                onBack = if (vm.stack.firstOrNull() !== shown && side === entry) ({ if (shown === vm.current) vm.back() }) else null,
            )
        }
    }

    /** 화면(세션 등)을 옮길 때 툭 바뀌지 않게 짧게 페이드 + 살짝 밀기(LEADER-532). 화면마다 스크롤·폼을 따로 두니 전환 중에도 이어진다. */
    @Composable
    fun Stack(target: UiEntry) {
        AnimatedContent(target, Modifier.fillMaxSize(), transitionSpec = {
            // 그 자리에서 바꾼 화면(새 세션 → 대화, LEADER-741)은 전환 없이 바꿔 그린다.
            if (targetState.replaced === initialState) ContentTransform(EnterTransition.None, ExitTransition.None, sizeTransform = null)
            // 스택 위로 옮기면(새로 열기) 오른쪽에서, 빠지면 왼쪽에서 들어온다.
            else screenTransition(forward = initialState in vm.stack && vm.stack.indexOf(initialState) < vm.stack.indexOf(targetState))
        }) { shown -> Entry(shown, target) }
    }

    // 데스크톱 기사 화면의 칸(피드 접힘·노바, LEADER-1101) — 기기에 남은 기억에서 시작한다
    val articleLayout = remember(core) { ArticleLayout(core.layout) }
    val ownFold = vm.current.kind?.ownsFold == true

    /**
     * 넓은 창 띠([PaneStrip]) 위 화면 하나. 머리 줄 버튼은 칸 역할로 정한다([paneHeader], LEADER-696).
     * 창 밖으로 나가는 칸([PaneRole.Off])은 머리 줄을 마지막 모양 그대로 두고(움직이는 동안 버튼이 깜빡이지 않게) 누름만 무시한다.
     */
    @Composable
    fun StripEntry(shown: UiEntry, role: PaneRole) {
        val shownScreen = shown.screen
        val leaving = role == PaneRole.Off
        val last = remember(shown) { arrayOf(PaneHeader()) }
        if (!leaving) last[0] = paneHeader(role, vm.stack.indexOf(shown))
        val header = last[0]
        LeavingScreen(leaving = leaving) {
            val chrome = NativeChrome(
                onBack = when (header.back) {
                    // 왼쪽 칸의 ←: 맨 위를 닫아 창이 한 칸 왼쪽으로(B | C → A | B)
                    PaneBack.Pop -> ({ if (vm.left === shown) vm.back() })
                    // 접혀서 한 칸인 화면의 ←: 숨은 왼쪽 칸을 다시 편다(B → A | B)
                    // (데스크톱 기사 화면은 접기를 제 기억으로 정한다 — 다른 화면의 접힘을 바꾸지 않는다, LEADER-1101)
                    PaneBack.Unfold -> ({ if (shown === vm.current) { if (ownFold) articleLayout.openFeed() else vm.leftCollapsed = false } })
                    null -> null
                },
                onClose = if (header.close) ({ if (shown === vm.current) vm.toRoot() }) else null,
                onFold = if (header.fold) ({ if (shown === vm.current) { if (ownFold) articleLayout.foldFeed() else vm.leftCollapsed = true } }) else null,
            )
            shown.native { shown.kind?.create(NativeHost(core, vm, shown)) }?.let { native -> return@LeavingScreen native.Content(chrome) }
            ServerScreenContent(
                screen = shownScreen,
                title = shownScreen?.title ?: if (vm.stack.firstOrNull() !== shown) "" else menu.title,
                skeleton = shown.skeleton,
                scope = rememberEntryScope(vm, shown, base, core),
                listState = shown.listState,
                search = shown.search,
                loading = vm.loading && shown === entry,
                error = vm.error.takeIf { shown === entry },
                onBack = chrome.onBack,
                onClose = chrome.onClose,
                onFold = chrome.onFold,
            )
        }
    }

    BoxWithConstraints(Modifier.fillMaxSize()) {
        val area = maxWidth
        // 넓은 창(상단 바 없는 넓은 틀 + 본문 칸이 TWO_PANE_MIN 이상)은 두 칸(DV-655). 폰·좁은 창은 지금처럼 한 칸 쌓기.
        val twoPane = LocalTopBar.current == null && maxWidth >= TWO_PANE_MIN
        SideEffect { vm.twoPane = twoPane }
        if (twoPane) {
            // 화면들을 띠 하나에 놓고 끝 두 칸(왼쪽 = 직전 화면, 오른쪽 = 맨 위)을 본다(LEADER-691 → 띠 LEADER-696).
            // 사람이 끌어 고친 왼쪽 칸 폭은 기기에 남겨 앱을 다시 켜도, 다른 메뉴에서도 같다(LEADER-692).
            var listWidth by remember { mutableStateOf(core.layout.listPaneWidth?.dp ?: LIST_PANE) }
            val frame = LocalFrameBackground.current
            PaneStrip(
                vm.stack,
                folded = if (ownFold) !articleLayout.plan(area, clampListPane(listWidth, area)).feed else vm.leftCollapsed,
                listWidth = listWidth,
                onResize = { listWidth = it },
                onResizeDone = { core.layout.listPaneWidth = listWidth.value },
                replacedOf = { it.replaced },
            ) { shown, role ->
                // 오른쪽 칸(한 칸이면 그 칸)이 화면 틀(창 바탕·스낵바 자리)을 맡고, 왼쪽 칸은 제 바탕만 그린다.
                CompositionLocalProvider(
                    LocalFrameBackground provides frame.takeIf { role != PaneRole.Left },
                    LocalOpenedLink provides vm.current.link.takeIf { role == PaneRole.Left },
                    LocalArticleLayout provides articleLayout,
                    LocalArticleArea provides area,
                ) { StripEntry(shown, role) }
            }
        } else {
            CompositionLocalProvider(LocalArticleLayout provides articleLayout, LocalArticleArea provides area) { Stack(entry) }
        }
        if (frameSnackbar == null) SnackbarHost(snackbar, Modifier.align(Alignment.BottomCenter).padding(16.dp).fillMaxWidth())
    }

    // 바텀시트는 연 화면 위에서만(뒤로 가거나 다른 화면을 열면 닫힌다). 두 칸이면 목록이 연 것도.
    vm.sheet?.let { (owner, command) ->
        if (vm.isShown(owner)) ReadingText(owner.screen.isChat) { ServerSheet(command, rememberEntryScope(vm, owner, base, core), vm::closeSheet) }
        else LaunchedEffect(owner) { vm.closeSheet() }
    }

    vm.confirm?.let { pending ->
        AlertDialog(
            onDismissRequest = { vm.answerConfirm(false) },
            text = { Text(pending.message) },
            confirmButton = { TextButton(onClick = { vm.answerConfirm(true) }) { Text(pending.label ?: "확인") } },
            dismissButton = { TextButton(onClick = { vm.answerConfirm(false) }) { Text("취소") } },
        )
    }
}

/** 화면 하나([entry])의 명령·입력 연결. 화면마다 따로 두어 전환 중 사라지는 화면도 제 폼을 그대로 쓴다. */
@Composable
private fun rememberEntryScope(vm: ServerScreenViewModel, entry: UiEntry, base: String, core: MoonletCore): RenderScope =
    remember(entry, base) {
        val unknown = mutableSetOf<String>()
        RenderScope(
            baseUrl = base,
            form = entry.form,
            // 명령은 그 명령을 낸 화면에 한다 — 두 칸에서 목록을 누르면 맨 위(오른쪽 칸)가 아니라 목록이 낸 것(DV-655).
            onCommands = { vm.run(it, origin = entry) },
            press = { vm.run(it, quiet = true, origin = entry) },
            onEdit = { id, value ->
                entry.form[id] = value
                entry.dirty += id
            },
            // 이 앱이 모르는 새 노드를 fallback으로 그렸으면 화면마다 타입별로 한 번 남긴다(옛 앱이 남았는지 보려고).
            onUnknown = { type -> if (unknown.add(type)) core.usage.track("client_error", target = entry.route, detail = "render:$type") },
            upload = { action, id, file -> vm.upload(entry, action, id, file) },
            search = { action, q -> vm.search(entry, action, q) },
            loadMore = { node -> vm.loadMore(entry, node) },
            moreLoading = { entry.more },
            onSeen = { id -> entry.seen += id },
        )
    }

/**
 * 두 칸(목록-상세)을 쓰는 본문 칸의 최소 폭(DV-655). Material 3의 넓은 창(expanded) 기준 840dp를 사이드바를 뺀 본문 칸에 댄다 —
 * 창 폭이 아니라 본문 칸으로 재야 상세 칸이 좁아지지 않는다(사이드바 260dp라 창 1100dp부터, 데스크톱 첫 창 크기).
 */
internal val TWO_PANE_MIN = 840.dp

/** 두 칸의 왼쪽 목록 기본 폭(macOS 메일·Slack 목록과 비슷하게). 사람이 경계를 끌어 바꾸면 그 폭(LEADER-692). */
internal val LIST_PANE = 360.dp

/** 두 칸에서 오른쪽 칸에 열려 있는 화면의 링크. 목록이 그 줄을 칠한다(DV-655). 한 칸이면 null. */
internal val LocalOpenedLink = staticCompositionLocalOf<Pair<String, Map<String, String>>?> { null }

/**
 * [from] 화면이 낸 back 바로 다음 명령이 [next]일 때, 빼고 쌓는 대신 그 자리에서 바꿀지(LEADER-741):
 * 새 세션 화면이 첫 메시지로 세션을 열어 그 대화로 가는 것만. 다른 [뒤로 · 열기]는 지금처럼 빼고 쌓는다(전환 그대로).
 */
internal fun swapsInPlace(from: String, next: JsonObject?): Boolean =
    chatRoute(from) == CHAT_NEW_ROUTE && next?.type == "navigate" && next.str("route")?.let(::chatRoute) == CHAT_SESSION_ROUTE

/** 명령 하나가 여는 앱 안 화면(route · params): navigate, route가 있는 open_menu, moonlet:// open_url. 아니면 null. */
internal fun JsonObject.linkTarget(): Pair<String, Map<String, String>>? {
    fun params() = obj("params")?.mapNotNull { (k, v) -> v.text?.let { k to it } }?.toMap().orEmpty()
    return when (type) {
        "navigate" -> str("route")?.let { it to params() }
        "open_menu" -> str("route")?.let { it to params() }
        "open_url" -> str("url")?.let(ScreenLink::parse)?.let { it.route to it.params }
        else -> null
    }
}

/** 띠 위 칸 머리 줄 맨 왼쪽 ←가 하는 일(LEADER-696): 맨 위를 닫아 한 칸 왼쪽으로([Pop]), 접은 왼쪽 칸을 다시 펴기([Unfold]). */
internal enum class PaneBack { Pop, Unfold }

/** 띠 위 칸 머리 줄의 버튼: 맨 왼쪽 ←([back]), 맨 왼쪽 왼쪽 칸 접기([fold]), 맨 끝 ×(오른쪽 칸 닫기, [close]). */
internal data class PaneHeader(val back: PaneBack? = null, val fold: Boolean = false, val close: Boolean = false)

/**
 * 띠 위 [index]번째 화면이 [role] 칸에 설 때의 머리 줄(집주인 지시 LEADER-696, 레퍼런스 맞대기는 그 PR 본문).
 * - ←는 왼쪽에 숨은 칸이 있을 때만, 지금 보이는 칸 중 가장 왼쪽 칸의 머리 줄 왼쪽 위에 둔다(Material 3 list-detail).
 *   왼쪽 칸이면 맨 위를 닫아 한 칸 왼쪽으로(`B | C → A | B`), 접혀서 한 칸이면 숨은 왼쪽 칸을 다시 편다(`B → A | B`) —
 *   둘 다 "왼쪽에 숨은 칸을 보이기"라 펴기 버튼을 따로 두지 않고 ← 하나로 합쳤다.
 * - 접기는 두 칸일 때 오른쪽 칸 머리 줄 맨 왼쪽(두 칸 경계 바로 옆, LEADER-691 자리 그대로).
 * - ×는 오른쪽 칸(접혀서 한 칸이어도)이 첫 화면 바로 위일 때(DV-655 그대로).
 */
internal fun paneHeader(role: PaneRole, index: Int): PaneHeader = when (role) {
    PaneRole.Left -> PaneHeader(back = PaneBack.Pop.takeIf { index >= 1 })
    PaneRole.Right -> PaneHeader(fold = true, close = index == 1)
    PaneRole.Full -> PaneHeader(back = PaneBack.Unfold.takeIf { index >= 1 }, close = index == 1)
    PaneRole.Off -> PaneHeader()
}

/** 두 칸 각 칸의 최소 폭(LEADER-692). 본문 칸이 [TWO_PANE_MIN]보다 좁으면 한 칸 화면이라 두 칸일 때는 늘 지킬 수 있다. */
internal val PANE_MIN = 280.dp

/** 두 칸 경계를 잡는 영역의 폭(LEADER-692) — 보이는 1dp 선보다 넓게, 왼쪽 칸 쪽으로 더. */
internal val PANE_HANDLE = 12.dp
internal val PANE_HANDLE_LEFT = 8.dp

/** 사람이 고른 왼쪽 칸 폭을 두 칸 모두 [PANE_MIN] 이상이 되게 줄인다. */
internal fun clampListPane(width: Dp, total: Dp): Dp = width.coerceIn(PANE_MIN, maxOf(PANE_MIN, total - PANE_MIN))


/** 화면 전환 시간(ms) — 들어오는 화면. 나가는 화면은 더 빨리 사라져 둘이 겹쳐 보이는 때를 줄인다(LEADER-532). */
internal const val SCREEN_ENTER_MS = 240
internal const val SCREEN_EXIT_MS = 160

/**
 * 화면 전환(LEADER-532): 들어오는 화면은 240ms 동안 나타나며 폭의 1/12만큼 밀려 들어오고, 나가는 화면은 160ms 동안 사라지며 1/24만큼 반대로 밀린다.
 * [forward](새 화면을 쌓음)면 오른쪽에서, 뒤로 가면 왼쪽에서 들어온다. 크게 미는 대신 살짝만 밀어 세션을 바꿀 때 눈이 덜 흔들린다.
 * 크기 애니메이션은 없다(sizeTransform = null) — 화면은 늘 칸을 꽉 채운다. 기본 SizeTransform은 전환 중 키보드로 칸이 줄면 그 높이를 늦게 따라가,
 * 넘친 만큼의 절반을 부모가 위로 밀어 내용이 약 80dp 올라갔다 내려왔다(그리핀 새 대화, LEADER-974 · UX-268).
 */
internal fun screenTransition(forward: Boolean): ContentTransform {
    val dir = if (forward) 1 else -1
    val ease = FastOutSlowInEasing
    return ContentTransform(
        fadeIn(tween(SCREEN_ENTER_MS, easing = ease)) + slideInHorizontally(tween(SCREEN_ENTER_MS, easing = ease)) { dir * it / 12 },
        fadeOut(tween(SCREEN_EXIT_MS, easing = ease)) + slideOutHorizontally(tween(SCREEN_EXIT_MS, easing = ease)) { -dir * it / 24 },
        sizeTransform = null,
    )
}

/**
 * 전환 중 사라지는 화면([leaving])은 화면 틀(상단 바·탭 바·스낵바·창 바탕)에 손대지 않게 떼어 놓는다.
 * 두 화면이 잠깐 함께 그려지는데, 그대로 두면 나가는 화면이 떠나며 상단 바 제목·대화 화면 표시를 지워 들어온 화면 것이 사라진다.
 * 상단 바는 빈 자리를 주어(없으면 본문 머리에 제목 줄이 생겨 모양이 바뀐다) 모양은 그대로 두고 쓰기만 버린다.
 * 나가는 화면은 마지막 크기 그대로 위에 붙여 둔다 — 뒤로 가며 키보드가 함께 내려가도 입력창이 따로 내려가지 않고 화면과 함께 빠진다(UX-268 4).
 */
@Composable
internal fun LeavingScreen(leaving: Boolean, content: @Composable () -> Unit) {
    val idleBar = remember { TopBarState() }
    val topBar = LocalTopBar.current
    val last = remember { arrayOfNulls<Constraints>(1) }
    // 같은 자리에서 값만 바꾼다 — 감싸는 모양이 바뀌면 나가는 화면이 새로 만들어져 번쩍인다.
    Box(Modifier.layout { m, c ->
        if (!leaving || last[0] == null) last[0] = c
        val p = m.measure(last[0]!!)
        layout(c.constrainWidth(p.width), c.constrainHeight(p.height)) { p.place(0, 0) }
    }) {
        CompositionLocalProvider(
            LocalTopBar provides if (leaving) topBar?.let { idleBar } else topBar,
            LocalChromeVisibility provides LocalChromeVisibility.current.takeUnless { leaving },
            LocalSnackbar provides LocalSnackbar.current.takeUnless { leaving },
            LocalFrameBackground provides LocalFrameBackground.current.takeUnless { leaving },
            LocalPaneMoving provides (LocalPaneMoving.current || leaving),
            content = content,
        )
    }
}

/** 화면 JSON 한 장 → 화면. 실제 화면(ServerScreen)과 화면 스냅샷(ScreenSnapshotTest)이 같이 쓴다. */
@Composable
internal fun ServerScreenContent(
    screen: UiScreen?,
    title: String,
    scope: RenderScope,
    listState: LazyListState,
    loading: Boolean,
    error: String?,
    onBack: (() -> Unit)?,
    skeleton: List<String> = DEFAULT_SKELETON,
    search: ScreenSearchState = remember { ScreenSearchState() },
    /** 두 칸의 오른쪽 칸을 닫는다(머리 줄 맨 끝 ×, DV-655). 한 칸이면 null. */
    onClose: (() -> Unit)? = null,
    /** 두 칸의 왼쪽 칸 접기(오른쪽 칸 머리 줄 맨 왼쪽, LEADER-691). 펴기는 ←가 한다(LEADER-696, [paneHeader]). 아니면 null. */
    onFold: (() -> Unit)? = null,
) {
    val screenActions = screen?.actions?.takeIf { it.isNotEmpty() }
    ReadingText(screen.isChat) {
    ScreenScaffold(
        title = title,
        loading = loading,
        error = error,
        onBack = onBack,
        leading = onFold?.let { fold ->
            { IconButton(onClick = fold) { Icon(MoonletIcons.PanelClose, contentDescription = "왼쪽 칸 접기") } }
        },
        actions = if (screenActions == null && onClose == null) null else ({
            screenActions?.forEach { UiNode(it, scope) }
            onClose?.let { IconButton(onClick = it) { Icon(MoonletIcons.Close, contentDescription = "닫기") } }
        }),
        onTitleClick = screen?.titleCommands()?.takeIf { it.isNotEmpty() }?.let { commands -> { scope.onCommands(commands) } },
        background = screen?.bg?.let { MoonletTheme.colors.token(it) },
        scrolled = screen != null && listState.scrolledState(),
        subtitle = screen?.subtitle,
    ) {
        if (screen != null) {
            val composer = screen.composer
            // 화면 search(렌더러 15): 거르는 동안 [+ 새 세션] 같은 떠 있는 버튼은 치우고 아래 칸만 둔다(Claude 앱 모양)
            val searchNode = screen.search.takeIf { composer == null }
            val filter = if (searchNode != null) search.filter else SearchFilter()
            val words = filter.words
            val fab = screen.fab.takeIf { searchNode == null || !search.open }
            val body = if (words.isEmpty()) screen.body else screen.body.filter { it.keepsFor(filter) }
            val keys = remember(body) { bodyKeys(body) }
            // 전폭 목록은 줄마다 LazyColumn 항목으로 편다 — 화면 밖 줄은 그리지 않는다(#600). 맨 아래를 따라가는 화면(대화)은
            // 줄 간격·붙이기 스크롤이 항목 사이 간격에 기대어 그대로 둔다(대화에는 전폭 목록이 없다).
            val spread = !screen.stickBottom
            // 렌더러 16: 입력을 멈추면 서버에 대화 내용까지 찾기를 묻는다(DV-577). 더 치면 앞 물음은 버린다.
            val find = scope.search
            val searchAction = searchNode?.str("action")
            if (find != null && searchAction != null) LaunchedEffect(search.open, search.query) {
                val asked = search.words
                if (asked.isEmpty()) return@LaunchedEffect
                delay(SEARCH_DELAY_MS)
                find(searchAction, search.query.trim())?.let { search.hits = SearchHits(asked, it) }
            }
            // 대화 화면(맨 아래 입력창)은 폰 탭 바를 치운다(DV-411). 상단 바는 다른 화면과 같이 스크롤로 숨고 나온다(DV-439).
            LocalChromeVisibility.current?.let { chrome ->
                DisposableEffect(chrome, composer != null) {
                    chrome.chatScreen = composer != null
                    onDispose { chrome.chatScreen = false }
                }
            }
            // 폰은 본문이 떠 있는 탭 바 뒤까지 이어진다. 목록 끝·떠 있는 버튼은 탭 바 위로 올린다(#181).
            val barInset = LocalBottomBarInset.current
            val stick = if (screen.stickBottom) rememberStickBottom(listState, screen.startTop) else null
            val jumpScope = rememberCoroutineScope()
            // 위 여백은 스크롤 안쪽에 둔다(#172). 첫 노드가 전폭 목록이면 화면 위 여백만 뺀다(아래 contentPadding)
            // 상단 바 몫은 배치 때 읽는다(#601) — 여기서는 그 위에 더할 화면 여백만 정한다
            val topEdge = if (body.firstOrNull()?.isListGroup == true) 0.dp else ScreenEdge
            val rowGap = 12.dp
            val pageMax = screen.maxWidth?.dp
            // 보낸 뒤 서버가 새 pin을 주면 그 줄을 맨 위에 붙인다(렌더러 23, LEADER-643). 앞 메시지 끝이 상단 바 아래끝에 닿게
            // 위 여백 − 바 − 줄 간격만큼 더 올린다 — 바 아래에는 앞 메시지가 안 보이고 내 말 위는 줄 간격만(LEADER-680·686)
            val liftPx = with(LocalDensity.current) { (topEdge - rowGap).coerceAtLeast(0.dp).roundToPx() }
            stick?.keys = keys
            if (stick != null) LaunchedEffect(stick, screen.pin) { stick.onPin(screen.pin, keys.indexOf(screen.pin), liftPx) }
            // 맨 아래 입력창은 대화 위에 떠 있다(LEADER-523): 대화는 입력창 뒤까지 이어지고, 목록 끝·"맨 아래로"는 입력창 높이만큼 올린다.
            // 입력창을 먼저 재고 그 높이로 본문을 같은 측정 단계에서 잰다 — 한 프레임 늦게 따라오지 않는다(issue #643, 그리핀 대화와 같다)
            val focus = LocalFocusManager.current
            // 맨 아래 입력창(렌더러 8): 키보드가 올라오면 키보드 위, 아니면 떠 있는 탭 바 위(#181).
            // 면·구분선 없이 대화 위에 떠 있다(LEADER-597).
            // 입력창이 화면 아래에서 차지하는 높이를 화면 틀에 알려 스낵바가 그 위에 뜨게 한다(DV-444).
            val spot = LocalSnackbar.current
            val density = LocalDensity.current
            if (spot != null && composer != null) DisposableEffect(spot) { onDispose { spot.composerHeight = 0.dp } }
            // dock(렌더러 18, 그리핀 tf 진행 띠 — LEADER-587·590)은 입력창 바로 위에 떠 있는 둥근 버블이다. 대화는 버블 뒤로
            // 그대로 흐르고(목록 높이는 줄지 않음), 대화 끝·"맨 아래로"는 버블까지 합친 높이 위에서 멈춰 마지막 메시지를 가리지 않는다.
            // 아래 떠 있는 것(탭 바·FAB·거르기 칸·입력창과 그 위 대기 말풍선·dock) 뒤로는 본문이 화면 바탕색에 옅어지며 들어간다 —
            // 한 화면에 한 겹, 맨 위 것의 위 끝 기준([BottomFade], LEADER-862). 말풍선 사이·입력창 아래로 대화가 비치지 않는다(LEADER-690).
            val bg = screen.bg?.let { MoonletTheme.colors.token(it) } ?: MoonletTheme.colors.bg
            ComposerLayout(Modifier.fillMaxSize(), composer = {
                composer?.let {
                    Column(
                        Modifier.fillMaxWidth()
                            // 스낵바는 화면 틀(Shell)에 있어 같은 측정 단계에 못 든다 — 그쪽만 크기를 적어 알린다
                            .onSizeChanged { size -> spot?.composerHeight = with(density) { size.height.toDp() } }
                            .padding(bottom = composerBottom(barInset)),
                    ) {
                        // 답하는 중에 보낸 대기 말풍선(렌더러 25, LEADER-656)은 그 위에 — 대화 말풍선과 같은 모양으로 떠 있다.
                        // 첫 말풍선이 생기면 묶음이 아래에서 펼쳐지고 마지막이 빠지면 접힌다 — 안의 말풍선은 서버 key로 하나씩(issue #603)
                        QueueIn(screen.queue) {
                            UiNode(it, scope, Modifier.fillMaxWidth().testTag("screen-queue"))
                        }
                        screen.dock?.let { DockBubble(it, scope) }
                        // 맨 위부터 여는 화면(start_top)은 글을 보내면 맨 아래로 내려가 방금 단 글까지 따라간다(LEADER-596).
                        // pin을 주는 화면(그리핀)은 보낸 뒤 오는 새 pin 줄을 맨 위에 붙인다(LEADER-643).
                        ScreenComposer(it, scope, onSend = {
                            stick?.arm(screen.pin)
                            if (screen.startTop) stick?.let { s -> jumpScope.launch { s.jump() } }
                        })
                    }
                }
            }) { composerHeight ->
                // 카드 여러 열(grid, 렌더러 43)은 본문 폭으로 열 수를 골라 줄마다 한 항목으로 편다 — 폭은 같은 측정 단계에서 온다(ComposerLayout)
                val bodyWidth = LocalBodyWidth.current
                val entries = remember(body, keys, filter, spread, bodyWidth) { bodyEntries(body, keys, filter, spread, bodyWidth) }
                val itemKeys = remember(entries) { entries.map { it.key } }
                val loadMore = rememberLoadMore(screen, body, keys, itemKeys, listState, scope)
                Box(Modifier.fillMaxSize().then(if (composer != null) Modifier.dismissComposerOnTap(focus) else Modifier)) {
                    // 목록은 화면 가로 끝까지 그리고, 화면 여백은 본문 한 덩이마다 준다 — 전폭 목록(list_group)만 여백 없이
                    // 끝까지 닿는다(LEADER-585). 넓은 화면도 칸 폭을 다 쓴다(DV-655).
                    LazyColumn(
                        Modifier.fillMaxSize().bleed(ScreenSide).stickBottom(stick, listState),
                        state = listState,
                        // 펼친 목록 줄 사이에는 간격이 없어 덩이 사이 간격은 항목이 위에 둔다([spread]). 대화는 예전처럼 항목 사이 간격
                        verticalArrangement = if (spread) Arrangement.Top else Arrangement.spacedBy(rowGap),
                        // 위 여백은 스크롤 안쪽에 둔다(#172). 아래는 떠 있는 것의 위 끝 + [BottomFadeAbove] — 맨 끝까지 내리면 마지막 줄 아래 끝이
                        // fade가 시작하는 자리에 닿아 옅어지지 않는다(LEADER-862). 떠 있는 버튼 위 끝 = 탭 바 + [Space.LG] + 버튼 높이.
                        // 탭 바가 스크롤로 숨는 정도는 읽지 않는다 — 스크롤 중 여백이 바뀌면 목록이 흔들린다.
                        // 첫 노드가 전폭 목록이면 목록 위 화면 여백(ScreenEdge)만 뺀다(LEADER-640). 줄 자체의 위 여백은 그대로라
                        // 첫 줄은 상단 바 바로 아래에서 다른 줄과 같은 높이로 시작한다 — 바 밑에 깔리지 않는다(LEADER-699).
                        contentPadding = insetPadding(
                            LocalTopBarInset.current, topEdge,
                            bottom = when {
                                composer != null -> composerHeight + BottomFadeAbove
                                screen.fab != null || searchNode != null -> barInset + Space.LG + FloatingHeight + BottomFadeAbove
                                else -> barInset + 72.dp
                            },
                        ),
                    ) {
                        if (words.isNotEmpty() && body.isEmpty()) item {
                            PageColumn(maxWidth = pageMax) { EmptyState("‘${search.query.trim()}’에 맞는 것이 없어요", icon = MoonletIcons.Search) }
                        }
                        // 줄은 노드 key로(렌더러 21, AR-41) — 위에 줄이 끼어도 보던 줄·줄마다의 상태가 제자리에 있다
                        // 펼친 목록 줄은 목록 key + 줄 key(UX-161)
                        items(entries.size, key = { entries[it].key }, contentType = { if (entries[it].row) "row" else null }) { i ->
                            val e = entries[i]
                            // 서버 key가 있는 덩이·줄은 생기고 빠질 때 아래가 튀지 않고 밀린다(DV-934, UX-161). 그리핀 대화는 내 말 붙이기·
                            // 맨 아래 따라가기 스크롤과 겹쳐 뺀다.
                            val move = if (!screen.isChat && e.moves) Modifier.animateItem() else Modifier
                            val gap = if (spread && i > 0 && !e.joined) Modifier.padding(top = rowGap) else Modifier
                            PageColumn(edgeToEdge = e.edge, maxWidth = pageMax, modifier = move.then(gap)) {
                                CompositionLocalProvider(LocalSearchFilter provides filter, LocalLoadMore provides loadMore) {
                                    when {
                                        e.row -> ListGroupRow(e.node, scope, divider = e.joined)
                                        e.cells != null -> SelectableText { GridRow(e.cells, e.cellKeys, e.columns) { UiNode(it, scope) } }
                                        else -> BodyItem(e.node, scope)
                                    }
                                }
                            }
                        }
                        // 붙인 내 말이 답이 짧아도 맨 위에 머물게 목록 끝을 채우는 빈 칸
                        if (stick?.pinned != null) item(key = FILLER_KEY) {
                            Spacer(Modifier.height(with(LocalDensity.current) { stick.filler.toDp() }))
                        }
                    }
                    // 떠 있는 것 중 맨 위 것의 위 끝: 입력창 칸(대기 말풍선·dock 포함) · [+ 새 세션]·거르기 칸(같은 자리·같은 높이)
                    val floatingTop = when {
                        composer != null -> composerHeight
                        screen.fab != null || searchNode != null ->
                            (if (searchNode != null) searchBottom(barInset) else Space.LG + composerBottom(barInset)) + FloatingHeight
                        else -> 0.dp
                    }
                    BottomFade(bg, barInset, floatingTop)
                    // 스낵바는 떠 있는 버튼·🔍 위에 뜬다(UX-447). 입력창 화면은 composerHeight로 이미 알린다 — 여기서는 빼 그 자리를 그대로 둔다
                    ReportFloatingTop(if (composer != null) 0.dp else floatingTop)
                    // 위로 올려 읽는 동안만 "맨 아래로"(DV-431). 따라가는 동안은 새 답이 와도 알아서 내려간다. 입력창 바로 위에 뜬다.
                    // 내 말을 붙여 둔 동안도 아래에 답이 더 있으면 뜬다. [+ 새 세션]과 같은 움직임으로 생기고 사라진다(issue #603).
                    if (stick != null) {
                        FloatingIn(stick.jumpShown, Modifier.align(Alignment.BottomCenter)
                            .padding(bottom = composerHeight + Space.SM).offset(y = FAB_SHADOW)) { pad ->
                            JumpToBottom(onClick = whenShown { jumpScope.launch { stick.jump(animate = true) } }, modifier = pad)
                        }
                    }
                    // 거르기 칸이 펼쳐지는 동안 [+ 새 세션]은 서서히 사라지고, 닫으면 서서히 돌아온다(DV-576).
                    // 흐려지는 동안은 버튼을 한 장으로 그려 그 테두리 밖 그림자가 네모로 잘린다 — 그림자 몫(FAB_SHADOW)만큼 판을 넓혀 둔다.
                    screen.fab?.let { node ->
                        AnimatedVisibility(
                            visible = fab != null,
                            modifier = Modifier.align(Alignment.BottomEnd)
                                .padding(bottom = if (searchNode != null) searchBottom(barInset) else Space.LG + composerBottom(barInset))
                                .offset(FAB_SHADOW, FAB_SHADOW),
                            enter = fadeIn(tween(SEARCH_ANIM_MS)) + scaleIn(tween(SEARCH_ANIM_MS), initialScale = 0.8f),
                            exit = fadeOut(tween(SEARCH_ANIM_MS)) + scaleOut(tween(SEARCH_ANIM_MS), targetScale = 0.8f),
                        ) {
                            FloatingAction(
                                label = node.str("label").orEmpty(),
                                onClick = { scope.onCommands(node.commands("action")) },
                                modifier = Modifier.padding(FAB_SHADOW),
                                icon = rememberPathIcon(node.str("icon")),
                            )
                        }
                    }
                    // 거르기는 버튼 자리에서 펼쳐지고, 키보드가 그 자리를 넘으면 키보드 바로 위를 따라간다(searchBottom, DV-576)
                    searchNode?.let {
                        ScreenSearch(it, search, Modifier.align(Alignment.BottomStart).padding(bottom = searchBottom(barInset)))
                    }
                }
            }
        } else if (error == null) {
            Box(Modifier.padding(ScreenContentPadding)) { SkeletonBody(skeleton) }
        }
    } }
}

/**
 * 입력창 위에 떠 있는 dock 버블(그리핀 tf 진행 띠, LEADER-590): 입력창 카드와 같은 면·테두리·그림자로 대화와 나눈다.
 * 높이는 [dockHeightLimit]까지, 넘으면 펼친 내용(disclosure scroll)이 버블 안에서 스크롤한다.
 */
@Composable
private fun DockBubble(dock: JsonObject, scope: RenderScope) {
    val c = MoonletTheme.colors
    val shape = RoundedCornerShape(Radius.LG)
    Surface(
        Modifier.fillMaxWidth().padding(top = Space.SM).dockHeightLimit().floatingShadow(shape, c.isDark).testTag("screen-dock"),
        shape = shape,
        color = c.surfaceRaised,
        contentColor = c.text,
        border = floatingEdge(c),
    ) {
        Column(Modifier.padding(horizontal = Space.MD, vertical = Space.XS)) { UiNode(dock, scope, Modifier.fillMaxWidth()) }
    }
}

/**
 * 화면 본문 한 덩이(답 하나·티켓 본문 등). 덩이 안의 글은 데스크톱은 끌어서, 폰은 길게 눌러 골라 복사한다(DV-469).
 * 누르는 노드는 UiNode가 고르기에서 뺀다. 덩이마다 따로 감싸 목록이 스크롤로 항목을 버려도 고르기가 꼬이지 않는다.
 */
@Composable
internal fun BodyItem(node: JsonObject, scope: RenderScope) {
    SelectableText { UiNode(node, scope) }
}

/**
 * 본문 LazyColumn 항목 하나: 본문 덩이([row] false) 또는 펼친 전폭 목록의 줄 하나([row] true, #600).
 * [joined]는 같은 목록의 앞 줄에 붙는 줄(위 간격 없이 구분선), [moves]는 key가 서버에서 와 움직임을 낼 수 있는 항목.
 */
internal class BodyEntry(
    val key: String, val node: JsonObject, val row: Boolean, val joined: Boolean, val moves: Boolean, val edge: Boolean,
    /** grid(렌더러 43)의 여러 열 한 줄: 그 줄의 카드·칸 key·열 수. 1열이면 null — 카드마다 한 항목(평평하게 놓은 것과 같다). */
    val cells: List<JsonObject>? = null, val cellKeys: List<String> = emptyList(), val columns: Int = 1,
)

/** 목록 key와 줄 key 사이 — 서버 key에 쓰지 않는 글자라 본문 줄 key와 겹치지 않는다. */
private const val ROW_SEP = '\u001F'

/** 펼쳐도 되는 전폭 목록: 줄 바깥에 그릴 것(배경·테두리·폭·누르기 등)이 없다. 있으면 예전처럼 한 덩이로 그린다. */
private val SPREAD_KEYS = setOf("type", "variant", "padding", "spacing", "children", "key", "id", "h", "filter", "search_key")

/**
 * 본문을 LazyColumn 항목으로 편다(#600): [spread]면 전폭 목록(list_group)을 줄마다 한 항목으로 — 수백 줄 목록도 보이는 줄만 그린다.
 * 줄 key는 [rowKeys](UX-161)라 다시 받아도 바뀐 줄만 움직이고, 거르는 동안 숨는 줄은 뺀다(DV-656 — 숨은 줄 몫의 선이 쌓이지 않게).
 */
internal fun bodyEntries(body: List<JsonObject>, keys: List<String>, filter: SearchFilter, spread: Boolean, width: Dp? = null): List<BodyEntry> {
    val out = ArrayList<BodyEntry>(body.size)
    val used = keys.toHashSet()
    body.forEachIndexed { i, node ->
        val key = keys[i]
        if (spread && width != null && node.isGrid) {
            gridEntries(node, key, filter, width, used, out)
            return@forEachIndexed
        }
        if (!spread || !node.isListGroup || !node.keys.all { it in SPREAD_KEYS }) {
            out += BodyEntry(key, node, row = false, joined = false, moves = !key.startsWith("#"), edge = node.isListGroup)
            return@forEachIndexed
        }
        val rows = node.objects("children").filterNot { it.hiddenBy(filter) }
        rowKeys(rows).forEachIndexed { r, k ->
            out += BodyEntry("$key$ROW_SEP$k", rows[r], row = true, joined = r > 0, moves = !k.startsWith("#"), edge = true)
        }
    }
    return out
}

/**
 * grid(렌더러 43, UX-351)를 LazyColumn 항목으로 편다: 1열이면 카드마다 한 항목(카드 key 그대로 — 평평하게 놓은 화면과 픽셀까지 같다),
 * 여러 열이면 한 줄에 한 항목(key = grid key + 그 줄 첫 카드 key). 화면 밖 줄은 그리지 않는다.
 */
private fun gridEntries(node: JsonObject, key: String, filter: SearchFilter, width: Dp, used: MutableSet<String>, out: MutableList<BodyEntry>) {
    val cells = node.gridCells(filter)
    val cellKeys = rowKeys(cells)
    val columns = node.gridColumnsAt(width)
    fun own(k: String) = if (!k.startsWith("#") && used.add(k)) k else "$key$ROW_SEP$k"
    if (columns == 1) {
        cells.forEachIndexed { r, cell ->
            out += BodyEntry(own(cellKeys[r]), cell, row = false, joined = false, moves = !cellKeys[r].startsWith("#"), edge = false)
        }
        return
    }
    cells.indices.chunked(columns).forEach { at ->
        val first = cellKeys[at[0]]
        out += BodyEntry("$key$ROW_SEP$first", node, row = false, joined = false, moves = !first.startsWith("#"), edge = false,
            cells = at.map { cells[it] }, cellKeys = at.map { cellKeys[it] }, columns = columns)
    }
}

/** 펼친 전폭 목록의 줄 하나: [ListGroup]과 같은 모양 — 둘째 줄부터 위에 0.5dp 선, 줄 안쪽 여백은 [Inset.PAGE]. */
@Composable
private fun ListGroupRow(node: JsonObject, scope: RenderScope, divider: Boolean) {
    Column(Modifier.fillMaxWidth()) {
        if (divider) HorizontalDivider(Modifier.padding(start = Inset.PAGE), thickness = 0.5.dp, color = MoonletTheme.colors.line)
        CompositionLocalProvider(LocalListRowSide provides Inset.PAGE) { BodyItem(node, scope) }
    }
}

/**
 * 본문 한 덩이의 자리: 칸 폭을 다 쓰고, [edgeToEdge]가 아니면 좌우에 화면 여백([Inset.PAGE]).
 * 넓은 창도 폭을 자르지 않는다 — 전체 화면에서 오른쪽이 비어 보였다(집주인 지시 DV-655, LEADER-585의 840dp 한도를 뺌).
 * 넓은 창은 목록-상세 두 칸([PaneStrip])으로 나뉘어 한 칸이 지나치게 넓어지는 일이 적다.
 * 화면이 [maxWidth](렌더러 26 max_width — 폼 화면)를 주면 줄을 그 폭까지만 쓰고 칸 가운데에 세운다(LEADER-701).
 * 폰처럼 칸이 그보다 좁으면 지금과 같다.
 */
@Composable
private fun PageColumn(edgeToEdge: Boolean = false, maxWidth: Dp? = null, modifier: Modifier = Modifier, content: @Composable () -> Unit) {
    val row = Modifier.fillMaxWidth().padding(horizontal = if (edgeToEdge) 0.dp else Inset.PAGE)
    if (maxWidth == null) Box(modifier.then(row)) { content() }
    else Box(modifier.fillMaxWidth(), contentAlignment = Alignment.TopCenter) { Box(Modifier.widthIn(max = maxWidth).then(row)) { content() } }
}

/**
 * 그리핀 대화 화면인가: 두 줄 카드 입력창(composer style="card", 렌더러 12)은 그리핀 대화·새 세션에만 있다.
 * 이 화면과 그 위에 뜨는 바텀시트만 넉넉한 본문·밑줄 링크([ReadingText])로 그린다(DV-455). 색은 Moonlet 테마 그대로(LEADER-505).
 */
internal val UiScreen?.isChat: Boolean get() = this?.composer?.str("style") == "card"

/** 제목을 누르면 할 명령(렌더러 6 title_click). 노드의 click처럼 하나 또는 목록. */
internal fun UiScreen.titleCommands(): List<JsonObject> = when (val value = titleClick) {
    is JsonObject -> listOf(value)
    is JsonArray -> value.filterIsInstance<JsonObject>()
    else -> emptyList()
}
