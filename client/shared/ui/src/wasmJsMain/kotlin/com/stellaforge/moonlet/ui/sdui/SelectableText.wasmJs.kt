package com.stellaforge.moonlet.ui.sdui

import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.platform.ClipEntry

/** 웹 ClipEntry는 담긴 글을 바로 읽을 길이 없다 — 복사 글을 그대로 둔다(숨은 글자가 남는다). */
internal actual fun ClipEntry.plainText(): String? = null

@OptIn(ExperimentalComposeUiApi::class)
internal actual fun plainClipEntry(text: String): ClipEntry = ClipEntry.withPlainText(text)
