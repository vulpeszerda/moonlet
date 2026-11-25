package com.stellaforge.moonlet.ui.news

import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.core.Animatable
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.Image
import androidx.compose.foundation.gestures.Orientation
import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.gestures.awaitFirstDown
import androidx.compose.foundation.gestures.drag
import androidx.compose.foundation.gestures.draggable
import androidx.compose.foundation.gestures.rememberDraggableState
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.SnackbarDuration
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.SnackbarResult
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.SideEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.shadow
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.input.pointer.pointerHoverIcon
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.input.pointer.positionChange
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.runtime.rememberUpdatedState
import com.stellaforge.moonlet.ui.common.LocalPaneMoving
import com.stellaforge.moonlet.ui.common.WebCover
import com.stellaforge.moonlet.ui.components.NovaGlyph
import com.stellaforge.moonlet.ui.sdui.resizeHorizontalCursor
import androidx.compose.ui.platform.LocalClipboardManager
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalUriHandler
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.navigationevent.NavigationEventInfo
import androidx.navigationevent.compose.NavigationBackHandler
import androidx.navigationevent.compose.rememberNavigationEventState
import com.stellaforge.moonlet.core.network.ApiException
import com.stellaforge.moonlet.ui.chat.CHAT_NEW_ROUTE
import com.stellaforge.moonlet.ui.chat.CHAT_SESSION_ROUTE
import com.stellaforge.moonlet.ui.chat.ChatNewScreen
import com.stellaforge.moonlet.ui.chat.ChatNewState
import com.stellaforge.moonlet.ui.chat.ChatSession
import com.stellaforge.moonlet.ui.chat.ChatSessionScreen
import com.stellaforge.moonlet.ui.chat.SheetCard
import com.stellaforge.moonlet.ui.chat.chatNative
import com.stellaforge.moonlet.ui.chat.chatRoute
import com.stellaforge.moonlet.ui.common.LocalBottomBarInset
import com.stellaforge.moonlet.ui.common.LocalChromeVisibility
import com.stellaforge.moonlet.ui.common.LocalSnackbar
import com.stellaforge.moonlet.ui.common.LocalTopBar
import com.stellaforge.moonlet.ui.common.LocalTopBarInset
import com.stellaforge.moonlet.ui.common.NoTopBarInset
import com.stellaforge.moonlet.ui.common.ScreenScaffold
import com.stellaforge.moonlet.ui.common.ScreenSide
import com.stellaforge.moonlet.ui.common.safeBottom
import com.stellaforge.moonlet.ui.components.BottomFade
import com.stellaforge.moonlet.ui.components.ButtonVariant
import com.stellaforge.moonlet.ui.components.CardVariant
import com.stellaforge.moonlet.ui.components.EmptyState
import com.stellaforge.moonlet.ui.components.FloatingHeight
import com.stellaforge.moonlet.ui.components.ListRow
import com.stellaforge.moonlet.ui.components.MoonletButton
import com.stellaforge.moonlet.ui.components.MoonletCard
import com.stellaforge.moonlet.ui.components.MoonletChip
import com.stellaforge.moonlet.ui.components.bleed
import com.stellaforge.moonlet.ui.sdui.NativeChrome
import com.stellaforge.moonlet.ui.sdui.NativeHost
import com.stellaforge.moonlet.ui.sdui.NativeKind
import com.stellaforge.moonlet.ui.sdui.NativeScreen
import com.stellaforge.moonlet.ui.sdui.NativeScreens
import com.stellaforge.moonlet.ui.sdui.BottomSheet
import com.stellaforge.moonlet.ui.sdui.SHARE_COPIED
import com.stellaforge.moonlet.ui.sdui.SheetFrame
import com.stellaforge.moonlet.ui.sdui.Sharer
import com.stellaforge.moonlet.ui.sdui.TWO_PANE_MIN
import com.stellaforge.moonlet.ui.sdui.bool
import com.stellaforge.moonlet.ui.sdui.copyNotice
import com.stellaforge.moonlet.ui.sdui.int
import com.stellaforge.moonlet.ui.sdui.obj
import com.stellaforge.moonlet.ui.sdui.openBrowsable
import com.stellaforge.moonlet.ui.sdui.rememberSharer
import com.stellaforge.moonlet.ui.sdui.resolveBrowserUrl
import com.stellaforge.moonlet.ui.sdui.resolveUrl
import com.stellaforge.moonlet.ui.sdui.str
import com.stellaforge.moonlet.ui.sdui.text
import com.stellaforge.moonlet.ui.sdui.type
import com.stellaforge.moonlet.ui.theme.Inset
import com.stellaforge.moonlet.ui.theme.MoonletIcons
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.theme.Space
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive

/*
 * 브리핑 기사 상세(집주인 지시 LEADER-987 ②, 설계 AR-52 5절, 화면 UX-273 안 A — UP-287).
 * 해외 기사(번역 있음)는 원문 페이지를 열어 글 자리에 저장된 AI 번역을 끼운다(LEADER-1101, UX-321 — ArticleInject.kt). 덜 들어가거나 동의 창이
 * 덮으면 읽기 화면(서버가 다시 만든 번역본)으로 바꾼다. 앱 바 둘째 줄이 지금 모습을, ⋮이 다른 모습을 보인다([ArticleLook]).
 * ←(뒤로 가기)는 페이지 안 링크·노바 링크로 옮겨 갔으면 이전 페이지로, 그다음이 화면 닫기다. 폰에서 시트가 열려 있으면 시트부터 접는다(UX-273).
 * 폰: 앱 바(← 도메인 · 공유 · ⋮) + 앱 바 아래 전부 웹뷰 + 바닥에 뜬 알약 "✦ 노바와 이 기사 이야기하기"와 그 위 추천 질문 칩.
 *     알약·칩을 누르면 노바 바텀시트가 반 높이로, 끌면 앱 바 바로 아래까지, 아래로 끌거나 [⌄]·뒤로 가기로 접는다. 접어도 대화는 남는다.
 * 넓은 화면(840dp 이상): 왼쪽 웹뷰 · 오른쪽 노바 패널 360dp(접기·알약 없음, 추천 칩은 줄 바꿈).
 * 데스크톱(시스템 웹뷰, LEADER-1101 · UX-321 2절): 왼쪽 기사 · 오른쪽 노바(폭·접힘을 기기에 기억 — ArticleLayout.kt). 좁으면 [노바]가 기사 자리를 바꾼다.
 * 웹: 번역 읽기 화면만 앱 안. 웹뷰가 없으면 원문은 브라우저로 열고 앱은 노바 패널만(머리 카드 + 추천 칩 + 대화).
 * 노바 대화 대상은 `news.article:<기사>:u<사람>` — 같은 기사를 다시 열면 그 대화를 이어 간다(서버가 이어 갈 대화 번호를 준다).
 */

/** 기사 상세 route(서버 ui/screens/news.py ARTICLE_ROUTE). */
internal const val NEWS_ARTICLE_ROUTE = "news/article"

/** 노바 대화 속 링크를 앱 안 기사 화면(u)으로 여나: 브리핑 메뉴 스택의 http·https 링크만(LEADER-1101, 결정 UP-339). 그리핀·tf 대화는 브라우저. */
internal fun opensInApp(menu: String, url: String, web: Boolean): Boolean = web && menu == "news" && webHost(url) != null

/**
 * 브리핑 메뉴 스택에 등록하는 앱 화면(#582). 피드·저장한 기사는 SDUI 그대로다.
 * 대화 화면(chat/new·chat/session·이전 대화 목록)도 그리핀·tf 스택과 같은 앱 화면으로 연다 — 브리핑 홈 앱 바 [노바](렌더러 34, ③ PR-5)가
 * 이 스택에 `chat/new?scope=nova&target=news`를 쌓고, 뒤로 가면 브리핑으로 돌아온다. 브리핑 route는 [chatNative]가 null이라 그대로 SDUI다.
 */
internal val NewsScreens = NativeScreens { route, params -> if (route == NEWS_ARTICLE_ROUTE) ArticleKind("u" !in params) else chatNative(route, params) }

/** [article]이 거짓이면 노바 대화 속 링크(u)로 연 페이지 — 대화가 왼쪽에 있으니 왼쪽 칸을 접지 않는다. */
private class ArticleKind(private val article: Boolean) : NativeKind {
    override fun create(host: NativeHost): NativeScreen = ArticleScreen(host)
    override val ownsFold: Boolean get() = article && platformArticleWeb?.let { it.onTop && !it.readerOnly } == true
}

/** 서버가 주는 기사 상세 값(액션 article의 결과 명령 article). */
internal class ArticleInfo(
    /** 이슈 번호. 노바 대화 속 링크(u)로 연 페이지는 null. */
    val id: Int?,
    val domain: String,
    val title: String,
    /** 해외 기사의 원제. 국내 기사는 null. */
    val originalTitle: String?,
    /** 처음 여는 주소 — 해외 기사 번역본이 있으면 서버 번역 읽기 화면(LEADER-1033), 아니면 원문. */
    val url: String,
    val source: String?,
    val summary: String?,
    val questions: List<String>,
    /** 노바 대화를 열 수 있나(노바 대화 길이 그리핀 권한이라 지금은 집주인만, 설계 1절). */
    val nova: Boolean,
    val target: String?,
    /** 이어 갈 대화 번호(이 기사로 나눈 노바 대화가 있으면). */
    val session: Int?,
    /** 번역본을 보일 때의 원문 주소(⋮ "원문 보기"). 국내 기사·번역본이 없는 기사·옛 서버는 null. */
    val originalUrl: String? = null,
    /** 원문 페이지 자리에 끼울 번역 짝(렌더러 40, LEADER-1101). 짝이 생기기 전에 번역한 기사는 비어 있어 읽기 화면으로 나온다. */
    val pairs: List<KoPair> = emptyList(),
)

/** 해외 기사의 세 모습(UX-321 3절): 원문 자리 번역 · 읽기 화면(서버가 다시 만든 번역본) · 원문. 번역이 없는 기사는 늘 [Original]. */
internal enum class ArticleLook { Inject, Reader, Original }

/** 서버가 주는 상대 주소(`/api/…` 번역 읽기 화면)는 [base](공개 서버 주소)로 푼다 — 웹뷰·브라우저가 그대로 연다. */
internal fun parseArticle(effects: List<JsonObject>, base: String = ""): ArticleInfo? {
    val a = effects.firstOrNull { it.type == "article" } ?: return null
    return ArticleInfo(
        id = a.int("id"),
        domain = a.str("domain").orEmpty(),
        title = a.str("title").orEmpty(),
        originalTitle = a.str("original_title"),
        url = a.str("url")?.let { resolveUrl(base, it) } ?: return null,
        originalUrl = a.str("original_url")?.takeIf { it.isNotBlank() },
        source = a.str("source"),
        summary = a.str("summary"),
        questions = (a["questions"] as? JsonArray)?.mapNotNull { it.text }?.filter { it.isNotBlank() }.orEmpty(),
        nova = a.bool("nova") == true,
        target = a.str("target"),
        session = a.int("session"),
        pairs = parsePairs(a["segments"] as? JsonArray),
    )
}

/** 노바 시트 높이(UX-273 1절): 접힘(알약) · 반(화면 절반) · 전체(앱 바 바로 아래). */
internal enum class SheetLevel { Folded, Half, Full }

/** 아래로 끌어 손을 뗄 때 이보다 빠르면(dp/s) 한 단계 접는다 — 위로 빠르면 한 단계 올린다. */
private const val FLING_DP = 600f

/** 시트를 끌다 놓은 자리 [top](시트 위 끝 px)과 속도로 갈 높이: 빠르면 그 방향 한 단계, 아니면 가장 가까운 단계. */
internal fun settleLevel(top: Float, velocity: Float, halfTop: Float, fullTop: Float, foldTop: Float, flingPx: Float, from: SheetLevel): SheetLevel {
    if (velocity > flingPx) return if (from == SheetLevel.Full && top < halfTop) SheetLevel.Half else SheetLevel.Folded
    if (velocity < -flingPx) return SheetLevel.Full
    val spots = listOf(SheetLevel.Full to fullTop, SheetLevel.Half to halfTop, SheetLevel.Folded to foldTop)
    return spots.minBy { kotlin.math.abs(it.second - top) }.first
}

/** 알약 글(UX-273 1절): 대화가 없으면 "노바와 이 기사 이야기하기", 있으면 "노바 대화 이어 가기 · N"(N = 주고받은 질문 수). */
internal fun pillLabel(asked: Int): String = if (asked <= 0) "✦ 노바와 이 기사 이야기하기" else "✦ 노바 대화 이어 가기 · $asked"

/**
 * 기사 상세 화면 상태(화면 스택과 떼어 두어 시험에서 그대로 그린다). 대화는 [chat](열린 대화) 또는 [draft](첫 메시지 전 새 대화) 하나.
 * 시트를 접어도 이 상태는 화면 스택의 이 화면에 붙어 남는다 — 다시 펴면 같은 대화.
 */
internal open class ArticleState {
    var info by mutableStateOf<ArticleInfo?>(null)
    var error by mutableStateOf<String?>(null)
    var level by mutableStateOf(SheetLevel.Folded)
    /** 사람이 기사를 아래로 스크롤해 추천 칩을 숨겼나(위로 올리면 다시 보인다). */
    var chipsHidden by mutableStateOf(false)
    var chat by mutableStateOf<ChatSession?>(null)
    var draft by mutableStateOf<ChatNewState?>(null)
    /** ⋮에서 사람이 고른 모습 — 저절로 바꾸지 않는다(UX-321 3절). */
    var chosen by mutableStateOf<ArticleLook?>(null)
    /** 번역이 다 들어가지 않아 저절로 읽기 화면이 되었나. */
    var fellBack by mutableStateOf(false)
    /** 지금 웹뷰 한 장(모습·주소가 바뀌면 새로). */
    var page by mutableStateOf<ArticlePage?>(null)
        private set
    private var pageKey: Any? = null

    /** 지금 모습. [injects] = 이 기기가 번역을 끼울 수 있나. */
    fun look(a: ArticleInfo, injects: Boolean): ArticleLook = when {
        a.originalUrl == null -> ArticleLook.Original
        chosen != null -> chosen!!
        fellBack || !injects || a.pairs.isEmpty() -> ArticleLook.Reader
        else -> ArticleLook.Inject
    }

    fun choose(look: ArticleLook) {
        chosen = look
        fellBack = false
    }

    /** [look]의 웹뷰 상태 — 모습이나 주소가 그대로면 같은 것을 준다. */
    fun pageFor(a: ArticleInfo, look: ArticleLook, dark: Boolean): ArticlePage {
        val url = lookUrl(a, look).let { if (look == ArticleLook.Reader) withTheme(it, dark) else it }
        val key = look to url
        page?.let { if (pageKey == key) return it }
        pageKey = key
        return ArticlePage(url, if (look == ArticleLook.Inject) a.pairs else emptyList()).also { page = it }
    }

    /** 잰 값이 실패일 때: 아직 안 읽었으면 읽기 화면으로 바꾸고 거짓, 이미 읽고 있으면 그대로 두고 참(스낵바로 알린다). */
    fun judge(page: ArticlePage, look: ArticleLook): Boolean {
        val r = page.report ?: return false
        if (look != ArticleLook.Inject || chosen != null || !r.failed || page.depth > 0) return false
        if (page.scrolled) return true
        fellBack = true
        return false
    }

    /** 노바 대화 속 웹 링크를 같은 웹뷰에서 연다(폰은 시트를 접고). 웹뷰가 없거나 웹 주소가 아니면 거짓(브라우저로). */
    fun openLink(url: String): Boolean {
        if (page?.open(url) != true) return false
        level = SheetLevel.Folded
        novaCover = false
        return true
    }

    /** 데스크톱 좁은 창: 노바가 기사 자리를 덮고 있나(기사와 나란히 들 자리가 없을 때 [노바]). */
    var novaCover by mutableStateOf(false)

    /** 앱 바 ⋮ 시트가 열려 있나. */
    var menuOpen by mutableStateOf(false)

    /** 주고받은 질문 수 — 대화의 내 말 줄 + 아직 서버 줄이 안 온 보낸 말풍선. */
    open val asked: Int
        get() {
            val c = chat ?: return if (draft?.sent != null) 1 else 0
            return (c.view?.items?.count { it.type == "user" } ?: 0) + c.pending.size
        }

    /** 추천 칩을 보일까: 질문이 있고 · 대화가 없고 · 시트가 접혀 있고 · 아래로 스크롤해 숨기지 않았을 때. */
    val chipsShown: Boolean
        get() = info?.questions?.isNotEmpty() == true && asked == 0 && level == SheetLevel.Folded && !chipsHidden

    fun scrolled(dy: Float) {
        if (dy > SCROLL_SLOP) chipsHidden = true else if (dy < -SCROLL_SLOP) chipsHidden = false
    }

    /** 추천 질문 하나를 보낸다(시트를 반 높이로 연다). */
    open fun ask(question: String) {
        level = SheetLevel.Half
    }
}

/** 이보다 작은 스크롤 흔들림(px)은 칩을 숨기거나 보이지 않는다. */
private const val SCROLL_SLOP = 4f

private class ArticleScreen(private val host: NativeHost) : NativeScreen, ArticleState() {
    private var browserOpened = false

    fun load() {
        host.scope.launch {
            try {
                val got = parseArticle(host.core.ui.action(NEWS_ARTICLE_ROUTE, host.link, "article", JsonObject(emptyMap()), emptyMap()).effects,
                    host.core.apiBaseUrl)
                if (got == null) {
                    error = "기사를 열지 못했어요"
                    return@launch
                }
                info = got
                error = null
                if (got.nova && got.target != null && chat == null && draft == null) {
                    got.session?.let(::open) ?: run { draft = newDraft(got.target) }
                }
            } catch (e: CancellationException) {
                throw e
            } catch (e: ApiException) {
                host.apiError(e)
                error = e.message
            }
        }
    }

    /** 첫 메시지 전 새 대화 — 그리핀 새 대화 부품을 소속(노바 · 이 기사 대상)을 실어 그대로 쓴다. 세션이 열리면 [open]으로 바꾼다. */
    private fun newDraft(target: String): ChatNewState {
        val params = mapOf("scope" to "nova", "target" to target)
        lateinit var state: ChatNewState
        state = ChatNewState(
            host.core.chat, params, host.scope,
            action = { name, args, form -> host.core.ui.action(CHAT_NEW_ROUTE, state.params, name, args, form).effects },
            run = { commands ->
                // 세션이 열리면 서버(또는 앱 상태)가 [뒤로 · 그 대화 열기]를 준다 — 화면을 옮기지 않고 시트 안에서 대화로 바꾼다
                val sid = commands.firstOrNull { it.type == "navigate" && it.str("route")?.let(::chatRoute) == CHAT_SESSION_ROUTE }
                    ?.obj("params")?.let { (it["s"] ?: it["id"])?.text?.toIntOrNull() }
                if (sid != null) open(sid, handoff = state)
                host.run(commands.filter { it.type == "toast" })
            },
            onError = host::apiError,
            store = host.core.griffinData,
            work = host.work,
            cache = host.core.chatCache.handle(host.core.chat.space),
        )
        return state
    }

    private fun open(sid: Int, handoff: ChatNewState? = null) {
        val s = ChatSession(host.core.chat, sid, host.scope, host::apiError, host.core.chatCache.handle(host.core.chat.space), work = host.work,
            connection = host.core.realtime.state)
        handoff?.handoff()?.let(s::seed)
        chat = s
        draft = null
        // 접힌 채로도 알약 글(이어 가기 · N)을 알게 한 번 받는다
        host.scope.launch {
            try {
                s.load()
            } catch (e: CancellationException) {
                throw e
            } catch (e: ApiException) {
                host.apiError(e)
            }
        }
    }

    override fun ask(question: String) {
        super.ask(question)
        val d = draft ?: return
        host.work.launch {
            if (d.data == null) d.load()
            d.text = androidx.compose.ui.text.input.TextFieldValue(question)
            d.send()
        }
    }

    @Composable
    override fun Content(chrome: NativeChrome) {
        LaunchedEffect(Unit) { if (info == null) load() }
        val uri = LocalUriHandler.current
        val a = info
        val web = platformArticleWeb?.takeIf { a == null || it.opens(a) }
        // 웹뷰가 없는 기기(데스크톱에서 못 만듦, 웹은 번역이 없는 기사)는 원문을 브라우저로 한 번 연다 — 앱은 노바 패널(UX-273 2절)
        LaunchedEffect(a?.url, web) {
            if (a != null && web == null && !browserOpened) {
                browserOpened = true
                uri.openBrowsable(a.url)
            }
        }
        val chat = chat
        val draft = draft
        ArticleFrame(
            state = this,
            web = web,
            onBack = chrome.onBack,
            onClose = chrome.onClose,
            onFold = chrome.onFold,
            openOriginal = { uri.openBrowsable(it) },
            conversation = { header -> Conversation(chat, draft, header) },
        )
    }

    /** 시트·패널 안 대화: 열린 대화면 그리핀 대화 화면, 아니면 새 대화 입력창. 머리 줄은 시트가 그린다. */
    @Composable
    private fun Conversation(chat: ChatSession?, draft: ChatNewState?, header: @Composable () -> Unit) {
        val uri = LocalUriHandler.current
        val base = host.core.route.base.value
        // 웹 링크는 기사 자리의 같은 웹뷰에서(UP-339), 서버 파일·메일·웹뷰가 없는 기기는 브라우저로
        val browse: (String) -> Unit = { url ->
            if (!openLink(url)) uri.openBrowsable(resolveBrowserUrl(host.core.apiBaseUrl, host.core.route.current, url))
        }
        when {
            chat != null -> ChatSessionScreen(
                session = chat, invalidations = host.core.ui.invalidations, listState = remember(chat) { androidx.compose.foundation.lazy.LazyListState() },
                baseUrl = base, onBack = null, onOpen = host::push, onOpenUrl = browse, onLeave = { this.chat = null }, header = header,
            )
            draft != null -> ChatNewScreen(
                state = draft, invalidations = host.core.ui.invalidations, listState = remember(draft) { androidx.compose.foundation.lazy.LazyListState() },
                onBack = null, onOpenLink = browse, header = header,
            )
        }
    }
}

/**
 * 기사 상세 틀(화면 상태 [state]만으로 그린다 — 시험은 가짜 [web]·[conversation]으로 같은 틀을 그린다).
 * [conversation]은 시트·패널 안 대화를 그린다. 받은 [header]를 그 화면 머리 줄 자리에 넘긴다(빈 것 — 머리는 시트가 그린다).
 */
@Composable
internal fun ArticleFrame(
    state: ArticleState,
    web: ArticleWeb?,
    onBack: (() -> Unit)?,
    onClose: (() -> Unit)?,
    openOriginal: (String) -> Unit,
    conversation: @Composable (header: @Composable () -> Unit) -> Unit,
    sharer: Sharer? = rememberSharer(),
    onFold: (() -> Unit)? = null,
) {
    val a = state.info
    // 데스크톱(웹뷰가 늘 위): 기사 + 노바 칸, 좁으면 [노바]가 기사 자리를 바꾼다(UX-321 2절)
    val desk = LocalArticleLayout.current?.takeIf { web?.onTop == true }
    // 웹(읽기 화면만)은 피드를 저절로 접지 않으니 제 칸 안에서만 나란히 들 자리를 본다
    val wholeArea = LocalArticleArea.current
    var size by remember { mutableStateOf<androidx.compose.ui.unit.DpSize?>(null) }
    val area = if (web?.readerOnly == true) size?.width ?: 0.dp else wholeArea
    if (desk != null && a != null) LaunchedEffect(desk, a.nova) { desk.novaAllowed = a.nova }
    val novaSide = if (desk != null && a?.nova == true) size?.width?.let { desk.sideNova(it) } else null
    if (novaSide != null) LaunchedEffect(Unit) { state.novaCover = false }
    val covered = desk != null && a?.nova == true && novaSide == null && state.novaCover
    val snackbar = LocalSnackbar.current?.host ?: remember { SnackbarHostState() }
    @Suppress("DEPRECATION")
    val clipboard = LocalClipboardManager.current
    val scope = rememberCoroutineScope()
    // 기사 상세는 탭 바를 치운다(대화 화면과 같다) — 시트 안 대화가 다시 켜지 않게 시트 안에서는 이 칸을 비운다
    LocalChromeVisibility.current?.let { chrome ->
        DisposableEffect(chrome) {
            chrome.chatScreen = true
            onDispose { chrome.chatScreen = false }
        }
    }
    val share: (ArticleInfo) -> Unit = { info ->
        // 번역본 주소는 그 사람 전용 서명이 붙어 있어 나누지 않는다 — 원문 주소를 나눈다
        val link = info.originalUrl ?: info.url
        sharer?.share(link, info.title) ?: run {
            clipboard.setText(AnnotatedString(link))
            copyNotice(SHARE_COPIED)?.let { m -> scope.launch { snackbar.showSnackbar(m, withDismissAction = true) } }
        }
    }
    val look = a?.let { state.look(it, web?.injects == true) }
    val page = if (a != null && web != null) state.pageFor(a, look!!, MoonletTheme.colors.isDark) else null
    val away = (page?.depth ?: 0) > 0
    if (page != null && look != null) {
        LaunchedEffect(page) { page.run() }
        // 번역이 덜 들어갔거나 동의 창이 덮으면 읽기 화면으로 — 이미 읽고 있으면 바꾸지 않고 알린다(UX-321 3절 흐름 4·5)
        var told by remember(page) { mutableStateOf(false) }
        LaunchedEffect(page, page.report) {
            if (state.judge(page, look) && !told) {
                told = true
                scope.launch {
                    if (snackbar.showSnackbar("번역이 다 들어가지 않았어요", actionLabel = "읽기 화면", withDismissAction = true, duration = SnackbarDuration.Long) == SnackbarResult.ActionPerformed)
                        state.choose(ArticleLook.Reader)
                }
            }
        }
        // 페이지를 못 열면(403·인터넷 끊김) 읽기 화면이 있으면 그리로
        LaunchedEffect(page, page.failed) {
            if (page.failed && page.depth == 0 && a.originalUrl != null && look != ArticleLook.Reader) {
                state.chosen = null
                state.fellBack = true
            }
        }
        // 페이지 안에서 옮겨 갔으면 뒤로 가기는 먼저 이전 페이지로
        NavigationBackHandler(
            state = rememberNavigationEventState(NavigationEventInfo.None),
            isBackEnabled = away || covered,
            onBackCompleted = { if (away) page.back() else state.novaCover = false },
        )
    }
    ScreenScaffold(
        title = if (away && page != null) webHost(page.url) ?: a?.domain.orEmpty() else a?.domain.orEmpty(),
        subtitle = if (a == null || away || web == null) null else lookLabel(a, look),
        // 데스크톱은 웹뷰 위에 로딩을 겹칠 수 없어 머리 줄에 보인다
        loading = (a == null && state.error == null) || (desk != null && page?.ready == false && !page.failed),
        error = state.error,
        // ← 순서(UX-321 2절): 옮겨 간 페이지 → 기사 자리를 덮은 노바 → 지금 화면의 뒤로(접힌 피드 펴기 · 닫기)
        onBack = if (away && page != null) ({ page.back() }) else if (covered) ({ state.novaCover = false }) else onBack,
        leading = onFold?.let { fold -> { IconButton(onClick = fold) { Icon(MoonletIcons.PanelClose, contentDescription = "왼쪽 칸 접기") } } },
        actions = {
            if (a?.nova == true && desk != null) {
                // 폰 틀에서는 앱 바가 이 버튼을 그린다 — 앞 폭의 값을 붙들지 않게 지금 폭을 여기서 읽는다
                val side = size?.width?.let { desk.sideNova(it) } != null
                IconButton(
                    onClick = {
                        when {
                            side -> desk.toggleNova(shown = true)
                            desk.novaFits(area) -> desk.toggleNova(shown = false) // 펴면 모자란 만큼 피드가 저절로 접힌다
                            else -> state.novaCover = !state.novaCover
                        }
                    },
                    modifier = Modifier.testTag("article-nova"),
                ) { Image(NovaGlyph, contentDescription = if (side || state.novaCover) "노바 칸 접기" else "노바 칸 펴기", modifier = Modifier.size(24.dp)) }
            }
            // [공유][⋮] — 브라우저로 열기·원문 보기는 ⋮ 시트로(UX-298 그림 3)
            if (a != null) {
                IconButton(onClick = { share(a) }, modifier = Modifier.testTag("article-share")) {
                    Icon(MoonletIcons.Share, contentDescription = "공유")
                }
                IconButton(onClick = { state.menuOpen = true }, modifier = Modifier.testTag("article-more")) {
                    Icon(MoonletIcons.MoreVert, contentDescription = "메뉴")
                }
            }
            onClose?.let { IconButton(onClick = it) { Icon(MoonletIcons.Close, contentDescription = "닫기") } }
        },
    ) {
        if (a == null) return@ScreenScaffold
        if (state.menuOpen) ArticleMenu(state, a, web, openOriginal)
        // 크기는 배치 뒤에 받아 그린다 — BoxWithConstraints처럼 재는 중에 안을 구성하면, 시트 안 대화 목록이 재는 중에 맨 아래로 붙으려다 깨진다
        val density = LocalDensity.current
        Box(Modifier.fillMaxSize().bleed(ScreenSide).onSizeChanged { px -> size = with(density) { androidx.compose.ui.unit.DpSize(px.width.toDp(), px.height.toDp()) } }) {
            val box = size ?: return@Box
            val top = LocalTopBarInset.current()
            when {
                web == null || page == null -> NovaPanel(state, a, Modifier.fillMaxSize().padding(top = top), head = true, openOriginal = openOriginal, conversation = conversation)
                desk != null -> DeskArticle(state, a, web, page, desk, novaSide, covered, box.width, openOriginal, conversation)
                // 웹뷰가 늘 위인 기기는 알약·시트가 가려지므로 폰 배치를 쓰지 않는다
                web.onTop ->WebArea(state, web, page, openOriginal, Modifier.fillMaxSize().padding(top = top))
                box.width >= TWO_PANE_MIN && a.nova -> Row(Modifier.fillMaxSize().padding(top = top)) {
                    WebArea(state, web, page, openOriginal, Modifier.weight(1f).fillMaxHeight())
                    NovaPanel(state, a, Modifier.width(NOVA_PANEL).fillMaxHeight().border(0.5.dp, MoonletTheme.colors.line),
                        head = false, openOriginal = openOriginal, conversation = conversation)
                }
                else -> PhoneArticle(state, a, web, page, openOriginal, top, box.height, conversation)
            }
        }
    }
}

/** 이 웹뷰로 이 기사를 앱 안에서 여나 — 읽기 화면만 되는 웹은 번역이 있는 해외 기사만. */
internal fun ArticleWeb.opens(a: ArticleInfo): Boolean = !readerOnly || a.originalUrl != null

/** 앱 바 둘째 줄(UX-321 3절). 번역이 없는 기사는 없다. */
internal fun lookLabel(a: ArticleInfo, look: ArticleLook?): String? = when {
    a.originalUrl == null -> null
    look == ArticleLook.Inject -> "AI 번역" // 어느 에이전트가 번역했는지 기사마다 남지 않는다(UX-322, DV-2021)
    look == ArticleLook.Reader -> "AI 번역 · 읽기 화면"
    else -> "원문 (영어)"
}

/** 웹뷰 자리: 글이 준비될 때까지 로딩, 못 열면 오류 화면(UX-321 3절 흐름 1·7). */
@Composable
private fun WebArea(state: ArticleState, web: ArticleWeb, page: ArticlePage, openOriginal: (String) -> Unit, modifier: Modifier, hidden: Boolean = false) {
    val c = MoonletTheme.colors
    // 웹뷰가 늘 위인 기기: 위에 뜨는 것(시트·대화 상자·메뉴)이 있거나 칸이 움직이는 동안 1dp로 비킨다 — 다시 열지 않아 읽던 자리가 남는다.
    // 스낵바는 그 높이만큼만 아래를 줄인다(UX-321 5절)
    val aside = web.onTop && (hidden || WebCover.covered || LocalPaneMoving.current || page.failed)
    val snack = if (web.onTop) LocalSnackbar.current?.shownHeight ?: 0.dp else 0.dp
    SideEffect { page.aside = aside }
    Box(modifier.background(c.bg)) {
        // 모습·주소가 바뀌면 웹뷰를 새로 연다
        key(page) {
            web.Content(page, state::scrolled, openOriginal,
                (if (aside) Modifier.size(1.dp) else Modifier.fillMaxSize().padding(bottom = snack)).testTag("article-web"))
        }
        if (web.onTop && !page.failed) return@Box
        if (page.failed) Box(Modifier.fillMaxSize().background(c.bg).testTag("article-failed"), contentAlignment = Alignment.Center) {
            EmptyState("기사를 열지 못했어요", error = true) {
                Row(horizontalArrangement = Arrangement.spacedBy(Space.SM)) {
                    MoonletButton("다시 열기", { page.reload() }, variant = ButtonVariant.TONAL)
                    MoonletButton("브라우저로 열기", { openOriginal(page.url) }, variant = ButtonVariant.TONAL, icon = MoonletIcons.OpenInNew)
                }
            }
        } else if (!page.ready) Box(Modifier.fillMaxSize().background(c.bg).testTag("article-loading"), contentAlignment = Alignment.Center) {
            CircularProgressIndicator()
        }
    }
}

/**
 * 데스크톱 기사(UX-321 2절, 결정 UP-338 A): 왼쪽 기사 · 오른쪽 노바([novaSide], 경계를 끌어 폭을 바꾼다). 나란히 들 자리가 없으면
 * [covered]일 때 노바가 기사 자리를 통째로 덮는다 — 웹뷰는 1dp로 남아 있어 돌아오면 읽던 자리 그대로다.
 */
@Composable
private fun DeskArticle(
    state: ArticleState,
    a: ArticleInfo,
    web: ArticleWeb,
    page: ArticlePage,
    layout: ArticleLayout,
    novaSide: Dp?,
    covered: Boolean,
    room: Dp,
    openOriginal: (String) -> Unit,
    conversation: @Composable (header: @Composable () -> Unit) -> Unit,
) {
    var dragging by remember { mutableStateOf(false) }
    // 좁은 창(폰 틀)은 앱 바가 본문 위에 떠 있어 그 높이만큼 내린다
    Row(Modifier.fillMaxSize().padding(top = if (LocalTopBar.current == null) Space.SM else LocalTopBarInset.current())) {
        Box(Modifier.weight(1f).fillMaxHeight()) {
            WebArea(state, web, page, openOriginal, Modifier.fillMaxSize(), hidden = covered || dragging)
            if (covered) NovaPanel(state, a, Modifier.fillMaxSize().background(MoonletTheme.colors.bg), head = false, openOriginal = openOriginal, conversation = conversation)
        }
        if (novaSide != null) Box(Modifier.width(novaSide).fillMaxHeight()) {
            NovaPanel(state, a, Modifier.fillMaxSize().border(0.5.dp, MoonletTheme.colors.line), head = false, openOriginal = openOriginal, conversation = conversation)
            // 폭 손잡이는 노바 칸 안쪽 — 웹뷰 위에서는 마우스를 못 받는다
            val start by rememberUpdatedState(novaSide)
            Box(Modifier.width(NOVA_HANDLE).fillMaxHeight().pointerHoverIcon(resizeHorizontalCursor)
                .pointerInput(layout, room) {
                    awaitEachGesture {
                        val down = awaitFirstDown()
                        var w = start
                        dragging = true
                        drag(down.id) { change ->
                            w -= change.positionChange().x.toDp()
                            layout.resizeNova(w, room)
                            change.consume()
                        }
                        dragging = false
                        layout.resized()
                    }
                }
                .semantics { contentDescription = "노바 칸 폭 조절" })
        }
    }
}

/** 노바 칸 폭 손잡이(칸 왼쪽 안쪽)의 폭. */
private val NOVA_HANDLE = 8.dp

/** 넓은 화면·데스크톱 노바 패널 폭(UX-273 2절). */
internal val NOVA_PANEL = 360.dp

/** 알약 높이 = 떠 있는 버튼 높이(56dp, UX-273 1절). */
private val PILL = FloatingHeight

/** 추천 칩 줄 높이(칩 36dp가 든 48dp 누르는 칸). */
private val CHIP_ROW = 48.dp

@Composable
private fun PhoneArticle(
    state: ArticleState,
    a: ArticleInfo,
    web: ArticleWeb,
    page: ArticlePage,
    openOriginal: (String) -> Unit,
    top: Dp,
    height: Dp,
    conversation: @Composable (header: @Composable () -> Unit) -> Unit,
) {
    val c = MoonletTheme.colors
    val density = LocalDensity.current
    val bottom = safeBottom
    Box(Modifier.fillMaxSize()) {
        WebArea(state, web, page, openOriginal, Modifier.fillMaxSize().padding(top = top))
        if (!a.nova) return@Box
        val folded = state.level == SheetLevel.Folded
        val pillBottom = Space.LG + bottom
        if (folded) {
            // 칩·알약 뒤 바탕 fade(DS BottomFade) — 칩이 보이면 칩 줄 위까지, 숨으면 알약 위까지
            val stackTop = pillBottom + PILL + if (state.chipsShown) Space.SM + CHIP_ROW else 0.dp
            BottomFade(c.bg, 0.dp, stackTop)
            AnimatedVisibility(state.chipsShown, Modifier.align(Alignment.BottomStart).padding(bottom = pillBottom + PILL + Space.SM - (CHIP_ROW - 36.dp) / 2),
                enter = fadeIn(), exit = fadeOut()) {
                Row(Modifier.horizontalScroll(rememberScrollState()).padding(horizontal = Inset.PAGE).testTag("article-chips"),
                    horizontalArrangement = Arrangement.spacedBy(Space.SM)) {
                    a.questions.forEach { q -> MoonletChip(false, { state.ask(q) }, q) }
                }
            }
            Pill(pillLabel(state.asked), Modifier.align(Alignment.BottomCenter).padding(horizontal = Space.LG).padding(bottom = pillBottom)) {
                state.level = SheetLevel.Half
            }
        }
        // 시트: 위 끝 자리(px)를 움직여 반·전체·접힘 사이를 오간다. 웹뷰는 어둡게 덮지 않는다(UX-273 1절)
        val total = with(density) { height.toPx() }
        val fullTop = with(density) { top.toPx() }
        val halfTop = total / 2f
        val target = when (state.level) {
            SheetLevel.Full -> fullTop
            SheetLevel.Half -> halfTop
            SheetLevel.Folded -> total
        }
        val offset = remember { Animatable(total) }
        // 시트 높이는 움직이는 동안 바꾸지 않는다 — 올라갈 때는 먼저 늘리고, 내려갈 때는 다 내려간 뒤 줄인다(움직임마다 대화 목록을 다시 재지 않게).
        // 시트 아래쪽이 잠깐 화면 밖에 있다가 함께 올라온다
        var heightTop by remember { mutableStateOf(total) }
        LaunchedEffect(target) {
            if (target < heightTop) heightTop = target
            offset.animateTo(target)
            heightTop = target
        }
        val sheetTop = offset.value
        val snap = rememberCoroutineScope()
        if (sheetTop < total - 1f || !folded) {
            val drag = rememberDraggableState { dy ->
                heightTop = fullTop // 끄는 동안은 전체 높이로(손을 떼고 자리 잡으면 맞춘다)
                snap.launch { offset.snapTo((offset.value + dy).coerceIn(fullTop, total)) }
            }
            val fling = with(density) { FLING_DP.dp.toPx() }
            Column(
                Modifier.offset { IntOffset(0, offset.value.toInt()) }.fillMaxWidth().height(with(density) { (total - heightTop).coerceAtLeast(0f).toDp() })
                    .shadow(8.dp, SHEET_SHAPE).clip(SHEET_SHAPE).background(c.bg).testTag("article-sheet")
                    // 입력창을 누르면 전체 높이로(UX-273 1절)
                    .onFocusChanged { if (it.hasFocus && state.level == SheetLevel.Half) state.level = SheetLevel.Full },
            ) {
                Column(Modifier.fillMaxWidth().draggable(drag, Orientation.Vertical, onDragStopped = { v ->
                    val next = settleLevel(offset.value, v, halfTop, fullTop, total, fling, state.level)
                    if (next == state.level) {
                        offset.animateTo(target)
                        heightTop = target
                    } else state.level = next
                }).testTag("article-sheet-head")) {
                    Box(Modifier.fillMaxWidth().padding(top = Space.SM), contentAlignment = Alignment.Center) {
                        Box(Modifier.size(36.dp, 4.dp).clip(CircleShape).background(c.line))
                    }
                    SheetHead(a) { state.level = SheetLevel.Folded }
                }
                Box(Modifier.fillMaxWidth().weight(1f)) { Embedded { conversation {} } }
            }
        }
        // 시트가 열려 있으면 뒤로 가기는 먼저 접는다(UX-273 1절)
        NavigationBackHandler(
            state = rememberNavigationEventState(NavigationEventInfo.None),
            isBackEnabled = !folded,
            onBackCompleted = { state.level = SheetLevel.Folded },
        )
    }
}

private val SHEET_SHAPE = RoundedCornerShape(topStart = 16.dp, topEnd = 16.dp)

/** 시트 머리: 한국어 제목(15sp 굵게) · 해외 기사만 "원제: …"(12sp 보조 글자) · [⌄ 접기](36dp). 넓은 화면 패널은 접기 없이([onFold] null). */
@Composable
private fun SheetHead(a: ArticleInfo, onFold: (() -> Unit)?) {
    val c = MoonletTheme.colors
    Row(Modifier.fillMaxWidth().padding(start = Inset.PAGE, end = Space.XS, top = Space.SM, bottom = Space.SM), verticalAlignment = Alignment.CenterVertically) {
        Column(Modifier.weight(1f)) {
            Text(a.title, color = c.text, fontSize = 15.sp, fontWeight = FontWeight.Bold, maxLines = 2, overflow = TextOverflow.Ellipsis,
                modifier = Modifier.testTag("article-sheet-title"))
            a.originalTitle?.let {
                Text("원제: $it", color = c.textMuted, fontSize = 12.sp, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.testTag("article-original"))
            }
        }
        if (onFold != null) IconButton(onClick = onFold, modifier = Modifier.size(36.dp).testTag("article-fold")) {
            Icon(MoonletIcons.ExpandMore, contentDescription = "접기")
        }
    }
}

/** 떠 있는 알약(56dp, 둥근 끝, 먹색 반전 — 고른 칩과 같은 색). */
@Composable
private fun Pill(label: String, modifier: Modifier, onClick: () -> Unit) {
    val c = MoonletTheme.colors
    Box(modifier.fillMaxWidth().height(PILL).shadow(4.dp, CircleShape).clip(CircleShape).background(c.text).clickable(onClick = onClick).testTag("article-pill"),
        contentAlignment = Alignment.Center) {
        Text(label, color = c.bg, style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.Bold, maxLines = 1)
    }
}

/**
 * 넓은 화면·데스크톱 노바 패널: (데스크톱·웹) 머리 카드 → 추천 칩(줄 바꿈, 대화 전만) → 대화. 접기·알약은 없다.
 * 노바를 못 여는 사람(집주인 아님)은 머리 카드만.
 */
@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun NovaPanel(
    state: ArticleState,
    a: ArticleInfo,
    modifier: Modifier,
    head: Boolean,
    openOriginal: (String) -> Unit,
    conversation: @Composable (header: @Composable () -> Unit) -> Unit,
) {
    val c = MoonletTheme.colors
    Column(modifier.testTag("article-panel")) {
        // 데스크톱·웹은 머리 카드(원문이 브라우저에 있어 앱에는 기사 요약을), 넓은 폰·태블릿은 웹뷰 옆이라 제목·원제만
        if (head) HeadCard(a, openOriginal) else SheetHead(a, onFold = null)
        if (a.nova && state.asked == 0 && a.questions.isNotEmpty()) {
            FlowRow(Modifier.padding(horizontal = Inset.PAGE, vertical = Space.SM).testTag("article-chips"),
                horizontalArrangement = Arrangement.spacedBy(Space.SM)) {
                a.questions.forEach { q -> MoonletChip(false, { state.ask(q) }, q) }
            }
        }
        if (a.nova) Box(Modifier.fillMaxWidth().weight(1f).background(c.bg)) { Embedded { conversation {} } }
    }
}

/** 그 모습이 여는 주소: 읽기 화면이면 [ArticleInfo.url](번역본), 아니면 원문(번역본이 없는 기사는 늘 url). */
internal fun lookUrl(a: ArticleInfo, look: ArticleLook): String = if (look == ArticleLook.Reader) a.url else a.originalUrl ?: a.url

/** 번역 읽기 화면은 앱 테마를 따른다(웹뷰는 기기 다크 설정을 늘 알지 못한다) — 서버가 theme=light|dark를 읽는다. */
internal fun withTheme(url: String, dark: Boolean): String = url + (if ('?' in url) "&" else "?") + "theme=" + if (dark) "dark" else "light"

/**
 * ⋮ 시트에서 고를 수 있는 모습(UX-321 3절 표, 위에서부터). 번역이 없는 기사·링크로 옮겨 간 페이지([away])는 비어 있다.
 * 끼울 짝이 없거나(옛 번역) 이 기기가 못 끼우면 [ArticleLook.Inject] 줄이 없다.
 */
internal fun menuLooks(a: ArticleInfo, look: ArticleLook, injects: Boolean, away: Boolean): List<ArticleLook> {
    if (a.originalUrl == null || away) return emptyList()
    val inject = ArticleLook.Inject.takeIf { injects && a.pairs.isNotEmpty() }
    return listOfNotNull(inject, ArticleLook.Reader, ArticleLook.Original).filter { it != look }
}

/**
 * 앱 바 ⋮ 시트(DS 바텀시트 + 목록 줄): 다른 모습([menuLooks]) · "브라우저로 열기"(지금 보는 쪽).
 * 웹뷰가 없는 기기: "원문 열기"(번역본이 있을 때, 브라우저로 원문) · "브라우저로 열기"(처음 연 주소).
 */
@Composable
private fun ArticleMenu(state: ArticleState, a: ArticleInfo, web: ArticleWeb?, openOriginal: (String) -> Unit) {
    val close = { state.menuOpen = false }
    val original = a.originalUrl
    val look = state.look(a, web?.injects == true)
    val page = state.page
    val away = (page?.depth ?: 0) > 0
    val now = if (away) page!!.url else if (web != null) lookUrl(a, look) else a.url
    BottomSheet(close) {
        SheetFrame(if (away) webHost(now) ?: a.domain else a.domain, close) {
            SheetCard {
                if (web != null && !web.readerOnly) menuLooks(a, look, web.injects, away).forEach { l ->
                    val pick = { state.choose(l) }
                    when (l) {
                        ArticleLook.Inject -> MenuRow("원문 페이지에서 번역 보기", "이 화면에서 번역을 넣은 원문으로 바꿔요", MoonletIcons.Language, "article-menu-inject", close, pick)
                        ArticleLook.Reader -> MenuRow("읽기 화면으로 보기", "이 화면에서 번역 글만 모아 보여요", MoonletIcons.Language, "article-menu-reader", close, pick)
                        ArticleLook.Original -> MenuRow("원문 보기 (영어)", "이 화면에서 원문으로 바꿔요", MoonletIcons.Language, "article-menu-original", close, pick)
                    }
                } else if (original != null) {
                    MenuRow("원문 열기", "브라우저로 원문을 열어요", MoonletIcons.Language, "article-menu-original", close) { openOriginal(original) }
                }
                MenuRow("브라우저로 열기", if (original != null && web != null) "지금 보는 쪽을 브라우저로" else "기기 브라우저로 열어요",
                    MoonletIcons.OpenInNew, "article-menu-browser", close) { openOriginal(now) }
            }
        }
    }
}

/** ⋮ 시트 한 줄: 앞 아이콘 · 제목 · 부제. 누르면 시트를 닫고 [onClick]. */
@Composable
private fun MenuRow(title: String, note: String, icon: ImageVector, tag: String, close: () -> Unit, onClick: () -> Unit) = ListRow(
    title, supporting = note, leading = { Icon(icon, contentDescription = null, tint = MoonletTheme.colors.text) },
    onClick = { close(); onClick() }, modifier = Modifier.testTag(tag),
)

/** 데스크톱·웹 머리 카드: 한국어 제목 · 원제(해외만) · 출처 · 요약 2~3줄 · [번역본 다시 열기](해외 번역본) 또는 [원문 다시 열기]. */
@Composable
private fun HeadCard(a: ArticleInfo, openOriginal: (String) -> Unit) {
    val c = MoonletTheme.colors
    MoonletCard(Modifier.fillMaxWidth().padding(horizontal = Inset.PAGE, vertical = Space.MD).testTag("article-head"), variant = CardVariant.OUTLINED) {
        Column(Modifier.padding(Space.LG), verticalArrangement = Arrangement.spacedBy(Space.XS)) {
            Text(a.title, color = c.text, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
            a.originalTitle?.let { Text("원제: $it", color = c.textMuted, style = MaterialTheme.typography.labelMedium) }
            a.source?.let { Text(it, color = c.textMuted, style = MaterialTheme.typography.labelMedium) }
            a.summary?.let { Text(it, color = c.text, style = MaterialTheme.typography.bodyMedium, maxLines = 3, overflow = TextOverflow.Ellipsis) }
            MoonletButton(if (a.originalUrl != null) "번역본 다시 열기" else "원문 다시 열기", { openOriginal(a.url) },
                Modifier.padding(top = Space.SM).testTag("article-reopen"), variant = ButtonVariant.TONAL, icon = MoonletIcons.OpenInNew)
        }
    }
}

/**
 * 다른 화면 안에 끼워 넣는 대화 화면의 틀: 상단 바·탭 바가 없는 것으로 그리게 한다 — 대화 화면이 앱 상단 바 제목을 가져가지 않고,
 * 탭 바 여백·탭 바 숨김을 다시 하지 않는다(기사 상세가 이미 숨겼다).
 */
@Composable
private fun Embedded(content: @Composable () -> Unit) {
    CompositionLocalProvider(
        LocalTopBar provides null,
        LocalTopBarInset provides NoTopBarInset,
        LocalBottomBarInset provides 0.dp,
        LocalChromeVisibility provides null,
        content = content,
    )
}
