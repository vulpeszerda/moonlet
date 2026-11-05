package com.stellaforge.moonlet.ui.sdui

import androidx.compose.runtime.Composable
import androidx.compose.runtime.rememberUpdatedState
import java.awt.FileDialog
import java.awt.Frame

/** 데스크톱: 운영체제 파일 열기 창에서 사진 파일을 고른다. anyFile이면 아무 파일이나. */
@Composable
internal actual fun rememberImagePicker(max: Int, anyFile: Boolean, onPicked: (List<PickedImage>) -> Unit): (() -> Unit)? {
    val callback = rememberUpdatedState(onPicked)
    return {
        val dialog = FileDialog(null as Frame?, if (anyFile) "파일 고르기" else "사진 고르기", FileDialog.LOAD).apply {
            isMultipleMode = true
            if (!anyFile) setFilenameFilter { _, name -> mimeOf(name) != null }
        }
        dialog.isVisible = true
        val picked = dialog.files.take(max).mapNotNull { file ->
            val mime = (if (anyFile) fileMimeOf(file.name) else mimeOf(file.name)) ?: return@mapNotNull null
            PickedImage(file.name, mime, runCatching { file.readBytes() }.getOrNull() ?: return@mapNotNull null)
        }
        if (picked.isNotEmpty()) callback.value(picked)
    }
}
