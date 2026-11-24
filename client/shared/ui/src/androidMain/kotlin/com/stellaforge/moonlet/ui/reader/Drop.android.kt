package com.stellaforge.moonlet.ui.reader

import androidx.compose.runtime.Composable

/** Android는 서재 끌어다 놓기가 없다(UX-304 6절 "해당 없음"). */
@Composable
internal actual fun rememberFileDrop(onHover: (Boolean) -> Unit, onDrop: (List<DropItem>) -> Unit): FileDrop? = null
