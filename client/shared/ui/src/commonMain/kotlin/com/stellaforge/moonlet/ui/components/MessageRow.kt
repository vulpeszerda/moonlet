package com.stellaforge.moonlet.ui.components

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import com.stellaforge.moonlet.ui.theme.MoonletIcons
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.theme.Space
import com.stellaforge.moonlet.ui.theme.keepWords

/**
 * 메시지 행(디자인 시스템 '메시지 행', 네이티브 전용). 아바타 · 이름 · 시간 / 제목 / 본문.
 * 보낸 사람이 없으면(시스템 메시지) Moonlet 달 아이콘. 대화형(반응·답글)은 아니다(사람 결정 UP-58).
 */
@Composable
fun MessageRow(senderName: String?, senderId: Int?, time: String, subject: String, body: String, modifier: Modifier = Modifier) {
    val c = MoonletTheme.colors
    Row(modifier.fillMaxWidth().padding(vertical = Space.SM), horizontalArrangement = Arrangement.spacedBy(Space.MD)) {
        if (senderName != null) Avatar(senderName, senderId ?: 0, AvatarSize.M) else Avatar("Moonlet", 0, AvatarSize.M, icon = MoonletIcons.Moon)
        Column(Modifier.weight(1f)) {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(Space.SM)) {
                Text(senderName ?: "Moonlet", style = MaterialTheme.typography.titleSmall, color = c.text, maxLines = 1, overflow = TextOverflow.Ellipsis)
                Text(time, style = MaterialTheme.typography.labelSmall, color = c.textMuted)
            }
            if (subject.isNotBlank()) Text(subject.keepWords(), style = MaterialTheme.typography.bodyMedium, fontWeight = FontWeight.SemiBold, color = c.text)
            Text(body.keepWords(), style = MaterialTheme.typography.bodyMedium, color = c.text)
        }
    }
}

/** 날짜 구분선("오늘"·"어제"·"10월 27일"). */
@Composable
fun DateDivider(label: String, modifier: Modifier = Modifier) {
    val c = MoonletTheme.colors
    Row(modifier.fillMaxWidth().padding(vertical = Space.SM), verticalAlignment = Alignment.CenterVertically) {
        HorizontalDivider(Modifier.weight(1f), color = c.line)
        Text(label, style = MaterialTheme.typography.labelSmall, color = c.textMuted, modifier = Modifier.padding(horizontal = Space.SM))
        HorizontalDivider(Modifier.weight(1f), color = c.line)
    }
}
