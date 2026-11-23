package com.stellaforge.moonlet.ui.components

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.defaultMinSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.ui.theme.MoonletTheme

/**
 * 숫자 배지(디자인 시스템 '숫자 배지', SDUI `count`). tone: accent(남은 것) · human(사람 차례).
 * 두 tone은 같은 크기이고 색만 다르다. 99를 넘으면 99+.
 * [label]이 있으면 숫자 대신 그 글자 — 새 소식 표시 "N"(SDUI `count` label, 렌더러 36 · 집주인 결정 UP-299 A). 크기·모양은 숫자 알약과 같다.
 */
@Composable
fun CountBadge(value: Int, tone: String = "accent", modifier: Modifier = Modifier, label: String? = null) {
    val c = MoonletTheme.colors
    val (bg, fg) = if (tone == "human") c.statusHumanFill to c.onStatusHuman else c.accentFill to c.onAccent
    Box(
        modifier.defaultMinSize(minWidth = 22.dp, minHeight = 22.dp).background(bg, RoundedCornerShape(percent = 50)).padding(horizontal = 6.dp),
        contentAlignment = Alignment.Center,
    ) {
        Text(label ?: if (value > 99) "99+" else value.toString(), style = MaterialTheme.typography.labelSmall, fontWeight = FontWeight.Bold, color = fg)
    }
}

/** 새 소식 표시 "N" 알약(메뉴에 새 것이 있음 — 수가 아니다, LEADER-1033). 바탕 accent_fill · 글자 on_accent. */
const val NEW_MARK = "N"

@Composable
fun NewMarkBadge(modifier: Modifier = Modifier) = CountBadge(0, "accent", modifier, label = NEW_MARK)
