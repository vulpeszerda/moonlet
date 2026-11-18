package com.stellaforge.moonlet.ui.claude

import androidx.compose.runtime.Composable
import com.stellaforge.moonlet.ui.sdui.NativeChrome
import com.stellaforge.moonlet.ui.sdui.NativeHost
import com.stellaforge.moonlet.ui.sdui.NativeKind
import com.stellaforge.moonlet.ui.sdui.NativeScreen
import com.stellaforge.moonlet.ui.sdui.NativeScreens

/** 'AI 사용량' 메뉴 스택의 Claude 로그인 화면(서버 ⋮·Claude 카드의 [Claude 다시 로그인]이 navigate로 연다). */
internal const val CLAUDE_LOGIN_ROUTE = "admin.usage/claude"

/**
 * 'AI 사용량'(admin.usage) 메뉴 스택에 등록하는 앱 화면(UP-262 — 'Claude' 메뉴를 이 메뉴 안으로). 사용량 화면 자체는 SDUI다.
 * Claude 로그인은 앱이 PTY 로그인 API(`/api/claude/…`)를 직접 부르는 화면이라 그대로 앱 화면으로 둔다.
 */
internal val UsageScreens = NativeScreens { route, _ -> if (route == CLAUDE_LOGIN_ROUTE) ClaudeLoginKind else null }

internal object ClaudeLoginKind : NativeKind {
    override fun create(host: NativeHost): NativeScreen = ClaudeLoginScreen(host)
}

private class ClaudeLoginScreen(private val host: NativeHost) : NativeScreen {
    @Composable
    override fun Content(chrome: NativeChrome) =
        ClaudeScreen(host.core, title = "Claude 로그인", onBack = chrome.onBack ?: chrome.onClose, key = "claude:${host.menu}")
}
