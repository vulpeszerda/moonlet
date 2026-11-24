package com.stellaforge.moonlet.ui.reader

import java.nio.charset.Charset

// Android(ICU)는 "windows-949"·"x-windows-949"를 쓴다 — 없으면 EUC-KR(완성형 범위만)
private val CP949: Charset = listOf("x-windows-949", "windows-949", "MS949", "EUC-KR").first { runCatching { Charset.isSupported(it) }.getOrDefault(false) }
    .let(Charset::forName)

internal actual fun decodeCp949(bytes: ByteArray): String = String(bytes, CP949)
