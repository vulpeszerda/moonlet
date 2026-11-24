package com.stellaforge.moonlet.ui.sdui

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import com.stellaforge.moonlet.ui.theme.MoonletIcons
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.theme.Space
import kotlin.coroutines.cancellation.CancellationException
import kotlin.random.Random
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import coil3.compose.AsyncImage
import kotlin.io.encoding.Base64
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject

/** 고른 파일의 내용을 앞에서부터 조각으로 읽는다(LEADER-549 — 큰 동영상을 메모리에 통째로 올리지 않게). */
internal interface Chunks : AutoCloseable {
    /** 다음 조각(최대 [max]바이트). 끝이면 null. */
    fun next(max: Int): ByteArray?
}

/**
 * 기기에서 고른 사진(또는 [anyFile]일 때 파일, 동영상) 한 개. 내용은 [open]으로 그때 읽는다. size: 아는 전체 크기(모르면 null).
 */
internal class PickedImage(val name: String, val mime: String, val size: Long?, val open: () -> Chunks) {
    constructor(name: String, mime: String, bytes: ByteArray) : this(name, mime, bytes.size.toLong(), { bytes.chunks() })

    /** 통째로 읽는다 — 사진 미리보기, 나누지 않고 올릴 때. 조각을 다 읽은 뒤 한 번만 이어 붙인다(조각마다 앞을 다시 복사하지 않게, #585). */
    fun bytes(): ByteArray = open().use { c ->
        val parts = generateSequence { c.next(1 shl 20) }.toList()
        val out = ByteArray(parts.sumOf { it.size })
        var at = 0
        parts.forEach {
            it.copyInto(out, at)
            at += it.size
        }
        out
    }
}

/** 사진이면 미리보기 바이트를 화면 스레드 밖에서 읽는다(#585 — 큰 사진을 고른 순간 화면이 멈추지 않게). 사진이 아니거나 못 읽으면 null. */
internal suspend fun PickedImage.thumbBytes(): ByteArray? =
    if (!mime.startsWith("image/")) null else withContext(Dispatchers.Default) { runCatching { bytes() }.getOrNull() }

private fun ByteArray.chunks(): Chunks = object : Chunks {
    var at = 0
    override fun next(max: Int): ByteArray? = if (at >= size) null else copyOfRange(at, minOf(size, at + max)).also { at += it.size }
    override fun close() {}
}

/**
 * 사진 고르기 창을 여는 함수. 고를 수 없는 플랫폼(iOS·웹은 아직)은 null — 그러면 image_picker 노드는 fallback을 그린다.
 * max: 한 번에 고를 수 있는 개수. anyFile(렌더러 9, accept="any"): 사진뿐 아니라 아무 파일이나(모르는 형식은 octet-stream).
 * video: 사진 고르기에서 동영상도(그리핀 입력창, LEADER-549).
 */
@Composable
internal expect fun rememberImagePicker(
    max: Int, anyFile: Boolean = false, video: Boolean = false, onPicked: (List<PickedImage>) -> Unit,
): (() -> Unit)?

/** 카메라로 사진(video면 동영상)을 찍는 함수(LEADER-549). 카메라가 없는 플랫폼(데스크톱·iOS·웹)은 null — [+] 시트에서 타일을 숨긴다. */
@Composable
internal expect fun rememberCamera(video: Boolean, onTaken: (PickedImage) -> Unit): (() -> Unit)?

/** 일반 파일 모드에서 이름으로 알 수 없는 형식. */
internal const val OCTET_STREAM = "application/octet-stream"

/** 폼 값(서버로 올라가는 형식): [{"name", "mime", "data"(base64)}]. */
internal fun PickedImage.toJson(): JsonObject = buildJsonObject {
    put("name", JsonPrimitive(name))
    put("mime", JsonPrimitive(mime))
    put("data", JsonPrimitive(Base64.encode(bytes())))
}

internal fun mimeOf(name: String): String? = when (name.substringAfterLast('.', "").lowercase()) {
    "png" -> "image/png"
    "jpg", "jpeg" -> "image/jpeg"
    "gif" -> "image/gif"
    "webp" -> "image/webp"
    "heic" -> "image/heic"
    else -> null
}

/** 동영상 이름이면 그 형식(데스크톱 사진·동영상 고르기). */
internal fun videoMimeOf(name: String): String? = when (name.substringAfterLast('.', "").lowercase()) {
    "mp4", "m4v" -> "video/mp4"
    "mov" -> "video/quicktime"
    "webm" -> "video/webm"
    "mkv" -> "video/x-matroska"
    "3gp" -> "video/3gpp"
    else -> null
}

/** 일반 파일 모드의 형식: 사진·동영상 이름이면 그 형식, 흔한 글·문서 몇 가지, 그 밖은 octet-stream(서버·Claude는 이름으로 판단한다). */
internal fun fileMimeOf(name: String): String = mimeOf(name) ?: videoMimeOf(name) ?: when (name.substringAfterLast('.', "").lowercase()) {
    "txt", "md", "log", "csv", "py", "kt", "kts", "js", "ts", "sh", "toml", "yaml", "yml" -> "text/plain"
    "json" -> "application/json"
    "pdf" -> "application/pdf"
    "zip" -> "application/zip"
    else -> OCTET_STREAM
}

/** image_picker 노드의 지금 값(고른 것들). */
internal fun pickedOf(node: JsonObject, scope: RenderScope): List<JsonObject> {
    val id = node.str("id") ?: return emptyList()
    return (scope.form[id] as? JsonArray ?: node["value"] as? JsonArray ?: JsonArray(emptyList())).filterIsInstance<JsonObject>()
}

/** image_picker 노드의 고르기 창. 고른 것은 지금 값 뒤에 붙인다(max까지). 고를 수 없는 기기는 null. */
@Composable
internal fun rememberNodePicker(node: JsonObject, scope: RenderScope): (() -> Unit)? {
    val id = node.str("id") ?: return null
    val max = node.int("max") ?: 4
    val current = pickedOf(node, scope)
    return rememberImagePicker(max, anyFile = node.str("accept") == "any") { picked ->
        scope.onEdit(id, JsonArray((current + picked.map { it.toJson() }).take(max)))
    }
}

/** 고른 것 미리보기 + 빼기. 사진은 작은 그림, 그 밖의 파일은 이름 한 줄. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
internal fun PickedTiles(node: JsonObject, scope: RenderScope) {
    val id = node.str("id") ?: return
    val current = pickedOf(node, scope)
    if (current.isEmpty()) return
    val remove = { i: Int -> scope.onEdit(id, JsonArray(current.filterIndexed { j, _ -> j != i })) }
    FlowRow(verticalArrangement = Arrangement.Center) {
        current.forEachIndexed { i, item ->
            if (item.str("mime")?.startsWith("image/") == true) {
                val data = item.str("data").orEmpty()
                val bytes = remember(data) { runCatching { Base64.decode(data) }.getOrNull() }
                Box {
                    AsyncImage(
                        model = bytes,
                        contentDescription = item.str("name"),
                        modifier = Modifier.size(88.dp).clip(RoundedCornerShape(12.dp)),
                        contentScale = ContentScale.Crop,
                    )
                    TextButton(onClick = { remove(i) }, modifier = Modifier.align(Alignment.TopEnd)) { Text("빼기") }
                }
            } else {
                Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.testTag("picked-file")) {
                    Text("📎 ${item.str("name").orEmpty()}", style = MaterialTheme.typography.bodySmall, maxLines = 1,
                        overflow = TextOverflow.Ellipsis, modifier = Modifier.widthIn(max = 220.dp))
                    TextButton(onClick = { remove(i) }) { Text("빼기") }
                }
            }
        }
    }
}

/**
 * 렌더러 12 image_picker upload(그리핀 입력창): 고른(찍은) 파일을 그 자리에서 하나씩 서버 액션 [upload]로 맡기는 함수.
 * 사진·동영상 고르기, 파일 고르기, 카메라(LEADER-549)가 모두 이 함수로 넘긴다.
 * 맡기는 동안 자리는 {name, mime, key, uploading[, progress]}, 끝나면 {name, mime, key, file_id} — 보낼 때는 id만 간다(한 요청에 여러 파일을
 * 싣지 않으니 20개도 된다, LEADER-470). 실패한 자리는 뺀다(알림은 화면이 띄운다). 사진 미리보기는 [thumbs](key → 바이트)에 둔다.
 * 서버가 없으면(scope.upload == null, 시험·스냅샷) 예전처럼 base64를 폼에 둔다.
 */
@Composable
internal fun rememberAttach(node: JsonObject, scope: RenderScope, thumbs: MutableMap<String, ByteArray>): ((List<PickedImage>) -> Unit)? {
    val id = node.str("id") ?: return null
    val max = node.int("max") ?: 4
    val action = node.str("upload")
    val chunk = node.int("chunk")
    val co = rememberCoroutineScope()
    return attach@{ picked ->
        val current = pickedOf(node, scope)
        val take = picked.take((max - current.size).coerceAtLeast(0))
        val upload = scope.upload
        if (action == null || upload == null) {
            scope.onEdit(id, JsonArray(current + take.map { it.toJson() }))
            return@attach
        }
        val slots = take.map { p -> p to Random.nextLong().toULong().toString(36) }
        co.launch { for ((p, key) in slots) p.thumbBytes()?.let { thumbs[key] = it } }
        scope.onEdit(id, JsonArray(current + slots.map { (p, key) ->
            buildJsonObject {
                put("name", JsonPrimitive(p.name)); put("mime", JsonPrimitive(p.mime))
                put("key", JsonPrimitive(key)); put("uploading", JsonPrimitive(true))
            }
        }))
        // 자리 하나를 바꾼다(null = 뺀다). 사람이 이미 뺀 자리는 그대로 없다.
        fun edit(key: String, change: (JsonObject) -> JsonObject?) =
            scope.onEdit(id, JsonArray(pickedOf(node, scope).mapNotNull { if (it.str("key") == key) change(it) else it }))
        co.launch {
            for ((p, key) in slots) { // 하나씩 — 큰 파일 여럿을 한꺼번에 올려 연결을 막지 않게
                val got = try {
                    uploadFile(p, chunk, alive = { pickedOf(node, scope).any { it.str("key") == key } },
                        progress = { pct -> edit(key) { JsonObject(it + ("progress" to JsonPrimitive(pct))) } }) { upload(action, id, it) }
                } catch (e: CancellationException) {
                    throw e
                } catch (_: Exception) {
                    null // 파일을 읽지 못함 — 자리를 뺀다
                }
                edit(key) { item -> got?.let { JsonObject(item - "uploading" - "progress" + ("file_id" to JsonPrimitive(it))) } }
            }
        }
    }
}

/**
 * 파일 하나를 맡기고 file_id를 돌려준다(실패하면 null). [chunk]가 있으면(LEADER-549 — 큰 동영상) 그만큼씩 읽어서
 * 첫 조각은 {name, mime, size, data}, 다음 조각부터는 {name, mime, file_id, data}로 보낸다. 한 요청은 늘 조각 하나라
 * 메모리에 파일을 통째로 올리지 않고, Cloudflare 요청 한도(100MB)에도 걸리지 않는다. 없으면(옛 서버) 통째로 한 번에.
 * [alive]가 false가 되면(사람이 뺐다) 멈춘다. [progress]: 보낸 비율 0~100(크기를 알고 조각이 둘 이상일 때).
 */
internal suspend fun uploadFile(
    p: PickedImage,
    chunk: Int?,
    alive: () -> Boolean = { true },
    progress: (Int) -> Unit = {},
    send: suspend (JsonObject) -> JsonObject?,
): String? {
    if (chunk == null || chunk <= 0) return send(withContext(Dispatchers.Default) { p.toJson() })?.str("file_id")
    return withContext(Dispatchers.Default) { p.open() }.use { c ->
        var fileId: String? = null
        var sent = 0L
        while (true) {
            // 빈 파일도 한 번은 보낸다 — 서버가 "파일을 읽지 못했어요"를 알려 준다.
            val part = withContext(Dispatchers.Default) { c.next(chunk) } ?: if (fileId == null) ByteArray(0) else break
            if (!alive()) return null
            val data = withContext(Dispatchers.Default) { Base64.encode(part) }
            fileId = send(buildJsonObject {
                put("name", JsonPrimitive(p.name)); put("mime", JsonPrimitive(p.mime))
                if (fileId == null) p.size?.let { put("size", JsonPrimitive(it)) } else put("file_id", JsonPrimitive(fileId))
                put("data", JsonPrimitive(data))
            })?.str("file_id") ?: return null
            sent += part.size
            val total = p.size ?: 0
            if (total > chunk) progress((sent * 100 / total).toInt().coerceIn(0, 100))
            if (part.isEmpty()) break
        }
        fileId
    }
}

/** 첨부 자리 하나가 아직 올라가는 중인가. */
internal fun JsonObject.uploading(): Boolean = bool("uploading") == true

/**
 * 입력창 위 붙인 파일 줄(LEADER-472): 사진은 작은 그림, 그 밖은 파일 칩(이름·형식). 칩마다 [✕]로 하나씩 뺀다.
 * 올리는 중인 자리에는 도는 표시, 줄 위에 "올리는 중 k/n".
 */
@Composable
internal fun AttachmentStrip(node: JsonObject, scope: RenderScope, thumbs: Map<String, ByteArray>, modifier: Modifier = Modifier) {
    val id = node.str("id") ?: return
    val items = pickedOf(node, scope)
    AttachmentRow(attachedFiles(items, thumbs), { i -> scope.onEdit(id, JsonArray(items.filterIndexed { j, _ -> j != i })) }, modifier)
}

/**
 * 입력창에 붙인 파일 하나(SDUI image_picker 값과 네이티브 그리핀 입력창이 같이 쓴다, LEADER-704).
 * [thumb]: 사진 미리보기 바이트. [fileId]: 맡겨서 받은 id(보낼 때 이것만 간다). [progress]: 나눠 올리는 큰 파일의 올린 비율.
 */
internal data class ComposerFile(
    val key: String,
    val name: String,
    val mime: String,
    val uploading: Boolean = false,
    val progress: Int? = null,
    val thumb: ByteArray? = null,
    val fileId: String? = null,
)

/** image_picker 값([{name, mime, key?, uploading?, progress?, data?}]) → 붙인 파일. 사진 미리보기는 [thumbs](key → 바이트) 또는 data. */
@Composable
internal fun attachedFiles(items: List<JsonObject>, thumbs: Map<String, ByteArray>): List<ComposerFile> = items.mapIndexed { i, item ->
    val bytes = remember(item) { item.str("key")?.let { thumbs[it] } ?: item.str("data")?.let { runCatching { Base64.decode(it) }.getOrNull() } }
    ComposerFile(item.str("key") ?: "#$i", item.str("name").orEmpty(), item.str("mime").orEmpty(), item.uploading(),
        item.int("progress"), bytes, item.str("file_id"))
}

/**
 * 입력창 위 붙인 파일 줄(LEADER-472): 사진은 작은 그림, 그 밖은 파일 칩(이름·형식). 칩마다 [✕]로 하나씩 뺀다.
 * 올리는 중인 자리에는 도는 표시, 줄 위에 "올리는 중 k/n".
 */
@Composable
internal fun AttachmentRow(items: List<ComposerFile>, onRemove: (Int) -> Unit, modifier: Modifier = Modifier) {
    if (items.isEmpty()) return
    val c = MoonletTheme.colors
    val remove = onRemove
    Column(modifier) {
        val busy = items.count { it.uploading }
        if (busy > 0) {
            Text("올리는 중 ${items.size - busy}/${items.size}", style = MaterialTheme.typography.labelSmall, color = c.textMuted,
                modifier = Modifier.padding(bottom = Space.XS).testTag("upload-progress"))
        }
        Row(Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(Space.SM)) {
            items.forEachIndexed { i, item ->
                val name = item.name
                val image = item.mime.startsWith("image/")
                val bytes = item.thumb
                Box(Modifier.testTag("attachment")) {
                    if (image && bytes != null) {
                        AsyncImage(bytes, contentDescription = name, contentScale = ContentScale.Crop,
                            modifier = Modifier.size(56.dp).clip(RoundedCornerShape(12.dp)))
                    } else {
                        Row(Modifier.height(56.dp).widthIn(max = 200.dp).background(c.text.copy(alpha = 0.08f), RoundedCornerShape(12.dp))
                            .padding(horizontal = Space.SM), verticalAlignment = Alignment.CenterVertically) {
                            // 올리는 중이면 파일 아이콘 자리에 도는 표시. 동영상은 동영상 아이콘(LEADER-549)
                            val video = item.mime.startsWith("video/")
                            if (item.uploading) CircularProgressIndicator(Modifier.size(20.dp), color = c.accent, strokeWidth = 2.dp)
                            else Icon(if (video) MoonletIcons.Video else MoonletIcons.File, contentDescription = null, tint = c.textMuted, modifier = Modifier.size(20.dp))
                            Spacer(Modifier.width(Space.SM))
                            Column(Modifier.padding(end = Space.MD)) {
                                Text(name, style = MaterialTheme.typography.labelMedium, color = c.text, maxLines = 1, overflow = TextOverflow.Ellipsis)
                                // 나눠 올리는 큰 파일은 형식 대신 올린 비율
                                val kind = name.substringAfterLast('.', "").uppercase().ifEmpty { "파일" }
                                Text(item.progress?.takeIf { item.uploading }?.let { "$kind · $it%" } ?: kind,
                                    style = MaterialTheme.typography.labelSmall, color = c.textMuted)
                            }
                        }
                    }
                    if (item.uploading && image && bytes != null) {
                        CircularProgressIndicator(Modifier.align(Alignment.Center).size(20.dp), color = c.accent, strokeWidth = 2.dp)
                    }
                    Box(Modifier.align(Alignment.TopEnd).padding(2.dp).size(20.dp).clip(CircleShape).background(c.bg.copy(alpha = 0.8f))
                        .clickable { remove(i) }.testTag("attachment-remove"), contentAlignment = Alignment.Center) {
                        Icon(MoonletIcons.Close, contentDescription = "빼기", tint = c.text, modifier = Modifier.size(14.dp))
                    }
                }
            }
        }
    }
}

/** image_picker 노드(렌더러 2, accept="any"는 9): 고른 것 미리보기와 빼기, "사진 붙이기" 버튼. */
@Composable
internal fun UiImagePicker(node: JsonObject, scope: RenderScope, modifier: Modifier) {
    node.str("id") ?: return
    val max = node.int("max") ?: 4
    val pick = rememberNodePicker(node, scope)
    if (pick == null) {
        node.obj("fallback")?.let { UiNode(it, scope, modifier) }
        return
    }
    Column(modifier.common(node, scope)) {
        PickedTiles(node, scope)
        if (pickedOf(node, scope).size < max) {
            OutlinedButton(onClick = pick) { Text(node.str("label") ?: "사진 붙이기") }
        }
    }
}
