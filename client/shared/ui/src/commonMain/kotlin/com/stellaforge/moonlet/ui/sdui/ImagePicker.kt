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
import kotlin.random.Random
import kotlinx.coroutines.launch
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

/** 기기에서 고른 사진(또는 [anyFile]일 때 파일) 한 개. */
internal class PickedImage(val name: String, val mime: String, val bytes: ByteArray)

/**
 * 사진 고르기 창을 여는 함수. 고를 수 없는 플랫폼(iOS·웹은 아직)은 null — 그러면 image_picker 노드는 fallback을 그린다.
 * max: 한 번에 고를 수 있는 개수. anyFile(렌더러 9, accept="any"): 사진뿐 아니라 아무 파일이나(모르는 형식은 octet-stream).
 */
@Composable
internal expect fun rememberImagePicker(max: Int, anyFile: Boolean = false, onPicked: (List<PickedImage>) -> Unit): (() -> Unit)?

/** 일반 파일 모드에서 이름으로 알 수 없는 형식. */
internal const val OCTET_STREAM = "application/octet-stream"

/** 폼 값(서버로 올라가는 형식): [{"name", "mime", "data"(base64)}]. */
internal fun PickedImage.toJson(): JsonObject = buildJsonObject {
    put("name", JsonPrimitive(name))
    put("mime", JsonPrimitive(mime))
    put("data", JsonPrimitive(Base64.encode(bytes)))
}

internal fun mimeOf(name: String): String? = when (name.substringAfterLast('.', "").lowercase()) {
    "png" -> "image/png"
    "jpg", "jpeg" -> "image/jpeg"
    "gif" -> "image/gif"
    "webp" -> "image/webp"
    "heic" -> "image/heic"
    else -> null
}

/** 일반 파일 모드의 형식: 사진 이름이면 그 형식, 흔한 글·문서 몇 가지, 그 밖은 octet-stream(서버·Claude는 이름으로 판단한다). */
internal fun fileMimeOf(name: String): String = mimeOf(name) ?: when (name.substringAfterLast('.', "").lowercase()) {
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
 * 렌더러 12 image_picker upload(그리핀 입력창): 고른 파일을 그 자리에서 하나씩 서버 액션 [upload]로 맡긴다.
 * 맡기는 동안 자리는 {name, mime, key, uploading}, 끝나면 {name, mime, key, file_id} — 보낼 때는 id만 간다(한 요청에 여러 파일을
 * 싣지 않으니 20개도 된다, LEADER-470). 실패한 자리는 뺀다(알림은 화면이 띄운다). 사진 미리보기는 [thumbs](key → 바이트)에 둔다.
 * 서버가 없으면(scope.upload == null, 시험·스냅샷) 예전처럼 base64를 폼에 둔다. anyFile: false = 사진 고르기, true = 파일 고르기.
 */
@Composable
internal fun rememberUploadPicker(node: JsonObject, scope: RenderScope, thumbs: MutableMap<String, ByteArray>, anyFile: Boolean): (() -> Unit)? {
    val id = node.str("id") ?: return null
    val max = node.int("max") ?: 4
    val action = node.str("upload")
    val co = rememberCoroutineScope()
    return rememberImagePicker(max, anyFile) { picked ->
        val current = pickedOf(node, scope)
        val take = picked.take((max - current.size).coerceAtLeast(0))
        val upload = scope.upload
        if (action == null || upload == null) {
            scope.onEdit(id, JsonArray(current + take.map { it.toJson() }))
            return@rememberImagePicker
        }
        val slots = take.map { p ->
            val key = Random.nextLong().toULong().toString(36)
            if (p.mime.startsWith("image/")) thumbs[key] = p.bytes
            p to buildJsonObject {
                put("name", JsonPrimitive(p.name)); put("mime", JsonPrimitive(p.mime))
                put("key", JsonPrimitive(key)); put("uploading", JsonPrimitive(true))
            }
        }
        scope.onEdit(id, JsonArray(current + slots.map { it.second }))
        co.launch {
            for ((p, slot) in slots) { // 하나씩 — 큰 파일 여럿을 한꺼번에 올려 연결을 막지 않게
                val got = upload(action, id, p.toJson())?.str("file_id")
                val key = slot.str("key")
                val now = pickedOf(node, scope).filter { it.str("key") != key || got != null } // 빼 버렸으면 그대로 없다
                scope.onEdit(id, JsonArray(now.map { item ->
                    if (item.str("key") != key) item
                    else buildJsonObject { item.forEach { (k, v) -> if (k != "uploading") put(k, v) }; put("file_id", JsonPrimitive(got!!)) }
                }))
            }
        }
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
    if (items.isEmpty()) return
    val c = MoonletTheme.colors
    val remove = { i: Int -> scope.onEdit(id, JsonArray(items.filterIndexed { j, _ -> j != i })) }
    Column(modifier) {
        val busy = items.count { it.uploading() }
        if (busy > 0) {
            Text("올리는 중 ${items.size - busy}/${items.size}", style = MaterialTheme.typography.labelSmall, color = c.textMuted,
                modifier = Modifier.padding(bottom = Space.XS).testTag("upload-progress"))
        }
        Row(Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(Space.SM)) {
            items.forEachIndexed { i, item ->
                val name = item.str("name").orEmpty()
                val image = item.str("mime")?.startsWith("image/") == true
                val bytes = remember(item) { item.str("key")?.let { thumbs[it] } ?: item.str("data")?.let { runCatching { Base64.decode(it) }.getOrNull() } }
                Box(Modifier.testTag("attachment")) {
                    if (image && bytes != null) {
                        AsyncImage(bytes, contentDescription = name, contentScale = ContentScale.Crop,
                            modifier = Modifier.size(56.dp).clip(RoundedCornerShape(12.dp)))
                    } else {
                        Row(Modifier.height(56.dp).widthIn(max = 200.dp).background(c.text.copy(alpha = 0.08f), RoundedCornerShape(12.dp))
                            .padding(horizontal = Space.SM), verticalAlignment = Alignment.CenterVertically) {
                            // 올리는 중이면 파일 아이콘 자리에 도는 표시
                            if (item.uploading()) CircularProgressIndicator(Modifier.size(20.dp), color = c.accent, strokeWidth = 2.dp)
                            else Icon(MoonletIcons.File, contentDescription = null, tint = c.textMuted, modifier = Modifier.size(20.dp))
                            Spacer(Modifier.width(Space.SM))
                            Column(Modifier.padding(end = Space.MD)) {
                                Text(name, style = MaterialTheme.typography.labelMedium, color = c.text, maxLines = 1, overflow = TextOverflow.Ellipsis)
                                Text(name.substringAfterLast('.', "").uppercase().ifEmpty { "파일" }, style = MaterialTheme.typography.labelSmall, color = c.textMuted)
                            }
                        }
                    }
                    if (item.uploading() && image && bytes != null) {
                        CircularProgressIndicator(Modifier.align(Alignment.Center).size(20.dp), color = c.accent, strokeWidth = 2.dp)
                    }
                    Box(Modifier.align(Alignment.TopEnd).padding(2.dp).size(20.dp).background(c.bg.copy(alpha = 0.8f), CircleShape)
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
    Column(modifier.common(node, scope.onCommands)) {
        PickedTiles(node, scope)
        if (pickedOf(node, scope).size < max) {
            OutlinedButton(onClick = pick) { Text(node.str("label") ?: "사진 붙이기") }
        }
    }
}
