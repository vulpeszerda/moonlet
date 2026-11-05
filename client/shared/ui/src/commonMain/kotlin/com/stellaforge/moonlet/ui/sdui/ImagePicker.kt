package com.stellaforge.moonlet.ui.sdui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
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
