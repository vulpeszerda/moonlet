package com.stellaforge.moonlet.ui.sdui

import com.stellaforge.moonlet.core.ui.UiScreen
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNull
import kotlin.test.assertSame

class UiEntryTest {
    private fun field(id: String, value: String) = buildJsonObject {
        put("type", "text_field")
        put("id", id)
        put("value", value)
    }

    private fun screen(vararg body: Pair<String, String>) =
        UiScreen(route = "r", title = "t", body = body.map { (id, value) -> field(id, value) })

    @Test
    fun sameResponseKeepsScreenInstance() {
        val entry = UiEntry("r", emptyMap())
        val first = screen("a" to "1")
        entry.show(first, keepEdits = true)
        entry.show(screen("a" to "1"), keepEdits = true)
        assertSame(first, entry.screen)
        assertEquals(JsonPrimitive("1"), entry.form["a"])
    }

    @Test
    fun refreshKeepsEditsAndDropsRemovedInputs() {
        val entry = UiEntry("r", emptyMap())
        entry.show(screen("a" to "1", "b" to "2"), keepEdits = false)
        entry.form["a"] = JsonPrimitive("쓰던 글")
        entry.dirty += "a"

        entry.show(screen("a" to "1"), keepEdits = true)

        assertEquals(JsonPrimitive("쓰던 글"), entry.form["a"])
        assertFalse("b" in entry.form)
    }

    @Test
    fun refreshKeepsPickedImages() {
        val picker = buildJsonObject {
            put("type", "image_picker")
            put("id", "images")
            put("value", JsonArray(emptyList()))
        }
        val entry = UiEntry("r", emptyMap())
        val page = UiScreen(route = "r", title = "t", body = listOf(picker))
        entry.show(page, keepEdits = false)
        val picked = JsonArray(listOf(buildJsonObject { put("mime", "image/png"); put("data", "AA==") }))
        entry.form["images"] = picked
        entry.dirty += "images"

        entry.show(page.copy(title = "t2"), keepEdits = true)

        assertEquals(picked, entry.form["images"])
    }

    @Test
    fun pickedImageGoesUpAsBase64() {
        val json = PickedImage("cap.PNG", mimeOf("cap.PNG")!!, byteArrayOf(0)).toJson()
        assertEquals("image/png", json.str("mime"))
        assertEquals("AA==", json.str("data"))
        assertEquals(null, mimeOf("page.html"))
    }

    @Test
    fun relativeUrlsResolveAgainstServer() {
        assertEquals("https://m.example/api/tf/attachment?x=1", resolveUrl("https://m.example/", "/api/tf/attachment?x=1"))
        assertEquals("https://github.com/a", resolveUrl("https://m.example", "https://github.com/a"))
        assertEquals("//cdn.example/x", resolveUrl("https://m.example", "//cdn.example/x"))
    }

    @Test
    fun downloadsUseTheCurrentRouteWithoutChangingTheSignedQuery() {
        val public = "https://moonlet.example"
        val routes = listOf("https://lan.moonlet.example:8443/", "https://ts.moonlet.example:8443", public)
        for (base in routes) for (path in listOf("/api/cc/file", "/api/tf/attachment", "/api/studio/file")) {
            val url = "$path?u=1&p=%2Ftmp%2Fa%20b.apk&exp=999&sig=a%2Bb%3D"
            assertEquals(base.trimEnd('/') + url, resolveBrowserUrl(public, base, url))
        }
        assertEquals("$public/api/cc/file?sig=x", resolveBrowserUrl(public, "", "/api/cc/file?sig=x"))
    }

    @Test
    fun onlyWebAndMailSchemesOpenOutside() {
        // #829: open_url에 file:·UNC·intent: 같은 주소가 와도 바깥에서 열지 않는다. 상대 주소는 resolveBrowserUrl로 푼 뒤라 https가 된다.
        val opened = mutableListOf<String>()
        val handler = object : androidx.compose.ui.platform.UriHandler {
            override fun openUri(uri: String) { opened += uri }
        }
        val public = "https://moonlet.example"
        val allowed = listOf("https://github.com/a", "http://lan.example/x", "HTTPS://Up.example", "mailto:a@b.example",
            resolveBrowserUrl(public, "", "/api/cc/file?sig=x"))
        val blocked = listOf("file:///C:/Windows/System32/calc.exe", "file://host/share", "\\\\host\\share\\a.lnk",
            "intent://x#Intent;scheme=http;end", "javascript:alert(1)", "smb://host/share", "//cdn.example/x", "")
        for (url in allowed + blocked) handler.openBrowsable(url)
        assertEquals(allowed, opened)
    }

    @Test
    fun normalBrowserLinksKeepTheirDestination() {
        val public = "https://moonlet.example"
        val lan = "https://lan.moonlet.example:8443"
        for (url in listOf("https://github.com/a", "$public/api/cc/file?sig=x", "//cdn.example/x", "moonlet://griffin/1")) {
            assertEquals(url, resolveBrowserUrl(public, lan, url))
        }
        for (url in listOf("/privacy", "/api/cc/file-other?x=1", "/api/cc/file/other?x=1")) {
            assertEquals(public + url, resolveBrowserUrl(public, lan, url))
        }
    }

    @Test
    fun videoUrlsResolveAgainstServer() {
        val node = buildJsonObject {
            put("type", JsonPrimitive("video"))
            put("url", JsonPrimitive("/api/studio/file?s=7&i=v1_s1&v=original"))
            put("poster", JsonPrimitive("/api/studio/file?s=7&i=v1_s1&v=preview"))
        }
        assertEquals(
            "https://m.example/api/studio/file?s=7&i=v1_s1&v=original" to "https://m.example/api/studio/file?s=7&i=v1_s1&v=preview",
            videoUrls(node, "https://m.example/"),
        )
        assertEquals(null, videoUrls(buildJsonObject { put("type", JsonPrimitive("video")) }, "https://m.example"))
    }

    @Test
    fun navigateResetsEdits() {
        val entry = UiEntry("r", emptyMap())
        entry.show(screen("a" to "1"), keepEdits = false)
        entry.form["a"] = JsonPrimitive("쓰던 글")
        entry.dirty += "a"

        entry.show(screen("a" to "1"), keepEdits = false)

        assertEquals(JsonPrimitive("1"), entry.form["a"])
        assertFalse("a" in entry.dirty)
    }

    private val json = Json { ignoreUnknownKeys = true }

    @Test
    fun renderer3ScreenReadsFabAndToastAction() {
        val screen = json.decodeFromString<UiScreen>(
            """{"route":"checklist","title":"체크리스트","body":[],
               "fab":{"type":"button","label":"추가하기","action":{"type":"navigate","route":"checklist/add","params":{}}}}""",
        )
        assertEquals("추가하기", screen.fab?.str("label"))
        val toast = json.parseToJsonElement(
            """{"type":"toast","message":"완료했어요","action":{"label":"실행 취소","command":{"type":"call","name":"toggle","args":{"id":1}}}}""",
        ) as JsonObject
        assertEquals("실행 취소", toast.obj("action")?.str("label"))
        assertEquals("toggle", toast.obj("action")?.commands("command")?.single()?.str("name"))
    }

    @Test
    fun composerTextIsAFormInput() {
        // 렌더러 8 composer(설계 AR-30 11.2): 서버 cc.py 세션 화면이 내려 주는 모양 그대로
        val page = json.decodeFromString<UiScreen>(
            """{"route":"admin.cc/session","params":{"s":"3"},"title":"세션","body":[],"stick_bottom":true,
               "composer":{"id":"msg","send":{"type":"call","name":"send","args":{}},"placeholder":"메시지를 적어요",
                           "hint":"지금 턴이 끝나면 이어서 보내요"}}""",
        )
        assertEquals(true, page.stickBottom)
        assertEquals("send", page.composer?.commands("send")?.single()?.str("name"))
        val entry = UiEntry("admin.cc/session", mapOf("s" to "3"))
        entry.show(page, keepEdits = false)
        assertEquals(JsonPrimitive(""), entry.form["msg"])

        // 실시간 갱신(답이 흘러 들어옴)에도 쓰던 글은 남는다
        entry.form["msg"] = JsonPrimitive("이어서 해 줘")
        entry.dirty += "msg"
        entry.show(page.copy(title = "세션 2"), keepEdits = true)
        assertEquals(JsonPrimitive("이어서 해 줘"), entry.form["msg"])

        // 보내기 뒤 서버가 같은 화면을 다시 그리면(render) 입력창이 빈다
        entry.show(page.copy(title = "세션 3"), keepEdits = false)
        assertEquals(JsonPrimitive(""), entry.form["msg"])
    }

    @Test
    fun composerValuePrefillsTheText() {
        // tf 티켓 [그리핀에서 이어 얘기하기](LEADER-618): 서버 cc.py 새 세션 화면이 입력창에 티켓 링크만 채워 내려 준다
        val page = json.decodeFromString<UiScreen>(
            """{"route":"admin.cc/new","params":{"r":"3","tf":"UP-10"},"title":"새 세션","body":[],
               "composer":{"id":"text","style":"card","send":{"type":"call","name":"start","args":{"r":3,"tf":"UP-10"}},
                           "value":"moonlet://tf/ticket?node=tftf:/&t=UP-10","placeholder":"무엇을 할까요?","autofocus":true}}""",
        )
        val entry = UiEntry("admin.cc/new", mapOf("r" to "3", "tf" to "UP-10"))
        entry.show(page, keepEdits = false)
        assertEquals(JsonPrimitive("moonlet://tf/ticket?node=tftf:/&t=UP-10"), entry.form["text"])
        // 집주인이 링크 뒤에 덧붙이는 중 칩을 바꿔 다시 그려도(reload) 쓰던 글이 남는다
        entry.form["text"] = JsonPrimitive("moonlet://tf/ticket?node=tftf:/&t=UP-10 왜 멈췄어?")
        entry.dirty += "text"
        entry.show(page, keepEdits = true)
        assertEquals(JsonPrimitive("moonlet://tf/ticket?node=tftf:/&t=UP-10 왜 멈췄어?"), entry.form["text"])
    }

    @Test
    fun unknownScreenKeysAreIgnored() {
        // 렌더러 2 앱처럼 모르는 키(앞으로 생길 것)가 와도 화면을 읽는다.
        val screen = json.decodeFromString<UiScreen>("""{"route":"r","title":"t","body":[],"footer":{"type":"text"},"future":1}""")
        assertNull(screen.fab)
        assertEquals("t", screen.title)
    }
}
