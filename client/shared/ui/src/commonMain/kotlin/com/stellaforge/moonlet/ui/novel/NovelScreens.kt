package com.stellaforge.moonlet.ui.novel

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.ui.Modifier
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import com.stellaforge.moonlet.ui.common.CoversWeb
import com.stellaforge.moonlet.ui.reader.TEXT_PREFS
import com.stellaforge.moonlet.ui.sdui.NativeChrome
import com.stellaforge.moonlet.ui.sdui.NativeHost
import com.stellaforge.moonlet.ui.sdui.NativeKind
import com.stellaforge.moonlet.ui.sdui.NativeScreen
import com.stellaforge.moonlet.ui.sdui.NativeScreens
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import kotlinx.coroutines.launch
import kotlinx.coroutines.withTimeoutOrNull

/** '소설' 메뉴 키(서버 catalog `novel`). 작품 목록(novel)·화 목록(novel/work)은 SDUI이고 읽기만 앱 화면이다. */
internal const val NOVEL_MENU = "novel"
internal const val NOVEL_READ = "novel/read"

internal val NovelScreens = NativeScreens { route, _ -> if (route == NOVEL_READ) NovelReadKind else null }

private object NovelReadKind : NativeKind {
    override fun create(host: NativeHost): NativeScreen = NovelReadScreen(host)
}

/** 창 전체를 덮는 읽기 화면(서재 뷰어와 같은 창). 닫으면 자리를 저장하고 뒤로 간다 — 뒤 화면이 새 자리로 다시 받는다. */
private class NovelReadScreen(private val host: NativeHost) : NativeScreen {
    private val book = NovelBook(host.core.novel, host.link["work"].orEmpty(), host.link["n"]?.toIntOrNull(), host.scope, host.work, onError = host::apiError)
    private var closing = false

    private fun close() {
        if (closing) return
        closing = true
        host.scope.launch {
            withTimeoutOrNull(SAVE_WAIT_MS) { book.save() } // 목록이 "23화 41%"를 새 자리로 보이게 먼저 저장
            closing = false
            host.leave()
        }
    }

    @Composable
    override fun Content(chrome: NativeChrome) {
        Box(Modifier.fillMaxSize().background(MoonletTheme.colors.bgGrouped))
        CoversWeb()
        DisposableEffect(book) { onDispose { book.saveLater() } } // 다른 탭으로 옮기거나 [close]의 저장이 늦었을 때
        Dialog(onDismissRequest = ::close, properties = DialogProperties(usePlatformDefaultWidth = false)) {
            NovelReader(book, TEXT_PREFS, onClose = ::close)
        }
    }

    private companion object {
        const val SAVE_WAIT_MS = 1500L
    }
}
