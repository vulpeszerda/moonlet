package com.stellaforge.moonlet.core.ui

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive

/**
 * SDUI 부분 갱신(렌더러 21, 설계 AR-41 — 서버 ui/delta.py와 짝).
 * 서버는 key가 있는 노드에 내용 지문 `h`를 붙인다. 앱은 같은 화면을 다시 받을 때 가진 노드를 `have {key: h}`로 보내고,
 * 서버는 같은 노드를 `{"type":"same","key":…}`로 돌려준다. 앱은 그 자리를 가진 노드로 채워 화면을 완성한다.
 * key를 보는 자리는 화면 body의 노드와 그 아래 children 안뿐이다(서버와 같다 — fallback·명령 안은 보지 않는다).
 */

/** 서버가 받는 have 개수 한도(ScreenGet.have). 넘으면 위(본문 줄)부터 이만큼만 보낸다 — 못 보낸 노드는 내용째 온다. */
const val HAVE_MAX = 2000

/** [screen]이 가진 key 노드 → 지문. 본문 줄부터, 그다음 그 안의 자식 순서(넓이 우선)로 [HAVE_MAX]개까지. */
fun haveOf(screen: UiScreen): Map<String, String> {
    val out = LinkedHashMap<String, String>()
    var level: List<JsonObject> = screen.body
    while (level.isNotEmpty() && out.size < HAVE_MAX) {
        for (node in level) {
            val key = node.textOf("key") ?: continue
            val h = node.textOf("h") ?: continue
            out[key] = h
            if (out.size >= HAVE_MAX) break
        }
        level = level.flatMap { it.kids() }
    }
    return out
}

/** [next]의 same 노드를 [prev]가 가진 같은 key 노드로 채운 화면. 가진 것에 없는 key가 오면 null — 그때는 have 없이 다시 받는다. */
fun fillSame(next: UiScreen, prev: UiScreen): UiScreen? {
    val kept = HashMap<String, JsonObject>()
    fun index(nodes: List<JsonObject>) {
        for (n in nodes) {
            n.textOf("key")?.let { kept[it] = n }
            index(n.kids())
        }
    }
    index(prev.body)
    var missing = false
    fun fill(node: JsonObject): JsonObject {
        if (node.textOf("type") == "same") {
            return kept[node.textOf("key").orEmpty()] ?: node.also { missing = true }
        }
        val kids = node["children"] as? JsonArray ?: return node
        if (kids.none { it is JsonObject && it.hasSame() }) return node
        return JsonObject(node + ("children" to JsonArray(kids.map { if (it is JsonObject) fill(it) else it })))
    }
    if (next.body.none { it.hasSame() }) return next
    val body = next.body.map(::fill)
    return if (missing) null else next.copy(body = body)
}

private fun JsonObject.hasSame(): Boolean = textOf("type") == "same" || kids().any { it.hasSame() }

private fun JsonObject.kids(): List<JsonObject> = (this["children"] as? JsonArray)?.filterIsInstance<JsonObject>().orEmpty()

private fun JsonObject.textOf(key: String): String? = (this[key] as? JsonPrimitive)?.takeIf { it.isString }?.content
