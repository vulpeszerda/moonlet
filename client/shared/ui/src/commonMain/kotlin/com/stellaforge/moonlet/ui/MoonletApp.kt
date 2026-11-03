package com.stellaforge.moonlet.ui

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Surface
import androidx.compose.runtime.Composable
import androidx.compose.runtime.SideEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import coil3.ImageLoader
import coil3.PlatformContext
import coil3.annotation.ExperimentalCoilApi
import coil3.compose.setSingletonImageLoaderFactory
import coil3.network.CacheStrategy
import coil3.network.cachecontrol.CacheControlCacheStrategy
import coil3.network.ktor3.KtorNetworkFetcherFactory
import com.stellaforge.moonlet.core.MoonletCore
import com.stellaforge.moonlet.core.auth.SessionState
import com.stellaforge.moonlet.ui.login.LoginScreen
import com.stellaforge.moonlet.ui.shell.Shell
import com.stellaforge.moonlet.ui.theme.MoonletTheme

/**
 * 모든 플랫폼이 공유하는 앱 진입 컴포저블. [core]는 플랫폼 앱이 한 번만 만들어 넘긴다.
 * [onDarkThemeChanged]는 실제로 적용된 라이트/다크 상태가 바뀔 때마다 불린다(기기 설정이 아니라
 * '나' 화면에서 고른 테마 포함). 플랫폼 앱이 상태 표시줄 등 OS 바깥 틀의 아이콘 색을 맞출 때 쓴다.
 */
@Composable
fun MoonletApp(core: MoonletCore, onDarkThemeChanged: (Boolean) -> Unit = {}) {
    // 세션 복원은 MoonletCore가 생성 시점에 스스로 시작한다(화면 없이 푸시로 깨어난 경우도 포함).
    val state by core.session.state.collectAsState()
    // 서버 정의 화면의 이미지 로더. 네트워크 가져오기는 플랫폼마다 자동 등록에 기대지 않고 명시한다.
    setSingletonImageLoaderFactory { context -> imageLoader(context) }
    // 모양·글자 크기는 '나' 화면에서 고르면 바로 바뀐다(기기마다 저장).
    val mode by core.appearance.mode.collectAsState()
    val textScale by core.appearance.textScale.collectAsState()
    MoonletTheme(mode, textScale.factor) {
        val isDark = MoonletTheme.colors.isDark
        SideEffect { onDarkThemeChanged(isDark) }
        // 배경은 시스템 바 뒤까지 칠하고, 내용은 상태바·노치·키보드를 피한다.
        Surface(Modifier.fillMaxSize()) {
            Box(Modifier.safeDrawingPadding()) {
                when (val s = state) {
                    SessionState.Restoring -> Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
                        CircularProgressIndicator()
                    }
                    is SessionState.SignedOut -> LoginScreen(core, s)
                    is SessionState.SignedIn -> Shell(core, s.me)
                }
            }
        }
    }
}

internal fun imageLoader(context: PlatformContext): ImageLoader =
    ImageLoader.Builder(context).components { add(KtorNetworkFetcherFactory(cacheStrategy = imageCacheStrategy)) }.build()

/**
 * 응답의 Cache-Control을 지킨다. Coil 3 기본값은 이 머리를 무시하고 모두 디스크에 쓰는데, 미디어 스튜디오 비공개 기록은
 * 서버가 `no-store`로 보내 기기 디스크에 남지 않아야 한다(설계 AR-19 3.4). 시험: ImageCacheTest.
 */
@OptIn(ExperimentalCoilApi::class)
internal val imageCacheStrategy: () -> CacheStrategy = { CacheControlCacheStrategy() }
