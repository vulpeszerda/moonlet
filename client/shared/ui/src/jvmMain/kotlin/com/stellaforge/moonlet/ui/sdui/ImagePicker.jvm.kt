package com.stellaforge.moonlet.ui.sdui

import androidx.compose.runtime.Composable
import androidx.compose.runtime.rememberUpdatedState
import java.awt.FileDialog
import java.awt.Frame

/** 데스크톱: 운영체제 파일 열기 창에서 사진 파일을 고른다. */
@Composable
internal actual fun rememberImagePicker(max: Int, onPicked: (List<PickedImage>) -> Unit): (() -> Unit)? {
    val callback = rememberUpdatedState(onPicked)
    return {
        val dialog = FileDialog(null as Frame?, "사진 고르기", FileDialog.LOAD).apply {
            isMultipleMode = true
            setFilenameFilter { _, name -> mimeOf(name) != null }
        }
        dialog.isVisible = true
        val images = dialog.files.take(max).mapNotNull { file ->
            val mime = mimeOf(file.name) ?: return@mapNotNull null
            PickedImage(file.name, mime, runCatching { file.readBytes() }.getOrNull() ?: return@mapNotNull null)
        }
        if (images.isNotEmpty()) callback.value(images)
    }
}
