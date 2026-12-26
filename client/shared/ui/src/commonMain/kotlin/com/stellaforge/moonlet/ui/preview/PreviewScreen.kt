package com.stellaforge.moonlet.ui.preview

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.SideEffect
import androidx.compose.runtime.Stable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalUriHandler
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.unit.dp
import androidx.navigationevent.NavigationEventInfo
import androidx.navigationevent.compose.NavigationBackHandler
import androidx.navigationevent.compose.rememberNavigationEventState
import com.stellaforge.moonlet.core.network.ApiException
import com.stellaforge.moonlet.ui.common.LocalChromeVisibility
import com.stellaforge.moonlet.ui.common.LocalPaneMoving
import com.stellaforge.moonlet.ui.common.LocalTopBarInset
import com.stellaforge.moonlet.ui.common.ScreenScaffold
import com.stellaforge.moonlet.ui.common.ScreenSide
import com.stellaforge.moonlet.ui.common.WebCover
import com.stellaforge.moonlet.ui.components.ButtonVariant
import com.stellaforge.moonlet.ui.components.EmptyState
import com.stellaforge.moonlet.ui.components.MoonletButton
import com.stellaforge.moonlet.ui.components.bleed
import com.stellaforge.moonlet.ui.news.ArticlePage
import com.stellaforge.moonlet.ui.news.ArticleWeb
import com.stellaforge.moonlet.ui.news.platformArticleWeb
import com.stellaforge.moonlet.ui.sdui.NativeChrome
import com.stellaforge.moonlet.ui.sdui.NativeHost
import com.stellaforge.moonlet.ui.sdui.NativeKind
import com.stellaforge.moonlet.ui.sdui.NativeScreen
import com.stellaforge.moonlet.ui.sdui.NativeScreens
import com.stellaforge.moonlet.ui.sdui.obj
import com.stellaforge.moonlet.ui.sdui.openBrowsable
import com.stellaforge.moonlet.ui.sdui.str
import com.stellaforge.moonlet.ui.sdui.text
import com.stellaforge.moonlet.ui.sdui.type
import com.stellaforge.moonlet.ui.theme.MoonletIcons
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.theme.Space
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive

/*
 * 미리보기 앱 안 웹뷰(집주인 지시 LEADER-1472, 설계 AR-69 PR-3, 화면 UX 명세 DV-22131 4절 2단계 · 시안 ④).
 * 그리핀이 맥미니에서 띄운 개발 서버(pv-<id>.stella-forge.com)를 앱 안에서 연다. 목록·시트·공개 링크는 SDUI(서버 ui/screens/preview.py) 그대로고,
 * 이 화면은 웹뷰 한 장과 앱 바만 그린다 — 브리핑 기사 상세의 웹뷰 틀([ArticleWeb]·[ArticlePage])을 그대로 쓴다.
 *
 * 들어오는 길(모두 화면 preview?id=… 하나): 목록 줄 누르기(서버 open_url의 web 속성) · 그리핀 대화 카드 [열기](navigate) · 앱 링크 moonlet://preview?id=….
 * 메뉴 스택과 상관없이 쌓는다([PreviewScreens]) — 그리핀 탭 [⋮] → 미리보기 → 줄이면 그리핀 탭 안에, 뒤로 가면 목록.
 * 웹뷰가 없는 기기(웹 클라이언트 — 읽기 화면만, 웹뷰를 못 만든 데스크톱)는 이 화면이 없다: open_url이 그대로 브라우저(새 탭)로 연다.
 *
 * 앱 바(UX 명세 4절): ← (웹 안에서 옮겨 갔으면 앞 페이지부터, 더 없으면 목록) · 제목 + 아래 작은 글 주소 · ↻ 새로고침 · ↗ 브라우저로 열기(새 표) · ⋮(목록 줄과 같은 시트).
 * 웹뷰가 앱 바 아래 전부를 쓴다. 노바 알약·시트는 두지 않는다. "개발 서버가 꺼져 있어요"·"미리보기가 닫혔어요"는 관문이 내주는 페이지라 그대로 보인다.
 */

/** 미리보기 메뉴 키 = 첫 화면 route(서버 catalog "preview"). id가 붙으면 앱 안 웹뷰(이 화면). */
internal const val PREVIEW_ROUTE = "preview"

/** 이 기기에서 미리보기를 앱 안에서 열 웹뷰 — 읽기 화면만 되는 웹(새 탭)·웹뷰를 못 만든 데스크톱은 null. 시험이 바꿔 끼운다. */
internal var previewWeb: () -> ArticleWeb? = { platformArticleWeb?.takeUnless { it.readerOnly } }

/** 메뉴 스택과 상관없이 등록하는 앱 화면(화면 스택이 메뉴의 [NativeScreens] 다음에 묻는다): preview?id=…(웹뷰가 있는 기기만). */
internal val PreviewScreens = NativeScreens { route, params ->
    if (route == PREVIEW_ROUTE && !params["id"].isNullOrEmpty() && previewWeb() != null) PreviewKind else null
}

private object PreviewKind : NativeKind {
    override fun create(host: NativeHost): NativeScreen = PreviewScreen(host)
}

/**
 * 서버 open_url의 web(렌더러 45 — `{"route":"preview","params":{"id":…}}`): 앱 안에서 열 화면. 웹뷰가 없는 기기거나 칸이 없으면 null —
 * 그러면 url을 지금처럼 브라우저로 연다.
 */
internal fun JsonObject.inAppTarget(): Pair<String, Map<String, String>>? {
    val web = obj("web") ?: return null
    val route = web.str("route") ?: return null
    val params = web.obj("params")?.mapNotNull { (k, v) -> v.text?.let { k to it } }?.toMap().orEmpty()
    return (route to params).takeIf { PreviewScreens.kind(route, params) != null }
}

/** 서버 액션 web의 결과 명령 preview_web: 새 표가 붙은 주소 · 앱 바 제목 · 아래 작은 글(주소 이름). */
internal class PreviewInfo(val url: String, val title: String, val host: String)

internal fun parsePreview(effects: List<JsonObject>): PreviewInfo? {
    val e = effects.firstOrNull { it.type == "preview_web" } ?: return null
    return PreviewInfo(e.str("url") ?: return null, e.str("title").orEmpty(), e.str("host").orEmpty())
}

/** 화면 상태(화면 스택과 떼어 두어 시험에서 그대로 그린다). 표는 60초·한 번이라 웹뷰를 새로 열 때마다 서버에서 새로 받는다. */
@Stable
internal open class PreviewState {
    var info by mutableStateOf<PreviewInfo?>(null)
        private set
    var error by mutableStateOf<String?>(null)
    var page by mutableStateOf<ArticlePage?>(null)
        private set

    fun take(got: PreviewInfo) {
        info = got
        error = null
        // 관문의 안내 페이지(꺼짐·닫힘)는 4xx·5xx라도 그대로 보인다 — 연결이 안 될 때만 '못 열었어요'
        page = ArticlePage(got.url, httpErrorFails = false)
    }
}

private class PreviewScreen(private val host: NativeHost) : NativeScreen, PreviewState() {
    private val id: String get() = host.link["id"].orEmpty()

    private suspend fun ask(name: String): List<JsonObject> =
        host.core.ui.action(PREVIEW_ROUTE, host.link, name, JsonObject(mapOf("id" to JsonPrimitive(id))), emptyMap()).effects

    /** 새 표로 연다(처음 · 못 열었을 때 [다시 열기]). 닫혔으면 서버가 토스트 + 목록으로 바꾸는 명령을 준다. */
    fun load() {
        host.scope.launch {
            try {
                val effects = ask("web")
                parsePreview(effects)?.let(::take) ?: host.run(effects)
            } catch (e: CancellationException) {
                throw e
            } catch (e: ApiException) {
                host.apiError(e)
                error = e.message
            }
        }
    }

    /** ↗(새 표로 브라우저) · ⋮(시트) — 서버 명령을 이 화면에서 실행한다. */
    fun press(name: String) {
        host.work.launch {
            try {
                host.run(ask(name))
            } catch (e: CancellationException) {
                throw e
            } catch (e: ApiException) {
                host.apiError(e)
                e.message?.let(host::toast)
            }
        }
    }

    @Composable
    override fun Content(chrome: NativeChrome) {
        LaunchedEffect(Unit) { if (info == null) load() }
        val uri = LocalUriHandler.current
        PreviewFrame(
            state = this,
            web = previewWeb(),
            onBack = chrome.onBack,
            onClose = chrome.onClose,
            onRetry = ::load,
            onBrowser = { press("browser") },
            onMenu = { press("menu") },
            onDownload = { uri.openBrowsable(it) },
        )
    }
}

/** 미리보기 틀(상태 [state]만으로 그린다 — 시험은 가짜 [web]으로 같은 틀을 그린다). */
@Composable
internal fun PreviewFrame(
    state: PreviewState,
    web: ArticleWeb?,
    onBack: (() -> Unit)?,
    onClose: (() -> Unit)?,
    onRetry: () -> Unit,
    onBrowser: () -> Unit,
    onMenu: () -> Unit,
    onDownload: (String) -> Unit,
) {
    val info = state.info
    val page = state.page
    val away = (page?.depth ?: 0) > 0
    // 웹뷰가 앱 바 아래 전부를 쓴다 — 탭 바를 치운다(기사 상세·대화 화면과 같다)
    LocalChromeVisibility.current?.let { chrome ->
        DisposableEffect(chrome) {
            chrome.chatScreen = true
            onDispose { chrome.chatScreen = false }
        }
    }
    if (page != null) {
        LaunchedEffect(page) { page.run() } // 글이 준비됐는지 잰다(끼울 번역은 없다)
        // 웹 안에서 옮겨 갔으면 뒤로 가기는 먼저 앞 페이지로, 더 없으면 목록으로
        NavigationBackHandler(
            state = rememberNavigationEventState(NavigationEventInfo.None),
            isBackEnabled = away,
            onBackCompleted = { page.back() },
        )
    }
    ScreenScaffold(
        title = info?.title.orEmpty(),
        subtitle = info?.host.takeUnless { it.isNullOrEmpty() },
        // 데스크톱은 웹뷰 위에 로딩을 겹칠 수 없어 머리 줄에 보인다
        loading = (info == null && state.error == null) || (web?.onTop == true && page?.ready == false && !page.failed),
        error = state.error,
        onBack = if (away && page != null) ({ page.back() }) else onBack,
        actions = {
            if (info != null) {
                IconButton(onClick = { if (page?.failed == true) onRetry() else page?.reload() }, modifier = Modifier.testTag("preview-reload")) {
                    Icon(MoonletIcons.Refresh, contentDescription = "새로고침")
                }
                IconButton(onClick = onBrowser, modifier = Modifier.testTag("preview-browser")) {
                    Icon(MoonletIcons.OpenInNew, contentDescription = "브라우저로 열기")
                }
                IconButton(onClick = onMenu, modifier = Modifier.testTag("preview-more")) {
                    Icon(MoonletIcons.MoreVert, contentDescription = "미리보기 메뉴")
                }
            }
            onClose?.let { IconButton(onClick = it) { Icon(MoonletIcons.Close, contentDescription = "닫기") } }
        },
    ) {
        if (info == null || page == null || web == null) return@ScreenScaffold
        val c = MoonletTheme.colors
        // 웹뷰가 늘 위인 기기(데스크톱): 시트·확인 창이 뜨거나 칸이 움직이는 동안 1dp로 비킨다 — 다시 열지 않아 보던 자리가 남는다
        val aside = web.onTop && (WebCover.covered || LocalPaneMoving.current || page.failed)
        SideEffect { page.aside = aside }
        Box(Modifier.fillMaxSize().bleed(ScreenSide).padding(top = LocalTopBarInset.current()).background(c.bg)) {
            key(page) {
                web.Content(page, {}, onDownload, (if (aside) Modifier.size(1.dp) else Modifier.fillMaxSize()).testTag("preview-web"))
            }
            if (page.failed) {
                Box(Modifier.fillMaxSize().background(c.bg).testTag("preview-failed"), contentAlignment = Alignment.Center) {
                    EmptyState("미리보기를 열지 못했어요", error = true) {
                        Row(horizontalArrangement = Arrangement.spacedBy(Space.SM)) {
                            MoonletButton("다시 열기", onRetry, variant = ButtonVariant.TONAL)
                            MoonletButton("브라우저로 열기", onBrowser, variant = ButtonVariant.TONAL, icon = MoonletIcons.OpenInNew)
                        }
                    }
                }
            } else if (!page.ready && !web.onTop) {
                Box(Modifier.fillMaxSize().background(c.bg).testTag("preview-loading"), contentAlignment = Alignment.Center) {
                    CircularProgressIndicator()
                }
            }
        }
    }
}
