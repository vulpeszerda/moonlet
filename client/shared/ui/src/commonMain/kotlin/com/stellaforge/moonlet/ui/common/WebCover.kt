package com.stellaforge.moonlet.ui.common

import androidx.compose.material3.AlertDialog as MaterialAlertDialog
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.setValue
import androidx.compose.runtime.staticCompositionLocalOf

/*
 * 데스크톱 웹뷰(브리핑 기사, LEADER-1101)는 Compose 위에 그려진다 — 시트·대화 상자·메뉴가 뜬 동안은 웹뷰를 줄여 비켜 준다(UX-321 5절).
 * 웹뷰를 덮을 것은 [CoversWeb]을 부르고, 웹뷰는 [WebCover.covered]를 본다. 창이 하나라 셈도 하나다.
 */
object WebCover {
    private var count by mutableIntStateOf(0)

    /** 지금 웹뷰 위에 뜬 것이 있나. */
    val covered: Boolean get() = count > 0

    internal fun add() {
        count++
    }

    internal fun remove() {
        count--
    }
}

/** 화면에 있는 동안 웹뷰를 비키게 한다. */
@Composable
internal fun CoversWeb() {
    DisposableEffect(Unit) {
        WebCover.add()
        onDispose { WebCover.remove() }
    }
}

/** 지금 이 화면의 칸이 움직이는 중이거나 나가는 중인가(PaneStrip) — 그동안 웹뷰를 비킨다. */
internal val LocalPaneMoving = staticCompositionLocalOf { false }

/** 공용 확인 창: Material 그대로, 떠 있는 동안 웹뷰를 비키게 한다. */
@Composable
internal fun AlertDialog(
    onDismissRequest: () -> Unit,
    confirmButton: @Composable () -> Unit,
    dismissButton: @Composable (() -> Unit)? = null,
    title: @Composable (() -> Unit)? = null,
    text: @Composable (() -> Unit)? = null,
) {
    CoversWeb()
    MaterialAlertDialog(onDismissRequest = onDismissRequest, confirmButton = confirmButton, dismissButton = dismissButton, title = title, text = text)
}
