package com.stellaforge.moonlet.ui.me

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import com.stellaforge.moonlet.core.MoonletCore
import com.stellaforge.moonlet.core.model.Me
import com.stellaforge.moonlet.core.realtime.ConnectionState
import com.stellaforge.moonlet.core.settings.TextScale
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.ui.common.LocalBottomBarInset
import com.stellaforge.moonlet.ui.common.LocalTopBarInset
import com.stellaforge.moonlet.ui.common.insetPadding
import com.stellaforge.moonlet.ui.components.Avatar
import com.stellaforge.moonlet.ui.components.AvatarSize
import com.stellaforge.moonlet.ui.components.ButtonVariant
import com.stellaforge.moonlet.ui.components.MoonletButton
import com.stellaforge.moonlet.ui.components.MoonletCard
import com.stellaforge.moonlet.ui.components.SectionHeader
import com.stellaforge.moonlet.ui.components.Segmented
import com.stellaforge.moonlet.ui.components.StatusIndicator
import com.stellaforge.moonlet.ui.components.StatusStyle
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.theme.Space

private val MODES = listOf(ThemeMode.SYSTEM.name to "시스템 따름", ThemeMode.LIGHT.name to "라이트", ThemeMode.DARK.name to "다크")

/**
 * '나' 화면(네이티브). 위에서 아래로: 나 / 모양 / 글자 크기 / 연결 상태 / 앱 버전 / 로그아웃(맨 아래, 테두리 위험 버튼).
 * 고르면 바로 core.appearance에 저장되고 앱 전체가 바뀐다(기기마다 저장).
 */
@Composable
internal fun MeScreen(core: MoonletCore, me: Me, onSignOut: () -> Unit) {
    val mode by core.appearance.mode.collectAsState()
    val scale by core.appearance.textScale.collectAsState()
    val connection by core.realtime.state.collectAsState()
    MeContent(
        me = me,
        mode = mode,
        scale = scale,
        connection = connection,
        versionCode = core.updates.currentVersionCode,
        onMode = core.appearance::setMode,
        onScale = core.appearance::setTextScale,
        onSignOut = onSignOut,
    )
}

@Composable
internal fun MeContent(
    me: Me,
    mode: ThemeMode,
    scale: TextScale,
    connection: ConnectionState,
    versionCode: Int?,
    onMode: (ThemeMode) -> Unit,
    onScale: (TextScale) -> Unit,
    onSignOut: () -> Unit,
) {
    val c = MoonletTheme.colors
    Column(
        // 아래 여백에 떠 있는 탭 바 높이를 더해 로그아웃 버튼이 가리지 않게(#181). 위는 상단 바 몫을 스크롤 안쪽에 둬
        // 내용이 상단 바·상태 표시줄 뒤로 지나간다(DV-494).
        Modifier.fillMaxWidth().verticalScroll(rememberScrollState())
            .padding(horizontal = Space.XL).padding(insetPadding(LocalTopBarInset.current, Space.LG, Space.LG + LocalBottomBarInset.current)),
        verticalArrangement = Arrangement.spacedBy(Space.SM),
    ) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Avatar(me.user.label, me.user.id, AvatarSize.L)
            Column(Modifier.padding(start = Space.MD)) {
                Text(me.user.label, style = MaterialTheme.typography.titleMedium, color = c.text)
                Text("${me.user.role.name} · ${me.user.email}", style = MaterialTheme.typography.bodySmall, color = c.textMuted)
            }
        }

        SectionHeader("모양")
        Segmented(MODES, mode.name, onSelect = { onMode(ThemeMode.valueOf(it)) }, modifier = Modifier.fillMaxWidth())

        SectionHeader("글자 크기")
        Segmented(TextScale.entries.map { it.name to it.label }, scale.name, onSelect = { onScale(TextScale.valueOf(it)) }, modifier = Modifier.fillMaxWidth())
        // 미리보기 한 줄. 고르면 앱 전체 글자가 바로 바뀌므로 이 줄도 고른 크기로 보인다.
        MoonletCard(Modifier.fillMaxWidth()) {
            Text("가족 체크리스트에 우유가 추가됐어요", style = MaterialTheme.typography.bodyMedium, color = c.text, modifier = Modifier.padding(Space.LG))
        }

        SectionHeader("연결")
        val (label, tone) = when (connection) {
            ConnectionState.Connected -> "실시간 연결됨" to "live"
            ConnectionState.Connecting -> "연결 중" to "human"
            ConnectionState.Disconnected -> "연결 끊김 · 재시도 중" to "blocked"
        }
        StatusIndicator(label, tone, StatusStyle.DOT_TEXT, Modifier.padding(start = Space.XS))

        SectionHeader("앱")
        Text(versionCode?.let { "빌드 $it" } ?: "웹 · 늘 최신", style = MaterialTheme.typography.bodyMedium, color = c.textMuted, modifier = Modifier.padding(start = Space.XS))

        Spacer(Modifier.height(Space.XL))
        // 위험 동작은 맨 아래, 테두리 버튼(배치 규칙)
        MoonletButton("로그아웃", onClick = onSignOut, variant = ButtonVariant.DANGER, modifier = Modifier.fillMaxWidth())
    }
}
