package com.stellaforge.moonlet.ui.sdui

import kotlin.io.encoding.Base64
import kotlin.test.Test
import kotlin.test.assertContentEquals
import kotlin.test.assertEquals
import kotlin.test.assertNull
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.long

/** LEADER-549: 큰 동영상은 서버 attach.chunk만큼씩 나눠 올린다 — 첫 조각은 새로(전체 크기와 함께), 다음 조각은 받은 id에 이어 붙인다. */
class UploadFileTest {
    private val video = ByteArray(20) { it.toByte() }

    private fun attached(id: String) = JsonObject(mapOf("type" to JsonPrimitive("attached"), "file_id" to JsonPrimitive(id)))

    @Test
    fun chunkedSendsFirstPartThenAppendsToTheSameId() = runBlocking {
        val sent = mutableListOf<JsonObject>()
        val progress = mutableListOf<Int>()
        val got = uploadFile(PickedImage("VID_1.mp4", "video/mp4", video), chunk = 8, progress = { progress += it }) {
            sent += it; attached("st_1-VID_1.mp4")
        }
        assertEquals("st_1-VID_1.mp4", got)
        assertEquals(3, sent.size) // 8 + 8 + 4
        assertEquals(20L, sent[0]["size"]!!.let { (it as JsonPrimitive).long })
        assertNull(sent[0]["file_id"])
        assertEquals(listOf("st_1-VID_1.mp4", "st_1-VID_1.mp4"), sent.drop(1).map { it.str("file_id") })
        assertEquals(listOf("video/mp4"), sent.map { it.str("mime") }.distinct())
        assertContentEquals(video, sent.map { Base64.decode(it.str("data")!!) }.reduce { a, b -> a + b })
        assertEquals(listOf(40, 80, 100), progress)
    }

    @Test
    fun withoutChunkTheWholeFileGoesOnce() = runBlocking {
        val sent = mutableListOf<JsonObject>()
        assertEquals("st_9-a.jpg", uploadFile(PickedImage("a.jpg", "image/jpeg", video), chunk = null) { sent += it; attached("st_9-a.jpg") })
        assertEquals(1, sent.size)
        assertContentEquals(video, Base64.decode(sent[0].str("data")!!))
    }

    @Test
    fun stopsWhenRemovedOrRefused() = runBlocking {
        var calls = 0
        var alive = true
        // 첫 조각 뒤 사람이 뺐다 → 더 보내지 않는다
        assertNull(uploadFile(PickedImage("v.mp4", "video/mp4", video), chunk = 8, alive = { alive }) { calls++; alive = false; attached("st_1-v.mp4") })
        assertEquals(1, calls)
        // 서버가 거절(한도 넘음 — 알림은 화면이 띄운다) → 거기서 멈춘다
        calls = 0
        assertNull(uploadFile(PickedImage("v.mp4", "video/mp4", video), chunk = 8) { calls++; if (calls == 2) null else attached("st_1-v.mp4") })
        assertEquals(2, calls)
        // 빈 파일도 한 번은 보내 서버가 알리게 한다
        val empty = mutableListOf<JsonObject>()
        assertNull(uploadFile(PickedImage("e.mp4", "video/mp4", ByteArray(0)), chunk = 8) { empty += it; null })
        assertEquals("", empty.single().str("data"))
    }

    @Test
    fun bytesReadsEveryChunk() {
        val big = ByteArray(3 * (1 shl 20) + 5) { (it % 251).toByte() }
        assertContentEquals(big, PickedImage("x.bin", OCTET_STREAM, big).bytes())
    }
}
