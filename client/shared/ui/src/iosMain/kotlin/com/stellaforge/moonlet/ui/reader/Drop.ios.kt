package com.stellaforge.moonlet.ui.reader

import androidx.compose.runtime.Composable

/** iOS는 이번 범위 밖(LEADER-800). */
@Composable
internal actual fun rememberFileDrop(onHover: (Boolean) -> Unit, onDrop: (List<DropItem>) -> Unit): FileDrop? = null
