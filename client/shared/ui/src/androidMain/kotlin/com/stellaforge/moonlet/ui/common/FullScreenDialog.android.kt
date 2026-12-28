package com.stellaforge.moonlet.ui.common

import android.os.Build
import android.view.WindowManager
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.SideEffect
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.window.DialogProperties
import androidx.compose.ui.window.DialogWindowProvider
import androidx.core.view.WindowCompat
import com.stellaforge.moonlet.ui.novel.needsLightInk

internal actual fun fullScreenDialogProperties(dismissOnBackPress: Boolean) =
    DialogProperties(dismissOnBackPress = dismissOnBackPress, usePlatformDefaultWidth = false, decorFitsSystemWindows = false)

@Composable
internal actual fun SystemBarColors(top: Color, bottom: Color) {
    val view = LocalView.current
    val window = (view.parent as? DialogWindowProvider)?.window ?: return
    LaunchedEffect(window) {
        // 버튼 세 개짜리 내비게이션 바에 반투명 띠를 덧깔지 않고, 가로 화면의 카메라 구멍 옆까지 칠한다
        if (Build.VERSION.SDK_INT >= 29) window.isNavigationBarContrastEnforced = false
        if (Build.VERSION.SDK_INT >= 28) window.attributes = window.attributes.apply {
            layoutInDisplayCutoutMode = if (Build.VERSION.SDK_INT >= 30) WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_ALWAYS
                else WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_SHORT_EDGES
        }
        @Suppress("DEPRECATION")
        if (Build.VERSION.SDK_INT < 35) {
            window.statusBarColor = android.graphics.Color.TRANSPARENT
            window.navigationBarColor = android.graphics.Color.TRANSPARENT
        }
    }
    val lightTop = needsLightInk(top)
    val lightBottom = needsLightInk(bottom)
    SideEffect {
        WindowCompat.getInsetsController(window, view).run {
            isAppearanceLightStatusBars = !lightTop
            isAppearanceLightNavigationBars = !lightBottom
        }
    }
}
