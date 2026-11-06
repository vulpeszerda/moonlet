package com.stellaforge.moonlet.ui.sdui

import androidx.compose.runtime.Composable
import androidx.compose.runtime.rememberUpdatedState
import java.awt.FileDialog
import java.awt.Frame
import java.io.File

/** 데스크톱: 운영체제 파일 열기 창에서 사진 파일(video면 동영상도)을 고른다. anyFile이면 아무 파일이나. 내용은 올릴 때 조각으로 읽는다. */
@Composable
internal actual fun rememberImagePicker(max: Int, anyFile: Boolean, video: Boolean, onPicked: (List<PickedImage>) -> Unit): (() -> Unit)? {
    val callback = rememberUpdatedState(onPicked)
    return {
        val media = { name: String -> mimeOf(name) ?: videoMimeOf(name)?.takeIf { video } }
        val dialog = FileDialog(null as Frame?, if (anyFile) "파일 고르기" else if (video) "사진·동영상 고르기" else "사진 고르기", FileDialog.LOAD).apply {
            isMultipleMode = true
            if (!anyFile) setFilenameFilter { _, name -> media(name) != null }
        }
        dialog.isVisible = true
        val picked = dialog.files.take(max).mapNotNull { file ->
            val mime = (if (anyFile) fileMimeOf(file.name) else media(file.name)) ?: return@mapNotNull null
            file.takeIf { it.canRead() }?.let { PickedImage(it.name, mime, it.length()) { it.chunks() } }
        }
        if (picked.isNotEmpty()) callback.value(picked)
    }
}

/** 데스크톱에는 카메라 메뉴가 없다(LEADER-549) — [+] 시트는 사진·동영상 고르기와 파일 고르기만 보인다. */
@Composable
internal actual fun rememberCamera(video: Boolean, onTaken: (PickedImage) -> Unit): (() -> Unit)? = null

private fun File.chunks(): Chunks {
    val input = inputStream()
    return object : Chunks {
        override fun next(max: Int): ByteArray? = input.readNBytes(max).takeIf { it.isNotEmpty() }
        override fun close() = input.close()
    }
}
