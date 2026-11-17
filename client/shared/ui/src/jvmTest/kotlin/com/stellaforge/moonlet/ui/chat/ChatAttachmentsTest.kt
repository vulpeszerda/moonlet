package com.stellaforge.moonlet.ui.chat

import com.stellaforge.moonlet.core.network.ApiException
import com.stellaforge.moonlet.ui.sdui.ComposerFile
import com.stellaforge.moonlet.ui.sdui.PickedImage
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.jsonPrimitive

/** 공통 첨부 상태(#584): 고르기·진행·빼기·실패·꺼내기·되돌리기가 맡기는 곳(기능)과 상관없이 같다. */
class ChatAttachmentsTest {
    private fun file(name: String) = PickedImage(name, "text/plain", name.encodeToByteArray())

    private fun stored(id: String, name: String) = JsonObject(mapOf("file_id" to JsonPrimitive(id), "name" to JsonPrimitive(name)))

    private suspend fun ChatAttachments.settle() = withTimeout(5_000) { while (uploading) delay(5) }

    @Test
    fun picksUpToMaxAndKeepsTheStoredIds() = runBlocking {
        val sent = mutableListOf<String>()
        val a = ChatAttachments(CoroutineScope(Dispatchers.Unconfined), upload = { f ->
            val name = f["name"]!!.jsonPrimitive.content
            sent += name
            stored("st_$name", name)
        })
        a.files += ComposerFile("old", "old.txt", "text/plain", fileId = "st_old")
        a.pick(listOf(file("a.txt"), file("b.txt"), file("c.txt")), max = 3, chunk = null)
        a.settle()
        assertEquals(listOf("a.txt", "b.txt"), sent) // 이미 하나 붙어 있어 둘만 맡긴다
        assertEquals(listOf("st_old", "st_a.txt", "st_b.txt"), a.files.map { it.fileId })
        assertTrue(a.files.none { it.uploading || it.progress != null })
    }

    @Test
    fun removedSlotIsNotUploaded() = runBlocking {
        val gate = CompletableDeferred<Unit>()
        val sent = mutableListOf<String>()
        val a = ChatAttachments(CoroutineScope(Dispatchers.Unconfined), upload = { f ->
            val name = f["name"]!!.jsonPrimitive.content
            sent += name
            if (name == "a.txt") gate.await()
            stored("st_$name", name)
        })
        a.pick(listOf(file("a.txt"), file("b.txt")), max = 20, chunk = 1024) // 조각으로 나눠 맡길 때 조각마다 빠졌는지 본다
        withTimeout(5_000) { while (sent.isEmpty()) delay(5) } // a를 맡기는 중
        a.remove(1) // 기다리던 b를 뺀다
        gate.complete(Unit)
        a.settle()
        assertEquals(listOf("a.txt"), sent)
        assertEquals(listOf("a.txt"), a.files.map { it.name })
    }

    @Test
    fun refusedUploadDropsTheSlotAndTellsWhy() = runBlocking {
        val told = mutableListOf<String>()
        val a = ChatAttachments(
            CoroutineScope(Dispatchers.Unconfined),
            upload = { throw ApiException(413, "너무 커요") },
            onFail = { name, e -> told += "$name: ${e.message}" },
        )
        a.pick(listOf(file("big.txt")), max = 20, chunk = null)
        a.settle()
        assertTrue(a.files.isEmpty())
        assertEquals(listOf("big.txt: 너무 커요"), told)
    }

    @Test
    fun takeEmptiesAndRestoreBringsBackWithoutDuplicates() {
        val a = ChatAttachments(CoroutineScope(Dispatchers.Unconfined), upload = { null })
        val x = ComposerFile("x", "x.png", "image/png", fileId = "f1")
        val y = ComposerFile("y", "y.png", "image/png", fileId = "f2")
        a.files += x
        val sent = a.take()
        assertEquals(listOf(x), sent)
        assertTrue(a.files.isEmpty())
        assertFalse(a.uploading)
        a.files += y // 보내는 동안 새로 붙인 것
        a.restore(sent + y, first = true) // 새 세션 화면: 보내지 못하면 맨 앞으로
        assertEquals(listOf("x", "y"), a.files.map { it.key })
        a.restore(sent) // 대화 화면: 뒤로, 이미 있으면 그대로
        assertEquals(listOf("x", "y"), a.files.map { it.key })
    }
}
