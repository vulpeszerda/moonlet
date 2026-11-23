package com.stellaforge.moonlet.ui.chat

import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.ui.sdui.RenderScope
import com.stellaforge.moonlet.ui.sdui.ServerSheet
import com.stellaforge.moonlet.ui.sdui.UiNode
import com.stellaforge.moonlet.ui.sdui.resolveUrl
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.theme.Radius
import com.stellaforge.moonlet.ui.theme.Space
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.contentOrNull

/*
 * 대화 답 안 UI 블록(렌더러 35, UX-286 — 집주인 결정 UP-292·293). 서버 chat_ui가 검사해 펼친 SDUI 노드를 기존 [UiNode]로 그리고,
 * 노드의 명령은 대화 화면 동작으로 잇는다: open_url → 링크 열기 · copy → 복사 · navigate → 앱 안 링크 · sheet → 바텀시트.
 * 대화 안 노드는 읽기용뿐이라(입력 노드는 서버가 막는다) 폼은 비워 둔다. 모르는 명령은 건너뛴다.
 */

/** 검사를 거친 UI 블록 하나. gallery 사진(누르면 open_url로 그 사진)은 앱 안 큰 사진 보기([ImageViewer])로 연다. */
@Composable
internal fun ChatUiBlock(node: JsonObject, open: OpenLink, onCopy: (String, String) -> Unit, modifier: Modifier = Modifier) {
    val base = LocalChatBase.current
    var sheet by remember { mutableStateOf<JsonObject?>(null) }
    var zoomed by remember { mutableStateOf<String?>(null) }
    val photos = remember(node) { photoUrls(node) }
    val scope = remember(node, base, open, onCopy) {
        RenderScope(
            baseUrl = base,
            form = mutableStateMapOf(),
            onCommands = { commands ->
                for (c in commands) when (c.str("type")) {
                    "open_url" -> c.str("url")?.let { url -> if (url in photos) zoomed = url else open(url) }
                    "copy" -> c.str("text")?.let { onCopy(it, c.str("message") ?: "복사했어요") }
                    "navigate" -> c.str("route")?.let { open(appLink(it, c["params"] as? JsonObject)) }
                    "sheet" -> sheet = c
                }
            },
            onEdit = { _, _ -> },
        )
    }
    Box(modifier.fillMaxWidth().testTag("chat-ui")) { UiNode(node, scope, Modifier.fillMaxWidth()) }
    sheet?.let { s -> ServerSheet(s, scope) { sheet = null } }
    zoomed?.let { url -> ImageViewer(resolveUrl(base, url), "사진", onOriginal = { open(url) }, onDismiss = { zoomed = null }) }
}

/** 흘러오는 중 아직 안 닫힌 블록(ui_wait): 64dp 자리 + "그리는 중…". 닫히면 서버가 ui 블록으로 바꿔 보낸다. */
@Composable
internal fun ChatUiWait(modifier: Modifier = Modifier) {
    val alpha by rememberInfiniteTransition().animateFloat(1f, 0.55f, infiniteRepeatable(tween(900), RepeatMode.Reverse))
    Box(modifier.fillMaxWidth().height(64.dp).alpha(alpha).background(MoonletTheme.colors.track, RoundedCornerShape(Radius.MD))
        .padding(horizontal = Space.MD).testTag("chat-ui-wait"), contentAlignment = Alignment.CenterStart) {
        Text("그리는 중…", style = MaterialTheme.typography.bodyMedium, color = MoonletTheme.colors.textMuted)
    }
}

/** navigate 명령 → 앱 안 링크(moonlet://<route>?k=v). 대화의 링크 열기가 그 화면을 연다(서버가 경로를 푼다 — ui/links.py). */
internal fun appLink(route: String, params: JsonObject?): String {
    val query = params?.entries?.mapNotNull { (k, v) -> (v as? JsonPrimitive)?.contentOrNull?.let { "$k=$it" } }.orEmpty()
    return "moonlet://$route" + if (query.isEmpty()) "" else "?" + query.joinToString("&")
}

/** 누르면 open_url로 자기 사진을 여는 image 노드의 주소들(gallery 템플릿) — 이 주소는 앱 안 큰 사진 보기로 연다. */
private fun photoUrls(node: JsonElement): Set<String> {
    val out = mutableSetOf<String>()
    fun walk(e: JsonElement) {
        when (e) {
            is JsonObject -> {
                val url = e.str("url")
                val click = e["click"] as? JsonObject
                if (e.str("type") == "image" && url != null && click?.str("type") == "open_url" && click.str("url") == url) out += url
                e.values.forEach(::walk)
            }
            is JsonArray -> e.forEach(::walk)
            else -> {}
        }
    }
    walk(node)
    return out
}

private fun JsonObject.str(key: String): String? = (this[key] as? JsonPrimitive)?.takeIf { it.isString }?.content
