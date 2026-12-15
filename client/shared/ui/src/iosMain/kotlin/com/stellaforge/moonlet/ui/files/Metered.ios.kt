package com.stellaforge.moonlet.ui.files

import androidx.compose.runtime.Composable

/** iOS는 앱 안 재생기가 없어 묻을 일이 없다. */
@Composable
internal actual fun rememberMeteredCheck(): () -> Boolean = { true }
