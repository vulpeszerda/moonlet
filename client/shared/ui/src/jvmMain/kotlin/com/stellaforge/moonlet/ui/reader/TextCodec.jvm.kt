package com.stellaforge.moonlet.ui.reader

import java.nio.charset.Charset

private val CP949: Charset = listOf("x-windows-949", "MS949", "windows-949", "EUC-KR").first { runCatching { Charset.isSupported(it) }.getOrDefault(false) }
    .let(Charset::forName)

internal actual fun decodeCp949(bytes: ByteArray): String = String(bytes, CP949)
