package com.stellaforge.moonlet.ui.sdui

import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import com.stellaforge.moonlet.ui.components.CalendarDay
import com.stellaforge.moonlet.ui.components.MonthCalendar
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive

/** month "2026-12" → 머리 글 "2026년 12월". 형식이 틀리면 그대로. */
internal fun calendarTitle(month: String): String {
    val (y, m) = month.split('-').takeIf { it.size == 2 } ?: return month
    val mm = m.toIntOrNull() ?: return month
    return "${y}년 ${mm}월"
}

/**
 * 노드 month_calendar(렌더러 44, server ui/nodes.py month_calendar · DS "한 달 달력" · LEADER-1354 10번).
 * 날을 누르면 form[id] = "YYYY-MM-DD"를 넣고 on_select, ‹ ›는 on_prev·on_next(없으면 흐린 화살표).
 * 점 색·범례 색은 서버가 보낸 토큰 이름 그대로 — 범례 점과 달력 점이 같은 토큰이라 같은 색이다.
 */
@Composable
internal fun UiMonthCalendar(node: JsonObject, scope: RenderScope, modifier: Modifier) {
    val id = node.str("id")
    val month = node.str("month") ?: return
    val count = (node.int("days") ?: return).coerceIn(1, 31)
    val marks = node.obj("marks")
    val red = (node["red_days"] as? JsonArray)?.mapNotNull { it.text }.orEmpty().toSet()
    val days = (1..count).map { d ->
        val date = "$month-${d.toString().padStart(2, '0')}"
        val dots = (marks?.get(date) as? JsonArray)?.mapNotNull { it.text }.orEmpty().take(3).map { uiColor(it) ?: Color.Gray }
        CalendarDay(date, dots, red = date in red)
    }
    val legend = node.objects("legend").mapNotNull { l ->
        val label = l.str("label") ?: return@mapNotNull null
        (uiColor(l.str("color")) ?: Color.Gray) to label
    }
    val selected = id?.let { scope.form[it]?.text } ?: node.str("selected")
    val prev = node.commands("on_prev")
    val next = node.commands("on_next")
    MonthCalendar(
        title = calendarTitle(month),
        lead = node.int("lead") ?: 0,
        days = days,
        today = node.str("today"),
        selected = selected,
        legend = legend,
        onSelect = { date ->
            if (id != null) scope.onEdit(id, JsonPrimitive(date))
            scope.onCommands(latestWins(node.commands("on_select")))
        },
        onPrev = prev.takeIf { it.isNotEmpty() }?.let { { scope.onCommands(it) } },
        onNext = next.takeIf { it.isNotEmpty() }?.let { { scope.onCommands(it) } },
        modifier = modifier.common(node, scope),
    )
}
