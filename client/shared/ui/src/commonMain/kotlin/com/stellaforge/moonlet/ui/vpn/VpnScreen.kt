package com.stellaforge.moonlet.ui.vpn

import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.contentColorFor
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.lifecycle.viewmodel.compose.viewModel
import com.stellaforge.moonlet.core.MoonletCore
import com.stellaforge.moonlet.core.vpn.VpnManager
import com.stellaforge.moonlet.core.vpn.VpnNode
import com.stellaforge.moonlet.core.vpn.VpnStartResult
import com.stellaforge.moonlet.core.vpn.VpnStatus
import com.stellaforge.moonlet.core.vpn.VpnTraffic
import com.stellaforge.moonlet.ui.components.StatusIndicator
import com.stellaforge.moonlet.ui.components.StatusStyle
import com.stellaforge.moonlet.ui.components.TextPill
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.common.ScreenContentPadding
import com.stellaforge.moonlet.ui.common.ScreenScaffold
import com.stellaforge.moonlet.ui.common.ScreenViewModel
import kotlinx.coroutines.delay
import kotlin.math.cos
import kotlin.math.sin
import kotlin.time.Clock
import kotlin.time.ExperimentalTime

internal class VpnViewModel(private val vpn: VpnManager) : ScreenViewModel() {
    var notice by mutableStateOf<String?>(null)
        private set

    fun load() = launch { vpn.refresh() }

    fun toggle() = launch {
        notice = null
        when (vpn.status.value) {
            is VpnStatus.Connected, is VpnStatus.Connecting -> vpn.disconnect()
            else -> when (val result = vpn.connect()) {
                VpnStartResult.Started -> Unit
                VpnStartResult.PermissionDenied -> notice = "VPN 연결 요청을 허용해야 쓸 수 있어요."
                is VpnStartResult.Failed -> error = result.message
            }
        }
    }

    /** 연결 중에 위치를 바꾸면 바로 그 위치로 다시 붙는다. */
    fun choose(node: VpnNode) = launch {
        vpn.select(node.id)
        val status = vpn.status.value
        if (status is VpnStatus.Connected && status.nodeId != node.id) {
            (vpn.connect() as? VpnStartResult.Failed)?.let { error = it.message }
        }
    }
}

@Composable
internal fun VpnScreen(core: MoonletCore) {
    val vpn = core.vpn
    if (!vpn.supported) {
        ScreenScaffold("VPN", loading = false, error = null) {
            Text(
                "이 기기에서는 아직 VPN을 쓸 수 없어요. 지금은 Android 앱에서만 지원해요.",
                Modifier.padding(ScreenContentPadding),
                style = MaterialTheme.typography.bodyMedium,
            )
        }
        return
    }

    val vm = viewModel { VpnViewModel(vpn) }
    // 열 때마다 위치 목록을 새로 받는다(연결 상태는 늘 실시간) — 새로고침 버튼이 없다(LEADER-600).
    LaunchedEffect(vm) { vm.load() }
    val status by vpn.status.collectAsState()
    val profile by vpn.profile.collectAsState()
    val selectedId by vpn.selectedNodeId.collectAsState()
    val traffic = rememberTraffic(vpn, status)
    val nodes = profile?.nodes.orEmpty()
    val selected = nodes.firstOrNull { it.id == selectedId } ?: nodes.firstOrNull { it.online }

    ScreenScaffold("VPN", vm.loading, vm.error ?: (status as? VpnStatus.Failed)?.message) {
        LazyColumn(verticalArrangement = Arrangement.spacedBy(10.dp), contentPadding = ScreenContentPadding) {
            item {
                Column(Modifier.fillMaxWidth().padding(vertical = 12.dp), horizontalAlignment = Alignment.CenterHorizontally) {
                    OrbitButton(status, onClick = vm::toggle)
                    StatusText(status, selected, traffic)
                    vm.notice?.let { Text(it, color = MoonletTheme.colors.warning, style = MaterialTheme.typography.bodySmall) }
                }
            }
            if (status is VpnStatus.Connected && traffic != null) item { TrafficCard(traffic) }
            item {
                Text(
                    "위치",
                    style = MaterialTheme.typography.titleSmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    modifier = Modifier.padding(top = 8.dp),
                )
            }
            if (profile != null && nodes.isEmpty()) {
                item { Text("아직 등록된 위치가 없어요. Captain이 노드를 추가하면 여기에 보여요.", style = MaterialTheme.typography.bodySmall) }
            }
            // 줄 key + animateItem(UX-161): 위치가 생기고 빠질 때 그 줄만 움직인다
            items(nodes, key = { it.id }) { node ->
                Box(Modifier.animateItem()) {
                    LocationRow(node, selected = node.id == selected?.id, active = (status as? VpnStatus.Connected)?.nodeId == node.id) {
                        vm.choose(node)
                    }
                }
            }
            item {
                TextButton(onClick = { vpn.openSystemSettings() }) { Text("항상 켜기 · VPN 없이 연결 차단 설정") }
            }
        }
    }
}

/** 연결 중일 때 2초마다 통계를 다시 읽는다. */
@Composable
private fun rememberTraffic(vpn: VpnManager, status: VpnStatus): VpnTraffic? {
    var traffic by remember { mutableStateOf<VpnTraffic?>(null) }
    LaunchedEffect(status) {
        while (status is VpnStatus.Connected) {
            traffic = vpn.traffic()
            delay(2_000)
        }
        traffic = null
    }
    return traffic
}

/** 행성(버튼) 주위를 도는 달. 연결되면 달빛, 연결 중이면 빠르게 돈다. */
@Composable
private fun OrbitButton(status: VpnStatus, onClick: () -> Unit) {
    val connected = status is VpnStatus.Connected
    val connecting = status is VpnStatus.Connecting
    val transition = rememberInfiniteTransition()
    val angle by transition.animateFloat(
        initialValue = 0f,
        targetValue = 360f,
        animationSpec = infiniteRepeatable(tween(if (connecting) 1_200 else 9_000), RepeatMode.Restart),
    )
    val planet = when {
        connected -> MoonletTheme.colors.success
        connecting -> MoonletTheme.colors.statusHumanFill
        else -> MoonletTheme.colors.track
    }
    val orbit = MaterialTheme.colorScheme.outlineVariant
    val moon = MaterialTheme.colorScheme.primary

    Box(Modifier.size(220.dp), contentAlignment = Alignment.Center) {
        Canvas(Modifier.size(220.dp)) {
            val radius = size.minDimension / 2 - 12.dp.toPx()
            drawCircle(orbit, radius, style = Stroke(1.5.dp.toPx()))
            val rad = angle * (kotlin.math.PI / 180).toFloat()
            drawCircle(moon, 9.dp.toPx(), center + Offset(radius * cos(rad), radius * sin(rad)))
        }
        Surface(
            Modifier.size(140.dp).clip(CircleShape).clickable(onClick = onClick),
            shape = CircleShape,
            color = planet,
            border = BorderStroke(2.dp, MaterialTheme.colorScheme.primary.copy(alpha = if (connected) 0.9f else 0.3f)),
        ) {
            Box(contentAlignment = Alignment.Center) {
                Text(
                    when {
                        connected -> "연결됨"
                        connecting -> "연결 중"
                        else -> "연결"
                    },
                    style = MaterialTheme.typography.titleLarge,
                    fontWeight = FontWeight.SemiBold,
                    color = when {
                        connected -> MoonletTheme.colors.onAccent
                        connecting -> MoonletTheme.colors.onStatusHuman
                        else -> MoonletTheme.colors.text
                    },
                )
            }
        }
    }
}

@OptIn(ExperimentalTime::class)
@Composable
private fun StatusText(status: VpnStatus, selected: VpnNode?, traffic: VpnTraffic?) {
    val (title, detail) = when (status) {
        is VpnStatus.Connected -> {
            val handshakeAge = traffic?.lastHandshakeEpochMillis?.takeIf { it > 0 }
                ?.let { Clock.System.now().toEpochMilliseconds() - it }
            "${status.nodeName} 경유 중" to when {
                traffic == null -> null
                handshakeAge == null -> "노드와 연결을 맺는 중이에요"
                handshakeAge > 180_000 -> "노드 응답이 없어요. 위치를 바꾸거나 다시 연결해 보세요"
                else -> "모든 트래픽이 ${status.nodeName} 노드를 거쳐 나가요"
            }
        }
        is VpnStatus.Connecting -> "${status.nodeName}에 연결하는 중" to null
        else -> "연결 안 됨" to (selected?.let { "누르면 ${it.name}(으)로 연결해요" } ?: "연결할 위치가 없어요")
    }
    Text(title, style = MaterialTheme.typography.titleMedium, modifier = Modifier.padding(top = 8.dp))
    detail?.let {
        Text(it, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant, textAlign = TextAlign.Center)
    }
}

@Composable
private fun TrafficCard(traffic: VpnTraffic) {
    Card(colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceContainer)) {
        Row(Modifier.fillMaxWidth().padding(16.dp), horizontalArrangement = Arrangement.SpaceEvenly) {
            Stat("받음", formatBytes(traffic.rxBytes))
            Stat("보냄", formatBytes(traffic.txBytes))
        }
    }
}

@Composable
private fun Stat(label: String, value: String) {
    Column(horizontalAlignment = Alignment.CenterHorizontally) {
        Text(value, style = MaterialTheme.typography.titleMedium)
        Text(label, style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
    }
}

@Composable
private fun LocationRow(node: VpnNode, selected: Boolean, active: Boolean, onClick: () -> Unit) {
    val container = if (selected) MaterialTheme.colorScheme.primaryContainer else MaterialTheme.colorScheme.surfaceContainer
    // 누르기는 Card onClick으로 — 리플이 카드 모서리를 따른다(#813). 꺼진 칸도 색은 지금 그대로(Material disabled 색을 쓰지 않음)
    val content = contentColorFor(container)
    Card(
        onClick = onClick,
        modifier = Modifier.fillMaxWidth(),
        enabled = node.online,
        colors = CardDefaults.cardColors(
            containerColor = container,
            contentColor = content,
            disabledContainerColor = container,
            disabledContentColor = content,
        ),
    ) {
        Row(Modifier.padding(horizontal = 16.dp, vertical = 12.dp), verticalAlignment = Alignment.CenterVertically) {
            TextPill(node.country, MoonletTheme.colors.statusIdleBg)
            Text(node.name, style = MaterialTheme.typography.bodyLarge, modifier = Modifier.weight(1f).padding(start = 12.dp))
            if (active) Text("사용 중", style = MaterialTheme.typography.labelSmall, color = MoonletTheme.colors.success)
            StatusIndicator("", if (node.online) "live" else "blocked", StatusStyle.DOT, Modifier.padding(start = 10.dp))
            if (!node.online) Text("꺼짐", style = MaterialTheme.typography.labelSmall, modifier = Modifier.padding(start = 6.dp))
        }
    }
}

/** 사람이 읽기 좋은 바이트 단위(Android 알림에서도 쓴다). */
fun formatBytes(bytes: Long): String {
    val units = listOf("B", "KB", "MB", "GB", "TB")
    var value = bytes.toDouble()
    var unit = 0
    while (value >= 1024 && unit < units.lastIndex) {
        value /= 1024
        unit++
    }
    val rounded = if (unit == 0) value.toLong().toString() else ((value * 10).toLong() / 10.0).toString()
    return "$rounded ${units[unit]}"
}
