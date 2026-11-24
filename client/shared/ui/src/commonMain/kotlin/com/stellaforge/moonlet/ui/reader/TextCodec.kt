package com.stellaforge.moonlet.ui.reader

/*
 * txt 글자 인코딩(UX-304 4절): 앞 64KB가 UTF-8로 깨짐 없이 읽히면 UTF-8(BOM이 있으면 BOM대로), 아니면 CP949.
 * CP949(EUC-KR을 넓힌 한국 Windows 인코딩) 풀기는 플랫폼 문자표를 쓴다([decodeCp949]).
 */

internal const val ENC_UTF8 = "utf-8"
internal const val ENC_CP949 = "cp949"
internal const val ENC_UTF16LE = "utf-16le"
internal const val ENC_UTF16BE = "utf-16be"

/** CP949 바이트 → 글. 플랫폼마다(JVM·Android Charset, 웹 TextDecoder("euc-kr")). */
internal expect fun decodeCp949(bytes: ByteArray): String

/** 앞 [limit]바이트가 UTF-8로 깨짐 없이 읽히나. 끝에서 잘린 여러 바이트 글자는 깨짐으로 보지 않는다. */
internal fun isUtf8(b: ByteArray, limit: Int = 65_536): Boolean {
    val n = minOf(b.size, limit)
    var i = 0
    while (i < n) {
        val c = b[i].toInt() and 0xff
        val more = when {
            c < 0x80 -> 0
            c in 0xc2..0xdf -> 1
            c in 0xe0..0xef -> 2
            c in 0xf0..0xf4 -> 3
            else -> return false
        }
        for (k in 1..more) {
            if (i + k >= n) return true // 잘라 본 자리(또는 파일 끝)에서 끊긴 글자 — 깨짐으로 보지 않는다
            if ((b[i + k].toInt() and 0xc0) != 0x80) return false
        }
        i += more + 1
    }
    return true
}

/** 자동 판별(BOM → UTF-8 검사 → CP949). */
internal fun detectEncoding(b: ByteArray): String = when {
    b.size >= 3 && b[0] == 0xEF.toByte() && b[1] == 0xBB.toByte() && b[2] == 0xBF.toByte() -> ENC_UTF8
    b.size >= 2 && b[0] == 0xFF.toByte() && b[1] == 0xFE.toByte() -> ENC_UTF16LE
    b.size >= 2 && b[0] == 0xFE.toByte() && b[1] == 0xFF.toByte() -> ENC_UTF16BE
    isUtf8(b) -> ENC_UTF8
    else -> ENC_CP949
}

/** [enc]로 푼 글(BOM은 뗀다). 줄바꿈은 \n 하나로. */
internal fun decodeText(b: ByteArray, enc: String): String {
    val s = when (enc) {
        ENC_UTF16LE, ENC_UTF16BE -> {
            val le = enc == ENC_UTF16LE
            val start = if (b.size >= 2 && ((le && b[0] == 0xFF.toByte()) || (!le && b[0] == 0xFE.toByte()))) 2 else 0
            val chars = CharArray((b.size - start) / 2) { i ->
                val lo = b[start + i * 2].toInt() and 0xff
                val hi = b[start + i * 2 + 1].toInt() and 0xff
                (if (le) lo or (hi shl 8) else hi or (lo shl 8)).toChar()
            }
            chars.concatToString()
        }
        ENC_CP949 -> decodeCp949(b)
        else -> b.decodeToString().removePrefix("﻿")
    }
    return s.replace("\r\n", "\n").replace('\r', '\n')
}

/** 보기 이름(⋮ "글자 인코딩 (자동: CP949) ›"). */
internal fun encodingLabel(enc: String): String = when (enc) {
    ENC_CP949 -> "CP949"
    ENC_UTF16LE, ENC_UTF16BE -> "UTF-16"
    else -> "UTF-8"
}
