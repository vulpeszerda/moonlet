package com.stellaforge.moonlet.ui.sdui

import androidx.compose.runtime.Composable

/** 웹은 공유 시트를 쓰지 않는다 — 링크 복사 + 알림(UX-273 2절). */
@Composable
internal actual fun rememberSharer(): Sharer? = null
