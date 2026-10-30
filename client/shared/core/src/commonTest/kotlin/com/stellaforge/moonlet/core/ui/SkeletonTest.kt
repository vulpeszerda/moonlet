package com.stellaforge.moonlet.core.ui

import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import kotlinx.serialization.json.putJsonArray
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNull
import kotlin.test.assertTrue

class SkeletonTest {
    private fun node(type: String, vararg props: Pair<String, String>, children: List<JsonObject> = emptyList()) = buildJsonObject {
        put("type", type)
        props.forEach { (k, v) -> put(k, v) }
        if (children.isNotEmpty()) putJsonArray("children") { children.forEach { add(it) } }
    }

    private fun screen(vararg body: JsonObject) = UiScreen(route = "tf/ticket", params = mapOf("id" to "T-1"), title = "엄마 생일", body = body.toList())

    @Test
    fun mapsNodesToBlocks() {
        val s = screen(
            node("section", "title" to "오늘"),
            node("text", "text" to "제목", "style" to "headline_small"),
            node("text", "text" to "본문"),
            node("divider"),
            node("list_item", "title" to "a"),
            node("list_item", "title" to "b", "size" to "large"),
            node("card", children = listOf(node("text"), node("text"), node("button"))),
            node("button", "label" to "저장"),
            node("text_field", "id" to "x"),
            node("image_picker", "id" to "y"),
            node("chips"),
            node("image", "url" to "/api/a.png"),
            node("empty_state"),
            node("spacer"),
            node("새_노드"),
        )
        assertEquals(listOf("s", "T", "t", "l", "L", "c3", "b", "f", "f", "h", "i", "e", "t"), skeletonOf(s))
    }

    @Test
    fun columnsAreFlattenedAtAnyDepth() {
        val s = screen(
            node("column", children = listOf(node("list_item"), node("column", children = listOf(node("list_item"), node("divider"), node("list_item"))))),
            node("button"),
        )
        assertEquals(listOf("l", "l", "l", "b"), skeletonOf(s))
    }

    @Test
    fun rowsAreShapedByWhatTheyHold() {
        val texts = node("column", children = listOf(node("text"), node("text")))
        val s = screen(
            node("row", children = listOf(node("text", "style" to "title_medium"), node("count"), node("spacer"))),
            node("row", children = List(4) { texts }),
            node("row", children = listOf(node("status", "style" to "dot"), texts, node("icon"))),
            node("row", children = listOf(node("chips"), node("text"))),
            node("row", children = listOf(node("status"), node("status"), node("badge"))),
            node("row", children = listOf(node("text_field"), node("icon_button"))),
            node("row", children = listOf(node("button"), node("button"))),
            node("row", children = listOf(node("text"), node("text"))),
        )
        assertEquals(listOf("s", "g4", "l", "h", "h", "f", "b", "t"), skeletonOf(s))
    }

    @Test
    fun cardCountsItsLines() {
        assertEquals(listOf("c1"), skeletonOf(screen(node("card"))))
        assertEquals(listOf("c6"), skeletonOf(screen(node("card", children = List(9) { node("text") }))))
        val rows = node("column", children = listOf(node("row"), node("divider"), node("row"), node("row")))
        assertEquals(listOf("c4"), skeletonOf(screen(node("card", children = listOf(node("text"), rows)))))
    }

    /** 사람이 지적한 것(LEADER-177): 구조가 다른 화면이 같은 뼈대가 되면 안 된다. tf 노드 화면과 홈 화면의 실제 짜임을 줄여 옮겼다. */
    @Test
    fun differentScreensGetDifferentSkeletons() {
        val stat = node("column", children = listOf(node("text", "style" to "headline_small"), node("text", "style" to "label_small")))
        val moduleRow = node("row", children = listOf(node("column", children = listOf(node("row"), node("text"))), node("icon")))
        val tfNode = screen(
            node("row", children = listOf(node("status", "style" to "dot"), node("text"))),
            node("button"),
            node("row", children = List(4) { stat }),
            node("row", children = listOf(node("text", "style" to "title_medium"), node("count"))),
            node("column", children = listOf(moduleRow, node("divider"), moduleRow, node("divider"), moduleRow)),
        )
        val home = screen(
            node("list_item"),
            node("card", children = listOf(node("text"), node("text"))),
            node("section"),
            node("card", children = List(3) { node("list_item") }),
            node("section"),
            node("row", children = listOf(node("column", children = listOf(node("avatar"))), node("column", children = listOf(node("avatar"))))),
        )
        assertEquals(listOf("l", "b", "g4", "s", "l", "l", "l"), skeletonOf(tfNode))
        assertEquals(listOf("l", "c2", "s", "c3", "s", "g2"), skeletonOf(home))
        assertTrue(skeletonOf(tfNode) != skeletonOf(home))
        assertTrue(skeletonOf(tfNode) != DEFAULT_SKELETON && skeletonOf(home) != DEFAULT_SKELETON)
    }

    @Test
    fun cutsAtMaxBlocks() {
        val s = screen(*Array(40) { node("list_item") })
        assertEquals(SKELETON_MAX_BLOCKS, skeletonOf(s).size)
    }

    @Test
    fun encodeDecodeRoundTrip() {
        val blocks = listOf("s", "l", "l", "c2", "g4", "b")
        assertEquals("v2:s,l,l,c2,g4,b", encodeSkeleton(blocks))
        assertEquals(blocks, decodeSkeleton(encodeSkeleton(blocks)))
        assertEquals(emptyList(), decodeSkeleton("v2:"))
    }

    @Test
    fun unknownFormatIsNull() {
        assertNull(decodeSkeleton(null))
        // 옛 형식(v1)은 버리고 다음에 화면을 받을 때 새 모양으로 저장한다.
        assertNull(decodeSkeleton("v1:s,l"))
        assertNull(decodeSkeleton("s,l"))
        assertNull(decodeSkeleton("v2:s,엄마"))
        assertNull(decodeSkeleton("v2:g1"))
    }

    @Test
    fun storedValueHasNoContent() {
        val store = MemorySkeletonStore()
        val s = screen(
            node("text", "text" to "엄마 생일", "style" to "title_large"),
            buildJsonObject {
                put("type", "list_item")
                put("title", "약 먹기")
                put("trailing", buildJsonObject { put("type", "count"); put("value", 7) })
            },
        )
        SkeletonCache(store).put(s)
        val value = store.values.getValue("moonlet.skeleton.tf/ticket")
        assertEquals("v2:T,l", value)
        listOf("엄마", "생일", "약", "7", "T-1").forEach { assertFalse(it in value.removePrefix("v2:").split(','), it) }
        assertTrue(store.values.keys.none { "T-1" in it })
    }

    @Test
    fun cacheOverwritesPerRouteAndSkipsLongKeys() {
        val store = MemorySkeletonStore()
        val cache = SkeletonCache(store)
        assertNull(cache.get("tf/ticket"))
        cache.put(screen(node("list_item")))
        cache.put(screen(node("button")))
        assertEquals(listOf("b"), cache.get("tf/ticket"))

        val long = "a/" + "x".repeat(80)
        cache.put(screen(node("button")), long)
        assertNull(cache.get(long))
        assertEquals(1, store.values.size)
    }

    /** 앱을 다시 켜면 캐시는 새로 만들어지고 기기 저장소만 남는다 — 새 캐시도 화면별 모양을 읽어야 한다. */
    @Test
    fun survivesNewCacheOverSameStore() {
        val store = MemorySkeletonStore()
        SkeletonCache(store).put(screen(node("card", children = List(3) { node("list_item") }), node("button")), "home")
        SkeletonCache(store).put(screen(node("row", children = List(4) { node("column") })), "tf/node")
        val reopened = SkeletonCache(store)
        assertEquals(listOf("c3", "b"), reopened.get("home"))
        assertEquals(listOf("g4"), reopened.get("tf/node"))
    }
}

class MemorySkeletonStore : SkeletonStore {
    val values = mutableMapOf<String, String>()
    override fun get(key: String): String? = values[key]
    override fun put(key: String, value: String) {
        values[key] = value
    }
}
