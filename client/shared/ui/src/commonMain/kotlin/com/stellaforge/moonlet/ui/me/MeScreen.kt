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
import androidx.compose.ui.layout.LayoutCoordinates
import androidx.compose.ui.layout.onGloballyPositioned
import com.stellaforge.moonlet.core.MoonletCore
import com.stellaforge.moonlet.core.compute.ComputeStatus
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
import com.stellaforge.moonlet.ui.components.ListRow
import com.stellaforge.moonlet.ui.components.MoonletCard
import com.stellaforge.moonlet.ui.components.MoonletLinearProgress
import com.stellaforge.moonlet.ui.components.MoonletSwitch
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
    val worker = core.compute
    val compute = worker?.status?.collectAsState()?.value
    MeContent(
        me = me,
        mode = mode,
        scale = scale,
        connection = connection,
        versionCode = core.updates.currentVersionCode,
        onMode = core.appearance::setMode,
        onScale = core.appearance::setTextScale,
        onSignOut = onSignOut,
        compute = compute,
        onCompute = { worker?.setEnabled(it) },
    )
}

internal const val ComputeCardTag = "compute-card"
internal const val ComputeRowTag = "compute-row"
internal const val ComputeSwitchTag = "compute-switch"

/** 실행기 kind → 사람이 읽는 이름(UX 명세 DV-22200·DV-22259). 표에 없는 kind는 원문 그대로. */
private val COMPUTE_KINDS = mapOf(
    "ffmpeg" to "영상·소리 변환",
    "whisper" to "음성 받아쓰기",
    "comfy_sdxl" to "이미지 생성",
)

internal fun computeKindName(kind: String): String = COMPUTE_KINDS[kind] ?: kind

/**
 * '나' 화면 "계산 나눠 주기" 상태 줄의 글과 tone(UX 명세 DV-22200). 꺼짐이면 null(상태 줄 없음).
 * "사람이 PC를 씀"은 이 화면을 보는 동안 거의 늘 그렇다 — 고장처럼 읽히지 않게 "쉬는 중 · …동안은"으로 쓴다.
 */
internal fun computeStatusLine(status: ComputeStatus): Pair<String, String>? = when (status) {
    ComputeStatus.Off -> null
    ComputeStatus.Waiting -> "켜짐 · 맡길 계산을 기다리는 중" to "live"
    is ComputeStatus.Working -> "계산하는 중 · ${computeKindName(status.kind)} ${status.percent}%" to "live"
    is ComputeStatus.Paused -> when (status.reason) {
        "사람이 PC를 씀" -> "쉬는 중 · PC를 쓰는 동안은 계산하지 않아요" to "idle"
        "확인 중" -> "켜짐 · 확인 중" to "idle"
        "도구 없음" -> "쉬는 중 · 이 PC에 깔린 계산 도구가 없어요" to "human"
        "사용 여부를 모름" -> "쉬는 중 · 이 PC에서는 사용 중인지 알 수 없어요" to "blocked"
        else -> "쉬는 중 · ${status.reason}" to "idle"
    }
}

/** 넓은 화면 사이드바 맨 아래 '나' 줄의 둘째 줄 — 작업 중이면 진행 %, 그 밖은 "나 · 설정"(UX 명세 DV-22200). */
internal fun sidebarMeLine(status: ComputeStatus?): String =
    if (status is ComputeStatus.Working) "계산하는 중 · ${status.percent}%" else "나 · 설정"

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
    /** 계산 나눠 주기 상태. 실행기가 없는 플랫폼은 null — 집주인이 아니어도 단락을 그리지 않는다(LEADER-1480). */
    compute: ComputeStatus? = null,
    onCompute: (Boolean) -> Unit = {},
    /** 시험용 — 계산 단락의 카드·스위치 줄·스위치 자리([ComputeCardTag] 등). */
    onPlaced: ((String, LayoutCoordinates) -> Unit)? = null,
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

        // 계산 나눠 주기(LEADER-1480, UX 명세 DV-22200): Windows 데스크톱 집주인만. 기본 꺼짐이라 켜고 끌 때 확인 창이 없다.
        if (compute != null && me.user.isOwner) {
            SectionHeader("계산 나눠 주기")
            fun placed(tag: String) = Modifier.onGloballyPositioned { onPlaced?.invoke(tag, it) }
            MoonletCard(Modifier.fillMaxWidth().then(placed(ComputeCardTag))) {
                val on = compute != ComputeStatus.Off
                ListRow(
                    "이 PC로 계산 돕기",
                    placed(ComputeRowTag),
                    supporting = "5분 넘게 안 쓰면 Moonlet 계산을 대신 해요. 키보드·마우스를 만지면 바로 멈춰요.",
                    trailing = { MoonletSwitch(on, onCompute, placed(ComputeSwitchTag)) },
                    onClick = { onCompute(!on) },
                )
                computeStatusLine(compute)?.let { (text, tone) ->
                    Column(Modifier.padding(start = Space.LG, end = Space.LG, bottom = Space.LG)) {
                        StatusIndicator(text, tone, StatusStyle.DOT_TEXT)
                        if (compute is ComputeStatus.Working) {
                            MoonletLinearProgress(compute.percent / 100f, Modifier.fillMaxWidth().padding(top = Space.SM))
                        }
                    }
                }
            }
        }

        SectionHeader("앱")
        Text(versionCode?.let { "빌드 $it" } ?: "웹 · 늘 최신", style = MaterialTheme.typography.bodyMedium, color = c.textMuted, modifier = Modifier.padding(start = Space.XS))

        Spacer(Modifier.height(Space.XL))
        // 위험 동작은 맨 아래, 테두리 버튼(배치 규칙)
        MoonletButton("로그아웃", onClick = onSignOut, variant = ButtonVariant.DANGER, modifier = Modifier.fillMaxWidth())
    }
}
