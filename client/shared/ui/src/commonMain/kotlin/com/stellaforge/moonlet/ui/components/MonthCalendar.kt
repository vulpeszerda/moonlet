package com.stellaforge.moonlet.ui.components

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.stellaforge.moonlet.ui.theme.MoonletTheme

/** 달력 칸 하나의 날(1일부터). dots = 날짜 아래 점 색(3개까지), red = 휴장 등 글자를 danger로. */
class CalendarDay(val date: String, val dots: List<Color> = emptyList(), val red: Boolean = false)

/** 요일 머리 — 일요일 시작(서버 lead도 일요일 기준). */
internal val WEEKDAYS = listOf("일", "월", "화", "수", "목", "금", "토")

/** 한 달 칸 배치: 1일 앞 빈칸 lead(0~6)개 + 날 → 7칸씩 줄. 빈칸은 null. 마지막 줄은 null로 7칸을 채운다. */
internal fun <T> calendarWeeks(lead: Int, days: List<T>): List<List<T?>> {
    val cells: List<T?> = List(lead.coerceIn(0, 6)) { null } + days
    return cells.chunked(7).map { it + List(7 - it.size) { null } }
}

/**
 * 한 달 달력(DS "한 달 달력", 렌더러 44 · LEADER-1354 10번 · UP-403 모양 B). 카드 안에 놓는다(바탕은 그리지 않는다).
 * 머리 "‹ 2026년 12월 ›" · 요일 줄 · 날짜 7열(칸 = 폭 ÷ 7) · 오늘 = accent_fill 원 · 고른 날 = accent 테두리 원 ·
 * 일요일·red 날 글 = danger · 날짜 아래 점(6dp, 3개까지) · 범례(점 = 달력 점과 같은 색).
 * 요일 자리(lead)는 서버가 달력 계산으로 정한다 — 앱이 다시 세지 않는다.
 */
@Composable
fun MonthCalendar(
    title: String,
    lead: Int,
    days: List<CalendarDay>,
    today: String?,
    selected: String?,
    legend: List<Pair<Color, String>>,
    onSelect: (String) -> Unit,
    onPrev: (() -> Unit)?,
    onNext: (() -> Unit)?,
    modifier: Modifier = Modifier,
) {
    val c = MoonletTheme.colors
    Column(modifier.fillMaxWidth()) {
        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.Center) {
            Arrow("‹", onPrev)
            Text(title, fontSize = 15.sp, fontWeight = FontWeight.Bold, color = c.text, modifier = Modifier.padding(horizontal = 12.dp))
            Arrow("›", onNext)
        }
        Spacer(Modifier.height(4.dp))
        Row(Modifier.fillMaxWidth()) {
            WEEKDAYS.forEach {
                Text(it, Modifier.weight(1f), fontSize = 12.sp, color = c.textMuted, textAlign = TextAlign.Center)
            }
        }
        Spacer(Modifier.height(4.dp))
        calendarWeeks(lead, days).forEach { week ->
            Row(Modifier.fillMaxWidth()) {
                week.forEachIndexed { col, day ->
                    Box(Modifier.weight(1f).height(46.dp), contentAlignment = Alignment.TopCenter) {
                        if (day != null) DayCell(day, sunday = col == 0, today = day.date == today, picked = day.date == selected, onSelect)
                    }
                }
            }
        }
        if (legend.isNotEmpty()) {
            Spacer(Modifier.height(8.dp))
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.Center, verticalAlignment = Alignment.CenterVertically) {
                legend.forEachIndexed { i, (color, label) ->
                    if (i > 0) Spacer(Modifier.width(12.dp))
                    Box(Modifier.size(6.dp).background(color, CircleShape))
                    Spacer(Modifier.width(4.dp))
                    Text(label, fontSize = 12.sp, color = c.textMuted)
                }
            }
        }
    }
}

@Composable
private fun Arrow(glyph: String, onClick: (() -> Unit)?) {
    Box(
        Modifier.size(40.dp).clip(CircleShape).let { if (onClick != null) it.clickable(onClick = onClick) else it.alpha(0.3f) },
        contentAlignment = Alignment.Center,
    ) {
        Text(glyph, fontSize = 20.sp, color = MoonletTheme.colors.text)
    }
}

@Composable
private fun DayCell(day: CalendarDay, sunday: Boolean, today: Boolean, picked: Boolean, onSelect: (String) -> Unit) {
    val c = MoonletTheme.colors
    Column(
        Modifier.fillMaxWidth().clickable { onSelect(day.date) }.padding(top = 2.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
    ) {
        val circle = Modifier.size(32.dp).clip(CircleShape)
        Box(
            when {
                today -> circle.background(c.accentFill)
                picked -> circle.border(1.5.dp, c.accent, CircleShape)
                else -> circle
            },
            contentAlignment = Alignment.Center,
        ) {
            Text(
                day.date.substringAfterLast('-').trimStart('0'),
                fontSize = 14.sp,
                color = when {
                    today -> c.onAccent
                    sunday || day.red -> c.danger
                    else -> c.text
                },
            )
        }
        Spacer(Modifier.height(2.dp))
        Row(Modifier.height(6.dp), horizontalArrangement = Arrangement.spacedBy(2.dp)) {
            day.dots.take(3).forEach { Box(Modifier.size(6.dp).background(it, CircleShape)) }
        }
    }
}
