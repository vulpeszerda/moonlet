package com.stellaforge.moonlet.ui.sdui

import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.remember
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.platform.ClipEntry
import androidx.compose.ui.platform.Clipboard
import androidx.compose.ui.platform.LocalClipboard
import androidx.compose.ui.platform.NativeClipboard

/**
 * 글을 고를 수 있는 자리(DV-469): 데스크톱은 끌어서 고르고 Cmd/Ctrl+C, 폰은 길게 눌러 고르고 복사.
 * 화면 글에는 줄바꿈용 숨은 글자(한글 낱말 묶기·인라인 코드 묶기·코드 양옆 여백)가 끼어 있어,
 * 여기서 복사한 글은 그것을 빼고 원래 글로 클립보드에 넣는다([forCopy]).
 */
@Composable
internal fun SelectableText(content: @Composable () -> Unit) {
    val clipboard = LocalClipboard.current
    val clean = remember(clipboard) { CopyCleaningClipboard(clipboard) }
    CompositionLocalProvider(LocalClipboard provides clean) { SelectionContainer(content = content) }
}

private class CopyCleaningClipboard(private val inner: Clipboard) : Clipboard {
    override suspend fun getClipEntry(): ClipEntry? = inner.getClipEntry()
    override suspend fun setClipEntry(clipEntry: ClipEntry?) {
        val text = clipEntry?.plainText()
        val clean = text?.forCopy()
        inner.setClipEntry(if (clean != null && clean != text) plainClipEntry(clean) else clipEntry)
    }
    @OptIn(ExperimentalComposeUiApi::class)
    override val nativeClipboard: NativeClipboard get() = inner.nativeClipboard
}

/** 클립보드 한 덩이의 글(없으면 null) · 글 한 덩이로 클립보드 덩이 만들기. ClipEntry가 플랫폼마다 달라 따로 둔다. */
internal expect fun ClipEntry.plainText(): String?
internal expect fun plainClipEntry(text: String): ClipEntry
