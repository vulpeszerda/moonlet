package com.stellaforge.moonlet.core.screen

import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.boolean
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlin.io.encoding.Base64
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/** 그리핀 화면 보기 앱 쪽 프레임(LEADER-1029) — 형식은 서버 screen.py 머리말, 서버 흉내 기기는 server/tests/test_screen.py. */
class ScreenShareTest {
    private val sent = mutableListOf<JsonObject>()
    private var owner = true
    private val share = ScreenShare(
        sendText = { sent += Json.parseToJsonElement(it).jsonObject; true },
        scope = CoroutineScope(Dispatchers.Unconfined),
        enabled = { owner },
        base = mapOf("platform" to JsonPrimitive("android"), "ui_version" to JsonPrimitive(35)),
    )
    private val info = JsonObject(mapOf("menu" to JsonPrimitive("checklist"), "kind" to JsonPrimitive("sdui"), "route" to JsonPrimitive("checklist")))
    private val shot = ScreenCapture(byteArrayOf(1, 2, 3), 10, 20)

    private fun types() = sent.map { it["type"]!!.jsonPrimitive.content }

    @Test
    fun helloThenStateOnceWithBaseFields() {
        share.report(info)
        share.attach { shot }
        share.report(info) // 같은 화면은 다시 안 보냄
        assertEquals(listOf("screen_state", "screen_hello", "screen_state"), types())
        assertTrue(sent[1]["live"]!!.jsonPrimitive.boolean)
        assertEquals(JsonPrimitive(1), sent[1]["version"])
        val screen = sent[2]["screen"]!!.jsonObject
        assertEquals(JsonPrimitive("android"), screen["platform"])
        assertEquals(JsonPrimitive("checklist"), screen["route"])
        share.onConnected() // 다시 붙으면 hello와 지금 화면을 새로
        assertEquals(listOf("screen_hello", "screen_state"), types().takeLast(2))
    }

    @Test
    fun snapAndLiveResult() {
        share.attach { shot }
        share.report(info)
        share.snap(shot, info)
        val snap = sent.last()
        assertEquals(JsonPrimitive("griffin"), snap["reason"])
        assertEquals(JsonPrimitive("image/png"), snap["mime"])
        assertEquals(JsonPrimitive(10), snap["w"])
        assertEquals(Base64.encode(byteArrayOf(1, 2, 3)), snap["image_b64"]!!.jsonPrimitive.content)

        share.onRequest(JsonObject(mapOf("type" to JsonPrimitive("screen_req"), "id" to JsonPrimitive("r1"), "timeout_ms" to JsonPrimitive(15000))))
        val result = sent.last()
        assertEquals(JsonPrimitive("screen_result"), result["type"])
        assertEquals(JsonPrimitive("r1"), result["id"])
        assertEquals(JsonPrimitive(true), result["ok"])
        val data = result["data"]!!.jsonObject
        assertEquals(JsonPrimitive(20), data["h"])
        assertEquals(JsonPrimitive("checklist"), data["screen"]!!.jsonObject["route"])
    }

    @Test
    fun captureFailureAnswersError() {
        share.attach { null }
        share.onRequest(JsonObject(mapOf("id" to JsonPrimitive("r2"))))
        assertEquals(JsonPrimitive(false), sent.last()["ok"])
        assertEquals(JsonPrimitive("capture_failed"), sent.last()["error"]!!.jsonObject["code"])
        share.detach()
        share.onRequest(JsonObject(mapOf("id" to JsonPrimitive("r3"))))
        assertEquals(JsonPrimitive("no_screen"), sent.last()["error"]!!.jsonObject["code"])
    }

    @Test
    fun familyDeviceSendsNothing() {
        owner = false
        share.attach { shot }
        share.report(info)
        share.snap(shot, info)
        share.onConnected()
        assertEquals(emptyList(), sent)
        // 서버가 잘못 물어도 사진 없이 거절만
        share.onRequest(JsonObject(mapOf("id" to JsonPrimitive("r4"))))
        assertEquals(1, sent.size)
        assertEquals(JsonPrimitive("not_owner"), sent.single()["error"]!!.jsonObject["code"])
        assertTrue("image_b64" !in sent.single().toString())
    }
}
