package com.stellaforge.moonlet.ui

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Surface
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import com.stellaforge.moonlet.core.MoonletCore
import com.stellaforge.moonlet.core.auth.SessionState
import com.stellaforge.moonlet.ui.login.LoginScreen
import com.stellaforge.moonlet.ui.shell.Shell
import com.stellaforge.moonlet.ui.theme.MoonletTheme

/** 모든 플랫폼이 공유하는 앱 진입 컴포저블. [core]는 플랫폼 앱이 한 번만 만들어 넘긴다. */
@Composable
fun MoonletApp(core: MoonletCore) {
    val state by core.session.state.collectAsState()
    LaunchedEffect(core) {
        if (core.session.state.value == SessionState.Restoring) core.session.restore()
    }
    MoonletTheme {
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
