package com.stellaforge.moonlet.ui.sdui

import android.content.ClipData
import androidx.compose.ui.platform.ClipEntry

internal actual fun ClipEntry.plainText(): String? =
    clipData.takeIf { it.itemCount > 0 }?.getItemAt(0)?.text?.toString()

internal actual fun plainClipEntry(text: String): ClipEntry = ClipEntry(ClipData.newPlainText("", text))
