package com.stellaforge.moonlet.ui.shell

import androidx.compose.material3.SnackbarDuration
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.runtime.snapshotFlow
import androidx.navigationevent.NavigationEventInfo
import androidx.navigationevent.compose.NavigationBackHandler
import androidx.navigationevent.compose.rememberNavigationEventState
import com.stellaforge.moonlet.ui.common.SnackbarSpot
import kotlinx.coroutines.Job
import kotlinx.coroutines.launch
import kotlinx.coroutines.withTimeoutOrNull

/** 앱이 닫히기 직전의 뒤로 가기를 한 번 막고 안내하는가 — Android만(다른 플랫폼은 시스템 뒤로 가기로 앱이 닫히지 않는다). 집주인 지시 LEADER-1353. */
internal expect val exitConfirmOnBack: Boolean

/** 안내가 보이는 시간 = 한 번 더 누르면 닫히는 창(UX 명세 DV-13952: Material Short 4초가 아니라 2초로 같게). */
internal const val ExitConfirmMillis = 2_000L
internal const val ExitConfirmText = "한 번 더 누르면 앱을 닫아요"

/**
 * 뒤로 가기 두 번으로 앱 닫기(집주인 지시 LEADER-1353, UX 명세 DV-13952). 뒤로 가기 단계의 맨 마지막이다 —
 * 화면 틀에서 **가장 먼저** 구성해 우선순위가 가장 낮다(나중에 등록된 핸들러가 먼저 받는다). 그래서 대화상자·화면 스택·
 * '전체'로 가기·바 보이기([BarsBackHandler])가 할 일이 없을 때만 여기 온다.
 * 첫 번째: 앱을 닫지 않고 스낵바로 안내, 2초 창을 연다. 창이 열린 동안은 이 핸들러가 꺼져 다음 뒤로 가기가 시스템으로 간다
 * (지금 앱이 닫히는 것과 같은 방식). 2초가 지나거나 [place](지금 탭·스택 맨 위 화면 — 상태로 읽는다)가 바뀌면 창을 닫고 안내도 내린다.
 */
@Composable
internal fun ExitConfirmBackHandler(
    snackbar: SnackbarSpot,
    place: () -> Any?,
    enabled: Boolean = exitConfirmOnBack,
    windowMillis: Long = ExitConfirmMillis, // 시험만 줄여 쓴다
) {
    if (!enabled) return
    val scope = rememberCoroutineScope()
    var window by remember { mutableStateOf<Job?>(null) }
    val currentPlace by rememberUpdatedState(place)
    LaunchedEffect(Unit) { snapshotFlow { currentPlace() }.collect { window?.cancel() } }
    NavigationBackHandler(
        state = rememberNavigationEventState(NavigationEventInfo.None),
        isBackEnabled = window == null,
        onBackCompleted = {
            window = scope.launch {
                try {
                    // 이미 떠 있는 스낵바는 내리고 바로 띄운다(큐에 밀려 늦게 뜨지 않게). 시간이 다 되거나 취소되면 showSnackbar가 안내를 내린다.
                    snackbar.host.currentSnackbarData?.dismiss()
                    withTimeoutOrNull(windowMillis) {
                        snackbar.host.showSnackbar(ExitConfirmText, withDismissAction = false, duration = SnackbarDuration.Indefinite)
                    }
                } finally {
                    window = null
                }
            }
        },
    )
}
