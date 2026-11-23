package com.stellaforge.moonlet.ui.shell

import android.graphics.Bitmap
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.asAndroidBitmap
import com.stellaforge.moonlet.core.screen.ScreenCapture
import java.io.ByteArrayOutputStream

internal actual fun encodePng(image: ImageBitmap, maxSide: Int): ScreenCapture? {
    // 레이어 사진은 하드웨어 비트맵일 수 있어 줄이기·압축 전에 보통 비트맵으로 옮긴다
    val soft = image.asAndroidBitmap().let { if (it.config == Bitmap.Config.HARDWARE) it.copy(Bitmap.Config.ARGB_8888, false) else it } ?: return null
    val (w, h) = fitSize(soft.width, soft.height, maxSide)
    val out = if (w == soft.width && h == soft.height) soft else Bitmap.createScaledBitmap(soft, w, h, true)
    val bytes = ByteArrayOutputStream().also { if (!out.compress(Bitmap.CompressFormat.PNG, 100, it)) return null }.toByteArray()
    return ScreenCapture(bytes, w, h)
}
