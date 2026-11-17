package com.stellaforge.moonlet.ui.griffin

import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.repeatOnLifecycle
import kotlinx.coroutines.CoroutineScope

/**
 * 화면이 그려져 있고 앱이 보이는(STARTED 이상 — Android·iOS 앞, 데스크톱 창이 최소화 안 됨) 동안만 [block]을 돌린다(#639).
 * 배경으로 가면 멈추고, 돌아오면 새로 시작한다 — 그리핀 화면의 [block]은 처음에 한 번 받으니 복귀하면 최신을 한 번 받는다.
 * 앞의 것을 멈춘 뒤에 다시 시작하므로 루프가 겹치지 않는다. 보내기·올리기는 화면 상태의 scope에서 돌아 끊기지 않는다.
 */
@Composable
internal fun RunWhileStarted(key: Any, block: suspend CoroutineScope.() -> Unit) {
    val lifecycle = LocalLifecycleOwner.current.lifecycle
    LaunchedEffect(key, lifecycle) { lifecycle.repeatOnLifecycle(Lifecycle.State.STARTED, block) }
}
