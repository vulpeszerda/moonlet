package com.stellaforge.moonlet.ui.sdui

import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.uikit.LocalUIViewController
import platform.Foundation.NSURL
import platform.UIKit.UIActivityViewController
import platform.UIKit.popoverPresentationController

/** iOS: 시스템 공유 시트(UIActivityViewController). iPad는 팝오버라 앱 화면을 기준 뷰로 준다. */
@Composable
internal actual fun rememberSharer(): Sharer? {
    val vc = LocalUIViewController.current
    return remember(vc) {
        Sharer { url, _ ->
            val item: Any = NSURL.URLWithString(url) ?: url
            val sheet = UIActivityViewController(activityItems = listOf(item), applicationActivities = null)
            sheet.popoverPresentationController?.sourceView = vc.view
            vc.presentViewController(sheet, animated = true, completion = null)
        }
    }
}
