package com.stellaforge.moonlet.ui.common

import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.window.DialogProperties

internal actual fun fullScreenDialogProperties(dismissOnBackPress: Boolean) =
    DialogProperties(dismissOnBackPress = dismissOnBackPress, usePlatformDefaultWidth = false)

@Composable
internal actual fun SystemBarColors(top: Color, bottom: Color) = Unit
