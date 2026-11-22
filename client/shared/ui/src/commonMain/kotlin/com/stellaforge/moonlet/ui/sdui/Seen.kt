package com.stellaforge.moonlet.ui.sdui

import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.composed
import androidx.compose.ui.layout.boundsInWindow
import androidx.compose.ui.layout.onGloballyPositioned
import kotlinx.coroutines.delay

/** 노드가 이만큼 넘게 보이면 '보였다'(렌더러 33 seen, 브리핑 지나침 — 설계 AR-52 5절 "1초 넘게 보이면"). */
internal const val SEEN_MILLIS = 1_000L

/** 노드 높이의 이만큼 넘게 창 안에 보여야 보이는 것으로 친다(가장자리에 한 줄 걸친 카드는 안 센다). */
internal const val SEEN_FRACTION = 0.5f

/**
 * 렌더러 33 공통 속성 seen: 이 노드가 [SEEN_MILLIS] 넘게(높이의 절반 넘게) 보이면 [report]에 [id]를 한 번 알린다.
 * 모으고 보내는 일은 화면 스택이 한다([UiEntry.seen] → 화면을 떠날 때 액션 seen 한 번, [ServerScreenViewModel.flushSeen]).
 */
internal fun Modifier.seenFor(id: String, report: (String) -> Unit): Modifier = composed {
    var visible by remember(id) { mutableStateOf(false) }
    val tell by rememberUpdatedState(report)
    LaunchedEffect(id, visible) {
        if (!visible) return@LaunchedEffect
        delay(SEEN_MILLIS)
        tell(id)
    }
    onGloballyPositioned { coords ->
        val h = coords.size.height
        visible = h > 0 && coords.boundsInWindow().height >= h * SEEN_FRACTION
    }
}
