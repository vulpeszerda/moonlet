package com.stellaforge.moonlet.ui.reader

import android.graphics.BitmapFactory
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.asImageBitmap

internal actual fun decodePage(bytes: ByteArray): ImageBitmap {
    val bounds = BitmapFactory.Options().apply { inJustDecodeBounds = true }
    BitmapFactory.decodeByteArray(bytes, 0, bytes.size, bounds)
    val opts = BitmapFactory.Options().apply { inSampleSize = pageSampleSize(bounds.outWidth, bounds.outHeight) }
    val bitmap = BitmapFactory.decodeByteArray(bytes, 0, bytes.size, opts) ?: error("그림을 열지 못했어요")
    return bitmap.asImageBitmap()
}
