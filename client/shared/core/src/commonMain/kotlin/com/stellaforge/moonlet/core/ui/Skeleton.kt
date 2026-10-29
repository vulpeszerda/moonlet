package com.stellaforge.moonlet.core.ui

import com.russhwolf.settings.Settings
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive

/**
 * 화면 스켈레톤(서버 응답 전에 보이는 회색 뼈대). 마지막으로 받은 화면에서 **모양만** 뽑아 기기에 둔다.
 * 블록 기호(그리는 쪽은 shared/ui sdui/Skeleton.kt):
 *   s 구역 제목 · T 큰 글자 · t 글자 줄 · l/L 목록 줄(보통/큼) · c<n> 카드(자식 n개) · b 버튼 · f 입력 칸 · h 칩 · i 그림 · e 빈 상태
 * 글자·숫자·제목·params 같은 내용은 남기지 않는다(개인 데이터가 기기에 남지 않게).
 */
const val SKELETON_MAX_BLOCKS = 15
private const val SKELETON_VERSION = "v1:"

/** 처음 여는 화면(저장된 모양이 없을 때)의 기본 뼈대: 제목 1줄 + 목록 4줄. */
val DEFAULT_SKELETON = listOf("T", "l", "l", "l", "l")

fun skeletonOf(screen: UiScreen): List<String> =
    screen.body.flatMap { node -> if (node.kind == "column") node.children() else listOf(node) }
        .mapNotNull(::block)
        .take(SKELETON_MAX_BLOCKS)

private fun block(node: JsonObject): String? = when (node.kind) {
    "divider", "spacer" -> null
    "section" -> "s"
    "text" -> if (node.text("style").orEmpty().let { it.startsWith("headline") || it.startsWith("title") || it.startsWith("display") }) "T" else "t"
    "list_item" -> if (node.text("size") == "large") "L" else "l"
    "card" -> "c" + node.children().size.coerceIn(1, 6)
    "button" -> "b"
    "text_field", "image_picker" -> "f"
    "chips" -> "h"
    "image" -> "i"
    "empty_state" -> "e"
    else -> "t"
}

private val JsonObject.kind: String get() = text("type").orEmpty()
private fun JsonObject.text(key: String): String? = (this[key] as? JsonPrimitive)?.takeIf { it.isString }?.content
private fun JsonObject.children(): List<JsonObject> = (this["children"] as? JsonArray)?.filterIsInstance<JsonObject>().orEmpty()

fun encodeSkeleton(blocks: List<String>): String = SKELETON_VERSION + blocks.joinToString(",")

/** 형식이 다르면(앞의 v1이 다르거나 모르는 기호) null — 없는 것으로 친다. */
fun decodeSkeleton(value: String?): List<String>? {
    if (value == null || !value.startsWith(SKELETON_VERSION)) return null
    val blocks = value.removePrefix(SKELETON_VERSION).split(',').filter { it.isNotEmpty() }
    return blocks.takeIf { it.all(SKELETON_BLOCK::matches) }?.take(SKELETON_MAX_BLOCKS)
}

private val SKELETON_BLOCK = Regex("[sTtlLbfhie]|c[1-6]")

/** 기기에 짧은 문자열을 두는 곳. 시험에서는 메모리로 바꾼다. */
interface SkeletonStore {
    fun get(key: String): String?
    fun put(key: String, value: String)
}

class SettingsSkeletonStore(private val settings: Settings = Settings()) : SkeletonStore {
    override fun get(key: String): String? = settings.getStringOrNull(key)
    override fun put(key: String, value: String) = settings.putString(key, value)
}

/** 화면 경로(route)마다 마지막 모양 하나. params는 키에 넣지 않는다(같은 경로는 모양이 같고, 개수가 끝없이 늘지 않게). */
class SkeletonCache(private val store: SkeletonStore = SettingsSkeletonStore()) {
    fun get(route: String): List<String>? = key(route)?.let { decodeSkeleton(runCatching { store.get(it) }.getOrNull()) }

    fun put(screen: UiScreen, route: String = screen.route) {
        val key = key(route) ?: return
        val value = encodeSkeleton(skeletonOf(screen))
        // 기기 저장소 문제로 화면 열기가 실패하지 않게 한다(뼈대는 없어도 되는 것).
        runCatching { if (store.get(key) != value) store.put(key, value) }
    }

    /** 데스크톱(Java Preferences)은 키가 80자까지라 넘으면 저장하지 않는다. */
    private fun key(route: String): String? = "$PREFIX$route".takeIf { it.length <= MAX_KEY_LENGTH }

    companion object {
        const val PREFIX = "moonlet.skeleton."
        const val MAX_KEY_LENGTH = 80
    }
}
