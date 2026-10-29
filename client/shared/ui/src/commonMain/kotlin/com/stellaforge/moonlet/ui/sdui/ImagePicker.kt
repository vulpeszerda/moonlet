package com.stellaforge.moonlet.ui.sdui

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.unit.dp
import coil3.compose.AsyncImage
import kotlin.io.encoding.Base64
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject

/** 기기에서 고른 사진 한 장. */
internal class PickedImage(val name: String, val mime: String, val bytes: ByteArray)

/**
 * 사진 고르기 창을 여는 함수. 고를 수 없는 플랫폼(iOS·웹은 아직)은 null — 그러면 image_picker 노드는 fallback을 그린다.
 * max: 한 번에 고를 수 있는 장 수.
 */
@Composable
internal expect fun rememberImagePicker(max: Int, onPicked: (List<PickedImage>) -> Unit): (() -> Unit)?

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

/** image_picker 노드(렌더러 2): 고른 사진 미리보기와 빼기, "사진 붙이기" 버튼. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
internal fun UiImagePicker(node: JsonObject, scope: RenderScope, modifier: Modifier) {
    val id = node.str("id") ?: return
    val max = node.int("max") ?: 4
    val current = (scope.form[id] as? JsonArray ?: node["value"] as? JsonArray ?: JsonArray(emptyList())).filterIsInstance<JsonObject>()
    val pick = rememberImagePicker(max) { picked ->
        scope.onEdit(id, JsonArray((current + picked.map { it.toJson() }).take(max)))
    }
    if (pick == null) {
        node.obj("fallback")?.let { UiNode(it, scope, modifier) }
        return
    }
    Column(modifier.common(node, scope.onCommands)) {
        if (current.isNotEmpty()) {
            FlowRow {
                current.forEachIndexed { i, image ->
                    val data = image.str("data").orEmpty()
                    val bytes = remember(data) { runCatching { Base64.decode(data) }.getOrNull() }
                    Box {
                        AsyncImage(
                            model = bytes,
                            contentDescription = image.str("name"),
                            modifier = Modifier.size(88.dp).clip(RoundedCornerShape(12.dp)),
                            contentScale = ContentScale.Crop,
                        )
                        TextButton(
                            onClick = { scope.onEdit(id, JsonArray(current.filterIndexed { j, _ -> j != i })) },
                            modifier = Modifier.align(Alignment.TopEnd),
                        ) { Text("빼기") }
                    }
                }
            }
        }
        if (current.size < max) {
            OutlinedButton(onClick = pick) { Text(node.str("label") ?: "사진 붙이기") }
        }
    }
}
