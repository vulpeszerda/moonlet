package com.stellaforge.moonlet.ui.sdui

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.width
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.ui.components.WEEKDAYS
import com.stellaforge.moonlet.ui.components.calendarWeeks
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonObject
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull

/** 노드 month_calendar(렌더러 44, LEADER-1354 10번 · UP-403 모양 B): 요일 자리 · 날 누르기. */
class MonthCalendarTest {
    // 서버 stock_schedule이 2026-12에 보내는 꼴(lead = calendar.monthrange로 센 1일 앞 빈칸 — 12-01은 화요일)
    private val node: JsonObject = Json.parseToJsonElement(
        """{"type":"month_calendar","id":"day","month":"2026-12","lead":2,"days":31,"selected":"2026-12-15","today":"2026-12-15",
           "marks":{"2026-12-17":["accent"],"2026-12-25":["danger"]},"red_days":["2026-12-25"],
           "legend":[{"color":"accent","label":"실적"},{"color":"danger","label":"휴장"},{"color":"success","label":"배당"}],
           "on_select":{"type":"call","action":"day"},"on_prev":{"type":"navigate","route":"stock/schedule"}}""",
    ).jsonObject

    @Test
    fun weekdaysFollowServerLead() {
        val weeks = calendarWeeks(2, (1..31).toList())
        assertEquals(listOf(null, null, 1, 2, 3, 4, 5), weeks[0])
        fun weekday(d: Int) = WEEKDAYS[weeks.flatten().indexOf(d) % 7]
        // UX-430 확인 방법: 12-01 화 · 12-18 금 · 12-25 금 · 12-26 토 (시안의 하루 어긋남을 옮기지 않는다)
        assertEquals(listOf("화", "금", "금", "토"), listOf(1, 18, 25, 26).map(::weekday))
        assertEquals(5, weeks.size)
        assertEquals(listOf(27, 28, 29, 30, 31, null, null), weeks.last())
        assertEquals("2026년 12월", calendarTitle("2026-12"))
    }

    @OptIn(ExperimentalComposeUiApi::class)
    @Test
    fun tapDayPutsDateAndCallsOnSelect() {
        val form = mutableStateMapOf<String, JsonElement>()
        val sent = mutableListOf<List<JsonObject>>()
        val scope = RenderScope(baseUrl = "", form = form, onCommands = { sent += it }, onEdit = { k, v -> form[k] = v })
        val density = 2f
        val scene = ImageComposeScene(350 * 2, 400 * 2, Density(density)) {
            MoonletTheme(ThemeMode.LIGHT) { Box(Modifier.width(350.dp)) { UiNode(node, scope) } }
        }
        try {
            repeat(3) { scene.render(it * 16_000_000L) }
            // 18일 = 셋째 줄 여섯째 칸(금) · 칸 폭 50dp · 머리(40)+요일 줄(약 24) 아래 46dp 줄
            val at = Offset((5 * 50 + 25) * density, (64 + 2 * 46 + 18) * density)
            scene.sendPointerEvent(PointerEventType.Move, at)
            scene.sendPointerEvent(PointerEventType.Press, at)
            scene.sendPointerEvent(PointerEventType.Release, at)
            repeat(2) { scene.render((3 + it) * 16_000_000L) }
            // ‹ (on_prev) — 머리 왼쪽 화살표
            val prev = Offset(100 * density, 20 * density)
            scene.sendPointerEvent(PointerEventType.Move, prev)
            scene.sendPointerEvent(PointerEventType.Press, prev)
            scene.sendPointerEvent(PointerEventType.Release, prev)
            repeat(2) { scene.render((5 + it) * 16_000_000L) }
        } finally {
            scene.close()
        }
        assertEquals("\"2026-12-18\"", form["day"].toString())
        assertEquals("call", sent[0].single()["type"].toString().trim('"'))
        assertEquals("navigate", sent.getOrNull(1)?.single()?.get("type")?.toString()?.trim('"'))
        assertNull(sent.getOrNull(2))
    }
}
