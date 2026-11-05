package com.stellaforge.moonlet.ui.sdui

import android.content.ContentResolver
import android.net.Uri
import android.provider.OpenableColumns
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.runtime.Composable
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.ui.platform.LocalContext

/** 시스템 사진 선택기(권한 없이 고른 사진만 읽는다). anyFile이면 시스템 파일 선택기(문서 열기)로 아무 파일이나. */
@Composable
internal actual fun rememberImagePicker(max: Int, anyFile: Boolean, onPicked: (List<PickedImage>) -> Unit): (() -> Unit)? {
    val resolver = LocalContext.current.contentResolver
    val callback = rememberUpdatedState(onPicked)
    val photos = rememberLauncherForActivityResult(ActivityResultContracts.PickMultipleVisualMedia(max.coerceAtLeast(2))) { uris ->
        val images = uris.take(max).mapIndexedNotNull { i, uri ->
            val mime = resolver.getType(uri)?.takeIf { it.startsWith("image/") } ?: return@mapIndexedNotNull null
            val bytes = runCatching { resolver.openInputStream(uri)?.use { it.readBytes() } }.getOrNull() ?: return@mapIndexedNotNull null
            PickedImage("image-${i + 1}.${mime.substringAfter('/')}", mime, bytes)
        }
        if (images.isNotEmpty()) callback.value(images)
    }
    val files = rememberLauncherForActivityResult(ActivityResultContracts.OpenMultipleDocuments()) { uris ->
        val picked = uris.take(max).mapIndexedNotNull { i, uri ->
            val name = displayName(resolver, uri) ?: "file-${i + 1}"
            val bytes = runCatching { resolver.openInputStream(uri)?.use { it.readBytes() } }.getOrNull() ?: return@mapIndexedNotNull null
            PickedImage(name, resolver.getType(uri) ?: fileMimeOf(name), bytes)
        }
        if (picked.isNotEmpty()) callback.value(picked)
    }
    return if (anyFile) {
        { files.launch(arrayOf("*/*")) }
    } else {
        { photos.launch(PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageOnly)) }
    }
}

/** 고른 문서의 원래 파일 이름(문서 제공자가 알려 주는 표시 이름). */
private fun displayName(resolver: ContentResolver, uri: Uri): String? = runCatching {
    resolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)?.use { c ->
        if (c.moveToFirst()) c.getString(0) else null
    }
}.getOrNull()?.takeIf { it.isNotBlank() }
