package com.stellaforge.moonlet.desktop

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicText
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.DpSize
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.window.FrameWindowScope
import androidx.compose.ui.window.MenuBar
import androidx.compose.ui.window.Window
import androidx.compose.ui.window.WindowPosition
import androidx.compose.ui.window.rememberWindowState
import com.stellaforge.moonlet.core.remote.RemoteControlAgent
import com.stellaforge.moonlet.core.remote.RemoteStatus
import kotlinx.coroutines.delay
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import kotlin.time.Duration.Companion.hours

private val TIME = DateTimeFormatter.ofPattern("HH:mm").withZone(ZoneId.systemDefault())
private val DATE_TIME = DateTimeFormatter.ofPattern("M/d HH:mm").withZone(ZoneId.systemDefault())

/** 창 제목·메뉴에 붙이는 한 줄. 꺼져 있으면 null. */
fun remoteLabel(status: RemoteStatus, nowMillis: Long = System.currentTimeMillis()): String? {
    if (!status.enabled) return null
    val until = status.untilMillis ?: return "원격 조종 허용됨(끌 때까지)"
    val sameDay = until - nowMillis < 20 * 3_600_000L
    return "원격 조종 허용됨(${(if (sameDay) TIME else DATE_TIME).format(Instant.ofEpochMilli(until))}까지)"
}

/** 창 메뉴 막대 "원격 조종". 켜는 것은 여기서만 한다(서버·AI는 끄기만). */
@Composable
fun FrameWindowScope.RemoteControlMenu(agent: RemoteControlAgent) {
    val status by agent.status.collectAsState()
    MenuBar {
        Menu("원격 조종") {
            Item(remoteLabel(status) ?: "꺼짐 — 맥미니 AI가 이 PC를 조종할 수 없어요", enabled = false, onClick = {})
            Separator()
            Item("이 기기 원격 조종 허용 — 8시간(기본)", onClick = { agent.enable(8.hours) })
            Item("이 기기 원격 조종 허용 — 1시간", onClick = { agent.enable(1.hours) })
            Item("이 기기 원격 조종 허용 — 끌 때까지", onClick = { agent.enable(null) })
            Separator()
            Item("원격 조종 끄기", enabled = status.enabled, onClick = agent::disable)
        }
    }
}

/**
 * 마지막 명령 뒤 [SHOW_MILLIS] 동안 화면 위쪽 가운데에 늘 위에 뜨는 작은 창: "맥미니 AI가 조종 중 · 마지막: click (5초 전) · [끊기]".
 * 포커스를 가져가지 않아야 AI가 치는 글자가 엉뚱한 곳에 가지 않는다.
 */
@Composable
fun RemoteControlIndicator(agent: RemoteControlAgent) {
    val status by agent.status.collectAsState()
    val now = remember { mutableLongStateOf(System.currentTimeMillis()) }
    LaunchedEffect(status.lastAtMillis) {
        while (true) {
            now.longValue = System.currentTimeMillis()
            delay(1_000)
        }
    }
    val last = status.lastAtMillis ?: return
    val ago = (now.longValue - last) / 1000
    if (!status.enabled || ago * 1000 > SHOW_MILLIS) return
    Window(
        onCloseRequest = {},
        title = "Moonlet 원격 조종 중",
        state = rememberWindowState(position = WindowPosition(Alignment.TopCenter), size = DpSize(440.dp, 44.dp)),
        undecorated = true,
        transparent = true,
        resizable = false,
        alwaysOnTop = true,
        focusable = false,
    ) {
        Row(
            Modifier.fillMaxSize().background(Color(0xE6B3261E), RoundedCornerShape(0.dp, 0.dp, 10.dp, 10.dp)).padding(start = 14.dp, end = 4.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.SpaceBetween,
        ) {
            BasicText("맥미니 AI가 조종 중 · 마지막: ${status.lastOp} (${ago}초 전)", style = WHITE)
            BasicText(
                "끊기",
                Modifier.clip(RoundedCornerShape(6.dp)).background(Color(0x33FFFFFF)).clickable(onClick = agent::disable)
                    .padding(horizontal = 12.dp, vertical = 6.dp),
                style = WHITE.copy(fontWeight = FontWeight.Bold),
            )
        }
    }
}

private const val SHOW_MILLIS = 60_000L
private val WHITE = TextStyle(color = Color.White, fontSize = 13.sp)
