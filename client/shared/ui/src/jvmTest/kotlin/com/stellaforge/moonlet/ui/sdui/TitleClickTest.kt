package com.stellaforge.moonlet.ui.sdui

import com.stellaforge.moonlet.core.ui.UiScreen
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonPrimitive
import kotlin.test.Test
import kotlin.test.assertEquals

/** 화면 title_click(렌더러 6, moonlet #163): 서버가 보낸 명령을 상단 바 제목에 단다. */
class TitleClickTest {
    private val json = Json { ignoreUnknownKeys = true }

    @Test
    fun readsOneCommandOrList() {
        val one = json.decodeFromString<UiScreen>(
            """{"route":"tf/ticket","title":"UP-10","title_click":{"type":"copy","text":"UP-10","message":"UP-10 복사했어요"}}""",
        )
        assertEquals(listOf("copy"), one.titleCommands().map { it["type"]!!.jsonPrimitive.content })
        val list = json.decodeFromString<UiScreen>("""{"route":"x","title_click":[{"type":"reload"},{"type":"back"}]}""")
        assertEquals(listOf("reload", "back"), list.titleCommands().map { it["type"]!!.jsonPrimitive.content })
        assertEquals(emptyList(), json.decodeFromString<UiScreen>("""{"route":"x"}""").titleCommands())
    }
}
