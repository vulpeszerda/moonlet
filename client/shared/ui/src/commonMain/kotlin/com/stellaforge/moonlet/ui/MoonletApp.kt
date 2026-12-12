package com.stellaforge.moonlet.ui

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Surface
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.SideEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.lifecycle.ViewModel
import androidx.lifecycle.ViewModelStore
import androidx.lifecycle.ViewModelStoreOwner
import androidx.lifecycle.viewmodel.compose.LocalViewModelStoreOwner
import androidx.lifecycle.viewmodel.compose.viewModel
import coil3.ImageLoader
import coil3.PlatformContext
import coil3.annotation.ExperimentalCoilApi
import coil3.compose.setSingletonImageLoaderFactory
import coil3.network.CacheStrategy
import coil3.network.cachecontrol.CacheControlCacheStrategy
import coil3.network.ktor3.KtorNetworkFetcherFactory
import com.stellaforge.moonlet.core.MoonletCore
import com.stellaforge.moonlet.core.auth.SessionState
import com.stellaforge.moonlet.ui.common.LocalExtraInsets
import com.stellaforge.moonlet.ui.common.appSafeInsets
import com.stellaforge.moonlet.ui.common.keyboardInsets
import com.stellaforge.moonlet.ui.login.LoginScreen
import com.stellaforge.moonlet.ui.reader.DesktopViewer
import com.stellaforge.moonlet.ui.reader.LocalDesktopViewer
import com.stellaforge.moonlet.ui.sdui.DictationScope
import com.stellaforge.moonlet.ui.shell.Shell
import com.stellaforge.moonlet.ui.theme.MoonletTheme

/**
 * 모든 플랫폼이 공유하는 앱 진입 컴포저블. [core]는 플랫폼 앱이 한 번만 만들어 넘긴다.
 * [onDarkThemeChanged]는 실제로 적용된 라이트/다크 상태가 바뀔 때마다 불린다(기기 설정이 아니라
 * '나' 화면에서 고른 테마 포함). 플랫폼 앱이 상태 표시줄 등 OS 바깥 틀의 아이콘 색을 맞출 때 쓴다.
 * [extraInsets]는 OS가 알려 주지 않는, 내용이 피할 자리(macOS 투명 제목 표시줄의 신호등 줄, DV-481).
 */
@Composable
fun MoonletApp(
    core: MoonletCore,
    extraInsets: WindowInsets = WindowInsets(0, 0, 0, 0),
    /** 데스크톱 앱만 — 만화 뷰어 반디뷰식 보기·전체화면·탐색기로 연 책(UX-410). 끝 람다(onDarkThemeChanged)를 가로채지 않게 그 앞에 둔다. */
    desktop: DesktopViewer? = null,
    onDarkThemeChanged: (Boolean) -> Unit = {},
) = CompositionLocalProvider(LocalDesktopViewer provides desktop) { App(core, extraInsets, onDarkThemeChanged) }

@Composable
private fun App(core: MoonletCore, extraInsets: WindowInsets, onDarkThemeChanged: (Boolean) -> Unit) {
    // 세션 복원은 MoonletCore가 생성 시점에 스스로 시작한다(화면 없이 푸시로 깨어난 경우도 포함).
    val state by core.session.state.collectAsState()
    // 서버 정의 화면의 이미지 로더. 네트워크 가져오기는 플랫폼마다 자동 등록에 기대지 않고 명시한다.
    setSingletonImageLoaderFactory { context -> imageLoader(context) }
    // 모양·글자 크기는 '나' 화면에서 고르면 바로 바뀐다(기기마다 저장).
    val mode by core.appearance.mode.collectAsState()
    val textScale by core.appearance.textScale.collectAsState()
    val accounts = viewModel { AccountStores() }
    MoonletTheme(mode, textScale.factor) {
        val isDark = MoonletTheme.colors.isDark
        SideEffect { onDarkThemeChanged(isDark) }
        // edge-to-edge(DV-481): 화면 틀(상단 바·탭 바·사이드바·본문)이 바탕을 시스템 바·노치 밑까지 칠하고 글·버튼만
        // appSafeInsets만큼 들인다. 예전에는 여기서 safeDrawingPadding으로 전부 들여, 시스템 바 자리에 surface 색 띠가 남았다.
        // 키보드만 여기서 뺀다 — 본문이 키보드 위에서 끝난다(Composer·PhoneFrame이 이것에 기댄다).
        Surface(Modifier.fillMaxSize(), color = MoonletTheme.colors.bg) {
            CompositionLocalProvider(LocalExtraInsets provides extraInsets) {
                Box(Modifier.windowInsetsPadding(keyboardInsets)) {
                    when (val s = state) {
                        SessionState.Restoring -> Box(Modifier.fillMaxSize().windowInsetsPadding(appSafeInsets), contentAlignment = Alignment.Center) {
                            CircularProgressIndicator()
                        }
                        is SessionState.SignedOut -> {
                            SideEffect { accounts.of(null) }
                            Box(Modifier.windowInsetsPadding(appSafeInsets)) { LoginScreen(core, s) }
                        }
                        is SessionState.SignedIn -> AccountScope(accounts.of(s.me.user.id)) { DictationScope(core, s.me) { Shell(core, s.me) } }
                    }
                }
            }
        }
    }
}

/**
 * 계정마다 따로 두는 ViewModel 저장소(#582). 메뉴 스택(쌓인 화면·쓰던 글·도는 조회와 서버 동작)은 그 계정 것이라,
 * 로그아웃하거나 다른 계정으로 들어오면 모두 버린다. 이것은 기기(Activity)의 저장소에 두어 화면을 돌려도 남는다 —
 * 기기 저장소에 메뉴 스택을 바로 두면 계정이 바뀌어도 앱이 살아 있는 동안 남는다.
 */
internal class AccountStores : ViewModel() {
    private var account: Int? = null
    private var store = ViewModelStore()

    /** [account]의 저장소. 계정이 바뀌었으면(null = 로그아웃) 앞 계정 것을 비우고 새로 준다. */
    fun of(account: Int?): ViewModelStore {
        if (account != this.account) {
            store.clear()
            store = ViewModelStore()
            this.account = account
        }
        return store
    }

    override fun onCleared() = store.clear()
}

/** [store]를 이 아래 화면들의 ViewModel 저장소로 — 메뉴 스택(`viewModel(key = "sdui:…")`)이 계정마다 따로 생긴다. */
@Composable
private fun AccountScope(store: ViewModelStore, content: @Composable () -> Unit) {
    val owner = remember(store) { object : ViewModelStoreOwner { override val viewModelStore = store } }
    CompositionLocalProvider(LocalViewModelStoreOwner provides owner, content = content)
}

internal fun imageLoader(context: PlatformContext): ImageLoader =
    ImageLoader.Builder(context).components { add(KtorNetworkFetcherFactory(cacheStrategy = imageCacheStrategy)) }.build()

/**
 * 응답의 Cache-Control을 지킨다. Coil 3 기본값은 이 머리를 무시하고 모두 디스크에 쓰는데, 미디어 스튜디오 비공개 기록은
 * 서버가 `no-store`로 보내 기기 디스크에 남지 않아야 한다(설계 AR-19 3.4). 시험: ImageCacheTest.
 */
@OptIn(ExperimentalCoilApi::class)
internal val imageCacheStrategy: () -> CacheStrategy = { CacheControlCacheStrategy() }
