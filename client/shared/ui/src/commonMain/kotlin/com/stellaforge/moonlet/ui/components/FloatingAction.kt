package com.stellaforge.moonlet.ui.components

import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.ExtendedFloatingActionButton
import androidx.compose.material3.Icon
import androidx.compose.material3.SnackbarDuration
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.SnackbarResult
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.vector.ImageVector
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import kotlinx.coroutines.withTimeoutOrNull

/** 떠 있는 버튼(디자인 시스템 '떠 있는 버튼', SDUI 화면 `fab`). 화면 오른쪽 아래, 하단 탭 위. 알약 모양(DV-570 — 옆 거르기 버튼과 같은 둥근 끝). */
@Composable
fun FloatingAction(label: String, onClick: () -> Unit, modifier: Modifier = Modifier, icon: ImageVector? = null) {
    ExtendedFloatingActionButton(
        onClick = onClick,
        modifier = modifier,
        shape = CircleShape,
        containerColor = MoonletTheme.colors.accentFill,
        contentColor = MoonletTheme.colors.onAccent,
        icon = { icon?.let { Icon(it, contentDescription = null) } },
        text = { Text(label) },
    )
}

/**
 * 실행 취소가 붙은 토스트(디자인 시스템 '토스트' 실행 취소, SDUI `toast` + `action`).
 * [timeoutMillis](기본 5초) 동안 버튼을 보여 주고, 눌렸으면 true.
 */
suspend fun SnackbarHostState.showUndo(message: String, actionLabel: String, timeoutMillis: Long = 5_000): Boolean =
    withTimeoutOrNull(timeoutMillis) {
        showSnackbar(message, actionLabel = actionLabel, withDismissAction = true, duration = SnackbarDuration.Indefinite)
    } == SnackbarResult.ActionPerformed
