package com.stellaforge.moonlet.ui.sdui

import android.content.ContentResolver
import android.net.Uri
import android.provider.OpenableColumns
import android.webkit.MimeTypeMap
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.runtime.Composable
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.mutableStateOf
import androidx.compose.ui.platform.LocalContext
import androidx.core.content.FileProvider
import java.io.File
import java.io.InputStream

/**
 * 시스템 사진 선택기(권한 없이 고른 사진만 읽는다). video면 동영상도 고른다(LEADER-549). anyFile이면 시스템 파일 선택기(문서 열기)로 아무 파일이나.
 * 내용은 여기서 읽지 않는다 — 올릴 때 조각으로 읽는다(큰 동영상을 메모리에 통째로 올리지 않게).
 */
@Composable
internal actual fun rememberImagePicker(max: Int, anyFile: Boolean, video: Boolean, onPicked: (List<PickedImage>) -> Unit): (() -> Unit)? {
    val resolver = LocalContext.current.contentResolver
    val callback = rememberUpdatedState(onPicked)
    val photos = rememberLauncherForActivityResult(ActivityResultContracts.PickMultipleVisualMedia(max.coerceAtLeast(2))) { uris ->
        val picked = uris.take(max).mapIndexedNotNull { i, uri ->
            val mime = resolver.getType(uri)?.takeIf { it.startsWith("image/") || (video && it.startsWith("video/")) } ?: return@mapIndexedNotNull null
            val ext = MimeTypeMap.getSingleton().getExtensionFromMimeType(mime) ?: mime.substringAfter('/')
            val name = if (mime.startsWith("video/")) displayName(resolver, uri) ?: "video-${i + 1}.$ext" else "image-${i + 1}.$ext"
            picked(resolver, uri, name, mime)
        }
        if (picked.isNotEmpty()) callback.value(picked)
    }
    val files = rememberLauncherForActivityResult(ActivityResultContracts.OpenMultipleDocuments()) { uris ->
        val picked = uris.take(max).mapIndexed { i, uri ->
            val name = displayName(resolver, uri) ?: "file-${i + 1}"
            picked(resolver, uri, name, resolver.getType(uri) ?: fileMimeOf(name))
        }
        if (picked.isNotEmpty()) callback.value(picked)
    }
    return if (anyFile) {
        { files.launch(arrayOf("*/*")) }
    } else {
        val kind = if (video) ActivityResultContracts.PickVisualMedia.ImageAndVideo else ActivityResultContracts.PickVisualMedia.ImageOnly
        { photos.launch(PickVisualMediaRequest(kind)) }
    }
}

/**
 * 카메라 앱으로 사진(또는 동영상)을 찍는다(LEADER-549). 찍은 것은 앱 캐시의 camera 폴더에 두고(갤러리에 남기지 않는다),
 * FileProvider(앱 매니페스트의 `<패키지>.camera`)로 카메라 앱에 쓸 자리를 준다. CAMERA 권한을 선언하지 않았으므로 권한 창 없이 연다.
 * 카메라 앱이 떠 있는 동안 Moonlet 화면이 다시 만들어져도 찍을 자리를 잊지 않게 경로를 저장해 둔다.
 */
@Composable
internal actual fun rememberCamera(video: Boolean, onTaken: (PickedImage) -> Unit): (() -> Unit)? {
    val context = LocalContext.current
    val callback = rememberUpdatedState(onTaken)
    val pending = rememberSaveable { mutableStateOf<String?>(null) }
    val done = { _: Boolean ->
        // 카메라 앱에 따라 찍고도 실패로 돌려주는 일이 있어, 결과 대신 파일이 채워졌는지로 본다.
        pending.value?.let(::File)?.takeIf { it.length() > 0 }?.let { f ->
            callback.value(PickedImage(f.name, if (video) "video/mp4" else "image/jpeg", f.length()) { f.inputStream().chunks() })
        }
        pending.value = null
    }
    val photo = rememberLauncherForActivityResult(ActivityResultContracts.TakePicture(), done)
    val movie = rememberLauncherForActivityResult(ActivityResultContracts.CaptureVideo(), done)
    return launch@{
        val dir = File(context.cacheDir, "camera").apply { mkdirs() }
        // 하루 지난 촬영 파일은 지운다(나이로만 — 아직 올리는 중인 방금 찍은 것은 남는다).
        val old = System.currentTimeMillis() - 24 * 3600 * 1000L
        dir.listFiles()?.filter { it.lastModified() < old }?.forEach { it.delete() }
        val stamp = java.text.SimpleDateFormat("yyyyMMdd-HHmmss", java.util.Locale.US).format(java.util.Date())
        val file = File(dir, if (video) "VID_$stamp.mp4" else "IMG_$stamp.jpg")
        val uri = FileProvider.getUriForFile(context, "${context.packageName}.camera", file)
        pending.value = file.path
        runCatching { if (video) movie.launch(uri) else photo.launch(uri) }.onFailure { pending.value = null }
    }
}

private fun picked(resolver: ContentResolver, uri: Uri, name: String, mime: String) =
    PickedImage(name, mime, size(resolver, uri)) { resolver.openInputStream(uri)?.chunks() ?: error("열 수 없어요") }

/** 열린 파일을 조각으로 읽는다. */
private fun InputStream.chunks(): Chunks = object : Chunks {
    override fun next(max: Int): ByteArray? {
        val buf = ByteArray(max)
        var n = 0
        while (n < max) {
            val got = read(buf, n, max - n)
            if (got < 0) break
            n += got
        }
        return if (n == 0) null else if (n == max) buf else buf.copyOf(n)
    }

    override fun close() = this@chunks.close()
}

/** 고른 문서의 원래 파일 이름(문서 제공자가 알려 주는 표시 이름). */
private fun displayName(resolver: ContentResolver, uri: Uri): String? = column(resolver, uri, OpenableColumns.DISPLAY_NAME)?.takeIf { it.isNotBlank() }

/** 고른 파일의 크기(모르면 null) — 서버가 한도를 넘는 동영상을 올리기 전에 거절하게. */
private fun size(resolver: ContentResolver, uri: Uri): Long? = column(resolver, uri, OpenableColumns.SIZE)?.toLongOrNull()

private fun column(resolver: ContentResolver, uri: Uri, name: String): String? = runCatching {
    resolver.query(uri, arrayOf(name), null, null, null)?.use { c ->
        if (c.moveToFirst() && !c.isNull(0)) c.getString(0) else null
    }
}.getOrNull()
