package com.stellaforge.moonlet.ui.novel

import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.material3.Surface
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.navigationevent.NavigationEventInfo
import androidx.navigationevent.compose.NavigationBackHandler
import androidx.navigationevent.compose.rememberNavigationEventState
import com.stellaforge.moonlet.core.MoonletCore
import com.stellaforge.moonlet.core.auth.SessionState
import com.stellaforge.moonlet.core.network.ApiException
import com.stellaforge.moonlet.core.novel.NovelSource
import com.stellaforge.moonlet.core.novel.NovelWork
import com.stellaforge.moonlet.ui.common.LocalExtraInsets
import com.stellaforge.moonlet.ui.reader.DesktopViewer
import com.stellaforge.moonlet.ui.reader.LocalDesktopViewer
import com.stellaforge.moonlet.ui.reader.TEXT_PREFS
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.theme.contrastRatio
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.joinAll
import kotlinx.coroutines.launch
import kotlinx.coroutines.plus
import kotlinx.coroutines.withTimeoutOrNull

/**
 * 데스크톱의 읽기 창 — 앱 전체에 하나(집주인 지시 LEADER-1518, UX-499). 본창의 화면 스택이 읽기 화면을 쌓는 대신 [navigate]로 여기에 넘긴다.
 * 받기는 창의 수명, 저장은 앱(로그인)의 수명이다 — 본창이 메뉴를 옮겨도 읽기가 끊기지 않는다. OS 창은 데스크톱 앱이 띄운다.
 */
class NovelWindow internal constructor(
    raw: NovelSource,
    /** 앱이 켜져 있는 동안, 화면 스레드. */
    private val app: CoroutineScope,
    account: Flow<Int?>,
    /** 창을 닫고 저장이 끝났다 — 웹소켓이 끊겨 서버 알림이 안 와도 목록이 새 자리를 보이게. */
    private val onSaved: () -> Unit,
    private val onError: (ApiException) -> Unit = {},
) {
    constructor(core: MoonletCore) : this(
        core.novel, core.scope + Dispatchers.Main,
        core.session.state.map { (it as? SessionState.SignedIn)?.me?.user?.id },
        onSaved = { core.ui.invalidate(setOf(NOVEL_MENU)) },
        onError = { core.usage.apiError(NOVEL_READ, it) },
    )

    internal var book by mutableStateOf<NovelBook?>(null)
        private set
    val isOpen: Boolean get() = book != null

    private val _asks = MutableStateFlow(0)

    /** 읽기 버튼을 누른 횟수. 바뀔 때마다 창을 앞으로 가져온다. */
    val asks: StateFlow<Int> = _asks

    private var writes = SupervisorJob(app.coroutineContext[Job])
    private var reading: Job = Job()

    /** 방금 닫은 자리를 아직 저장하는 중이면 기다렸다 받는다 — 닫자마자 다시 열어도 옛 자리로 열리지 않게. */
    private val source = object : NovelSource by raw {
        override suspend fun work(id: String): NovelWork {
            withTimeoutOrNull(SAVE_WAIT_MS) { writes.children.toList().joinAll() }
            return raw.work(id)
        }
    }

    init {
        // 로그아웃·만료·다른 계정: 창과 내용을 버린다. 남은 저장도 멈춘다(다음 계정의 토큰으로 나가지 않게)
        app.launch { account.distinctUntilChanged().collect { discard() } }
    }

    /** 화면 스택이 쌓기 전에 묻는다. 읽기 화면이면 창에서 열고 true. */
    internal fun navigate(route: String, params: Map<String, String>): Boolean {
        if (route != NOVEL_READ) return false
        open(params["work"].orEmpty(), params["n"]?.toIntOrNull())
        return true
    }

    private fun open(id: String, n: Int?) {
        _asks.update { it + 1 }
        val now = book
        if (now?.id == id) {
            if (now.info != null) {
                if (n != null && n != now.at.n) now.pick(n)
                return
            }
            // 아직 못 받았다: 고른 화가 없으면 그대로(실패했으면 다시), 있으면 그 화로 새로 연다
            if (n == null) return now.open()
        }
        close()
        val job = SupervisorJob(app.coroutineContext[Job]).also { reading = it }
        book = NovelBook(source, id, n, app + job, app + writes, onError)
    }

    /** 창은 바로 사라지고 자리는 뒤에서 저장한다. */
    fun close() {
        val old = book ?: return
        book = null
        reading.cancel()
        (app + writes).launch { old.save(); onSaved() }
    }

    /** 앱을 끝내기 전: 창을 닫고 저장을 기다린다. 느리거나 실패해도 [SAVE_WAIT_MS]를 넘기지 않는다. 어느 스레드에서 불러도 된다. */
    suspend fun flush() {
        withTimeoutOrNull(SAVE_WAIT_MS) {
            app.launch { close(); writes.children.toList().joinAll() }.join()
        }
    }

    private fun discard() {
        book = null
        reading.cancel()
        writes.cancel()
        writes = SupervisorJob(app.coroutineContext[Job])
    }

    /**
     * 창 안. [extraInsets]는 제목 줄 자리, [onEsc]는 찾기·시트가 먹고 남은 Esc,
     * [onDarkBackdrop]은 제목 줄 아래 실제 바탕이 어두운가(OS 창 버튼 색).
     */
    @Composable
    fun Content(core: MoonletCore, desktop: DesktopViewer, extraInsets: WindowInsets, onEsc: () -> Unit, onDarkBackdrop: (Boolean) -> Unit) {
        val now = book ?: return
        val mode by core.appearance.mode.collectAsState()
        val textScale by core.appearance.textScale.collectAsState()
        MoonletTheme(mode, textScale.factor) {
            Surface(Modifier.fillMaxSize(), color = MoonletTheme.colors.bg) {
                CompositionLocalProvider(LocalExtraInsets provides extraInsets, LocalDesktopViewer provides desktop) {
                    // 안쪽(찾기·시트)보다 먼저 등록해 나중에 받는다
                    NavigationBackHandler(rememberNavigationEventState(NavigationEventInfo.None), isBackEnabled = true, onBackCompleted = onEsc)
                    key(now) { NovelReader(now, TEXT_PREFS, onClose = ::close, windowed = true, onBackdrop = { onDarkBackdrop(needsLightInk(it)) }) }
                }
            }
        }
    }

    private companion object {
        const val SAVE_WAIT_MS = 1500L
    }
}

/** [bg] 위에서 검은 글자보다 흰 글자가 잘 보이나 — 고른 쪽의 대비는 늘 4.5:1을 넘는다. */
internal fun needsLightInk(bg: Color): Boolean = contrastRatio(Color.White, bg) > contrastRatio(Color.Black, bg)
