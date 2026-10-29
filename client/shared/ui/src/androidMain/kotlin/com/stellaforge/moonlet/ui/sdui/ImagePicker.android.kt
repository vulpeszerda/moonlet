package com.stellaforge.moonlet.ui.sdui

import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.runtime.Composable
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.ui.platform.LocalContext

/** 시스템 사진 선택기(권한 없이 고른 사진만 읽는다). */
@Composable
internal actual fun rememberImagePicker(max: Int, onPicked: (List<PickedImage>) -> Unit): (() -> Unit)? {
    val resolver = LocalContext.current.contentResolver
    val callback = rememberUpdatedState(onPicked)
    val launcher = rememberLauncherForActivityResult(ActivityResultContracts.PickMultipleVisualMedia(max.coerceAtLeast(2))) { uris ->
        val images = uris.take(max).mapIndexedNotNull { i, uri ->
            val mime = resolver.getType(uri)?.takeIf { it.startsWith("image/") } ?: return@mapIndexedNotNull null
            val bytes = runCatching { resolver.openInputStream(uri)?.use { it.readBytes() } }.getOrNull() ?: return@mapIndexedNotNull null
            PickedImage("image-${i + 1}.${mime.substringAfter('/')}", mime, bytes)
        }
        if (images.isNotEmpty()) callback.value(images)
    }
    return { launcher.launch(PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageOnly)) }
}
