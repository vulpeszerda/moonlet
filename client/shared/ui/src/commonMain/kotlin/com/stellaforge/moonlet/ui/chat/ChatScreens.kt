package com.stellaforge.moonlet.ui.chat

import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.ui.platform.LocalUriHandler
import com.stellaforge.moonlet.core.MoonletCore
import com.stellaforge.moonlet.core.ScreenLink
import com.stellaforge.moonlet.core.model.Menu
import com.stellaforge.moonlet.core.network.ApiException
import com.stellaforge.moonlet.ui.griffin.GriffinAlpha
import com.stellaforge.moonlet.ui.griffin.LocalGriffinAlpha
import com.stellaforge.moonlet.ui.griffin.LocalReposAction
import com.stellaforge.moonlet.ui.griffin.repoAdder
import com.stellaforge.moonlet.ui.sdui.LocalOpenedLink
import com.stellaforge.moonlet.ui.sdui.NativeChrome
import com.stellaforge.moonlet.ui.sdui.NativeHost
import com.stellaforge.moonlet.ui.sdui.NativeKind
import com.stellaforge.moonlet.ui.sdui.NativeScreen
import com.stellaforge.moonlet.ui.sdui.NativeScreens
import com.stellaforge.moonlet.ui.sdui.UiEntry
import com.stellaforge.moonlet.ui.news.NEWS_ARTICLE_ROUTE
import com.stellaforge.moonlet.ui.news.opensInApp
import com.stellaforge.moonlet.ui.news.platformArticleWeb
import com.stellaforge.moonlet.ui.sdui.openBrowsable
import com.stellaforge.moonlet.ui.sdui.resolveBrowserUrl
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive

/**
 * 그리핀 메뉴 스택에 등록하는 앱 화면(#582, DV-804). 화면 틀은 이 등록만 안다 — 그리핀 상태를 만들고 서로 잇는 일은 여기서 한다.
 * 앱이 모르는 그리핀 route는 [chatNative]가 null — SDUI로 그린다.
 */
internal val ChatScreens = NativeScreens(::chatNative)

/** 대화 화면이면 그 세션 번호(LEADER-704). */
internal val UiEntry.chatSid: Int? get() = (kind as? ChatNative.Session)?.sid

/** 레포·세션 목록·보관함이면 목록 데이터를 물을 params(LEADER-724 4). */
internal val UiEntry.chatList: Map<String, String>? get() = (kind as? ChatNative.Listing)?.params

/** 새 세션 화면이면 참. */
internal val UiEntry.chatNew: Boolean get() = kind == ChatNative.New

/** 작은 화면([CHAT_PAGE_ROUTES])이면 참. */
internal val UiEntry.chatPage: Boolean get() = kind == ChatNative.Page

internal fun ChatNative.screen(host: NativeHost): NativeScreen = when (this) {
    is ChatNative.Session -> SessionScreen(host, sid)
    is ChatNative.Listing -> ListScreen(host, params)
    ChatNative.New -> NewScreen(host)
    ChatNative.Page -> PageScreen(host)
}

/**
 * 보관을 [pops]개 아래 목록에 맡긴다(DV-957): 그 화면들을 닫고, 그 목록이 줄을 먼저 빼고 `op/archive`를 부른다
 * (알림·되돌리기·실패 되돌림도 그 목록이 — 밀어서 보관과 같은 길). 이 화면이 맨 위가 아니거나 아래가 그리핀 목록이 아니면 false(옛 길).
 */
private fun NativeHost.archiveVia(sid: Int, args: JsonObject, pops: Int): Boolean {
    val list = (below(pops) as? ListScreen)?.state ?: return false
    leave(pops)
    list.op(sid, "archive", args)
    return true
}

/**
 * 그리핀 화면 공통 틀: 알파 모드(기기 설정, LEADER-743·744)는 [LocalGriffinAlpha]로, 레포 추가 시트가 부르는 길
 * (LEADER-791 → 전용 길 `POST /api/cc/repos`, 받은 레포는 저장소에 바로 — DV-957)은 [LocalReposAction]으로 내려준다.
 * 알파 모드는 그리핀 메뉴 스택 것이다 — 다른 메뉴(tf)에서 연 그리핀 화면에는 스위치·카드를 내리지 않는다(#571, docs/chat-core.md 3단계 기준).
 */
@Composable
private fun ChatFrame(host: NativeHost, content: @Composable () -> Unit) {
    val core = host.core
    val alpha by core.griffinAlpha.on.collectAsState()
    val reposAction = remember(core) { repoAdder(core.chat, core.griffinData) }
    val shown = GriffinAlpha(alpha, core.griffinAlpha::set).takeIf { host.menu == Menu.GRIFFIN }
    CompositionLocalProvider(LocalGriffinAlpha provides shown, LocalReposAction provides reposAction, content = content)
}

/**
 * 글 안 링크를 브라우저로(파일은 지금 고른 LAN·Tailscale 길로). 브리핑 메뉴의 노바 대화 속 웹 링크만 앱 안 기사 화면으로 쌓는다(LEADER-1101, 결정 UP-339) —
 * 페이지를 앱 안에서 다 다루는 웹뷰가 있는 기기에서.
 */
@Composable
private fun browser(host: NativeHost): (String) -> Unit {
    val core = host.core
    val uriHandler = LocalUriHandler.current
    return { url ->
        if (opensInApp(host.menu, url, platformArticleWeb?.injects == true)) host.push(NEWS_ARTICLE_ROUTE, mapOf("u" to url))
        else uriHandler.openBrowsable(resolveBrowserUrl(core.apiBaseUrl, core.route.current, url))
    }
}

/**
 * 대화(LEADER-704). 화면 사이 이동은 SDUI 화면과 같다 — 여는 화면은 지금 탭 스택 맨 위에 쌓고, 보관한 뒤에는 목록으로 돌아간다.
 * 새 세션 화면에서 바꿔 든 대화면 보낸 말풍선·상단 바·입력창·포커스를 이어 받아 첫 프레임부터 그린다(LEADER-741).
 */
private class SessionScreen(private val host: NativeHost, private val sid: Int) : NativeScreen {
    val state = ChatSession(host.core.chat, sid, host.scope, host::apiError, host.core.chatCache.handle(host.core.chat.space), work = host.work,
        connection = host.core.realtime.state).also { s ->
        (host.replaced as? NewScreen)?.state?.handoff()?.let(s::seed)
        s.archiveVia = { args -> host.archiveVia(sid, args, 1) } // [⋮] 보관하기: 목록으로 돌아가 그 목록이 줄을 먼저 뺀다(DV-957)
    }

    @Composable
    override fun Content(chrome: NativeChrome) = ChatFrame(host) {
        // 이 대화가 열려 있는 동안 서버에 알린다 — 파일 노바가 이 기기 파일을 읽을 때 이 앱에 부탁한다(LEADER-1360, UX-433 3절)
        DisposableEffect(sid) {
            host.core.filesBridge.opened(sid)
            onDispose { host.core.filesBridge.closed(sid) }
        }
        val base by host.core.route.base.collectAsState()
        ChatSessionScreen(
            session = state,
            invalidations = host.core.ui.invalidations,
            listState = host.listState,
            baseUrl = base,
            onBack = chrome.onBack,
            onOpen = host::push,
            onOpenUrl = browser(host),
            onLeave = host::leave,
            onClose = chrome.onClose,
            onFold = chrome.onFold,
        )
    }
}

/** 레포·세션 목록·보관함(LEADER-724 4). 줄을 누르면 이 화면에서 연다 — 두 칸의 왼쪽 칸이면 오른쪽 칸을 그 화면으로 바꾼다. */
private class ListScreen(private val host: NativeHost, params: Map<String, String>) : NativeScreen {
    val state = ChatListState(host.core.chat, params, host.scope, host::apiError, store = host.core.griffinData, work = host.work,
        deleteRepo = host.core.chat::deleteRepo)

    @Composable
    override fun Content(chrome: NativeChrome) = ChatFrame(host) {
        // 그리핀 저장소를 미리 채운다(DV-924) — 홈·목록에서 [+ 새 세션]을 누르면 서버를 기다리지 않고 바로 그린다. 차 있으면 받지 않는다
        LaunchedEffect(host.core) {
            try {
                host.core.griffinData.prefetch()
            } catch (e: ApiException) {
                host.apiError(e)
            }
        }
        ChatListScreen(
            state = state,
            invalidations = host.core.ui.invalidations,
            listState = host.listState,
            title = null,
            onBack = chrome.onBack,
            onOpen = host::open,
            opened = LocalOpenedLink.current,
            onClose = chrome.onClose,
            onFold = chrome.onFold,
        )
    }
}

/**
 * 새 세션(DV-804). 동작은 이 화면의 SDUI 액션(route admin.cc/new)을 이 화면의 지금 params로 부르고 — 레포 줄에서 레포를 바꾸면 r이 바뀐다(LEADER-791) —
 * 돌아온 명령(세션 열기·예약 만들기 열기·알림)은 스택이 이 화면에서 실행한다.
 */
private class NewScreen(private val host: NativeHost) : NativeScreen {
    val state: ChatNewState = ChatNewState(
        host.core.chat, host.link, host.scope,
        action = { name, args, form -> host.core.ui.action(host.route, state.params, name, args, form).effects },
        run = host::run,
        onError = host::apiError,
        store = host.core.griffinData,
        work = host.work,
        cache = host.core.chatCache.handle(host.core.chat.space),
    )

    /** 새 세션이 열려 대화로 바뀌었다 — 그 레포·backend의 세션 목록과 홈 최근 대화 탭에 서버보다 먼저 줄을 얹는다(UX-156, LEADER-791). */
    override fun replacedBy(next: NativeKind?) {
        val sid = (next as? ChatNative.Session)?.sid ?: return
        state.opened(sid)
    }

    @Composable
    override fun Content(chrome: NativeChrome) = ChatFrame(host) {
        val browse = browser(host)
        ChatNewScreen(
            state = state,
            invalidations = host.core.ui.invalidations,
            listState = host.listState,
            onBack = chrome.onBack,
            // 글 안 링크: 앱 안 주소면 그 화면, 아니면 브라우저(대화 화면과 같다)
            onOpenLink = { url -> ScreenLink.parse(url)?.let { host.open(it.route, it.params) } ?: browse(url) },
            onClose = chrome.onClose,
            onFold = chrome.onFold,
        )
    }
}

/** 작은 화면(DV-804). 동작은 이 화면의 SDUI 액션(같은 route)을 그대로 부르고, 돌아온 명령(뒤로·알림)은 스택이 이 화면에서 실행한다. */
private class PageScreen(private val host: NativeHost) : NativeScreen {
    val state = ChatPageState(
        host.core.chat, host.route, host.link, host.scope,
        action = { name, args, form ->
            host.core.ui.action(host.route, host.params, name, args, form).effects.also {
                // 새 세션 OpenCode 모델 고르기(DV-924): 고른 모델은 그 레포 새 세션 화면의 앱 상태로(그 화면은 그리핀 알림에 다시 받지 않는다)
                val r = host.params["r"]
                if (chatRoute(host.route) == CHAT_MODELS_ROUTE && name == "pick" && r != null) {
                    val picked = (args["model"] as? JsonPrimitive)?.content.orEmpty()
                    host.peers().mapNotNull { (it as? NewScreen)?.state }.lastOrNull { s -> s.params["r"] == r }?.pickModel(picked)
                }
            }
        },
        run = host::run,
        onError = host::apiError,
        store = host.core.griffinData,
        work = host.work,
        sessions = { host.peers().mapNotNull { (it as? SessionScreen)?.state } },
        leave = { host.leave() },
        notify = host::toast,
        archiveVia = { sid, args, pops -> host.archiveVia(sid, args, pops) },
    )

    @Composable
    override fun Content(chrome: NativeChrome) = ChatFrame(host) {
        ChatPageScreen(state, host.core.ui.invalidations, host.listState, onBack = chrome.onBack, onClose = chrome.onClose, onFold = chrome.onFold)
    }
}
