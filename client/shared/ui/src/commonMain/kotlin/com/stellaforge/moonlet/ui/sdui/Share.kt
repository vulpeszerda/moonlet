package com.stellaforge.moonlet.ui.sdui

import androidx.compose.runtime.Composable

/** 기기 공유 시트에 주소 하나를 보내는 것(렌더러 33 명령 share, 브리핑 기사 상세 [공유]). */
internal fun interface Sharer {
    fun share(url: String, title: String?)
}

/**
 * 이 기기의 공유 시트(Android 공유 시트 · iOS UIActivityViewController). 없는 플랫폼(데스크톱·웹)은 null —
 * 부르는 쪽이 링크를 복사하고 "링크를 복사했어요"를 띄운다([SHARE_COPIED]).
 */
@Composable
internal expect fun rememberSharer(): Sharer?

/** 공유 시트가 없는 기기에서 링크를 복사한 뒤 띄우는 글(UX-273 2절). */
internal const val SHARE_COPIED = "링크를 복사했어요"
