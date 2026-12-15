package com.stellaforge.moonlet.ui.reader

import androidx.compose.ui.graphics.ImageBitmap
import org.jetbrains.compose.resources.decodeToImageBitmap

internal actual fun decodePage(bytes: ByteArray): ImageBitmap = bytes.decodeToImageBitmap()
