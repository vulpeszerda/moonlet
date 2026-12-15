package com.stellaforge.moonlet.ui.reader

import androidx.compose.ui.graphics.ImageBitmap

/**
 * 만화 한 장을 그림으로 푼다. Android는 100MB가 넘는 비트맵을 그리면 앱이 죽어서
 * ("Canvas: trying to draw too large bitmap", issue #1070 — 긴 웹툰 한 장이 158MB),
 * 픽셀이 [MAX_PAGE_PIXELS]를 넘으면 줄여서 푼다. 데스크톱·iOS·웹(Skia)은 그런 한도가 없어 원본 그대로.
 */
internal expect fun decodePage(bytes: ByteArray): ImageBitmap

/** 한 장 그림의 픽셀 상한(ARGB 4바이트 → 64MB). Android 그리기 한도 100MB 아래로 여유를 둔다. */
internal const val MAX_PAGE_PIXELS = 16L * 1024 * 1024

/** [w]×[h] 그림을 [maxPixels] 안에 넣는 가장 작은 2의 거듭제곱 줄임 배수(Android `inSampleSize`). 이미 작으면 1. */
internal fun pageSampleSize(w: Int, h: Int, maxPixels: Long = MAX_PAGE_PIXELS): Int {
    if (w <= 0 || h <= 0) return 1
    var s = 1
    while ((w.toLong() / s) * (h.toLong() / s) > maxPixels) s *= 2
    return s
}
