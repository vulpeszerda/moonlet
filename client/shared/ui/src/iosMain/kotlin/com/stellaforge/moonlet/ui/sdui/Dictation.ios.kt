package com.stellaforge.moonlet.ui.sdui

import androidx.compose.runtime.Composable

/** iOS는 녹음 구현이 아직 없다 — 마이크를 그리지 않는다(UX-402). */
@Composable
internal actual fun rememberVoiceRecorder(): VoiceRecorder? = null
