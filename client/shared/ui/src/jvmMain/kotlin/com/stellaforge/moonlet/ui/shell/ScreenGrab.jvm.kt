package com.stellaforge.moonlet.ui.shell

import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.asSkiaBitmap
import com.stellaforge.moonlet.core.screen.ScreenCapture
import org.jetbrains.skia.EncodedImageFormat
import org.jetbrains.skia.FilterMipmap
import org.jetbrains.skia.FilterMode
import org.jetbrains.skia.Image
import org.jetbrains.skia.MipmapMode
import org.jetbrains.skia.Rect
import org.jetbrains.skia.Surface

// iOS·웹(ScreenGrab.ios.kt·ScreenGrab.wasmJs.kt)과 같은 Skia 코드다.
internal actual fun encodePng(image: ImageBitmap, maxSide: Int): ScreenCapture? {
    val src = Image.makeFromBitmap(image.asSkiaBitmap())
    val (w, h) = fitSize(image.width, image.height, maxSide)
    val out = if (w == image.width && h == image.height) src else {
        val surface = Surface.makeRasterN32Premul(w, h)
        val all = Rect.makeWH(image.width.toFloat(), image.height.toFloat())
        surface.canvas.drawImageRect(src, all, Rect.makeWH(w.toFloat(), h.toFloat()), FilterMipmap(FilterMode.LINEAR, MipmapMode.NONE), null, true)
        surface.makeImageSnapshot()
    }
    val bytes = out.encodeToData(EncodedImageFormat.PNG)?.bytes ?: return null
    return ScreenCapture(bytes, w, h)
}
