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

/** 창 제목·메뉴에 붙이는 한 줄. 꺼져 있으면 null. macOS(파일만, AR-51)는 "(파일만)". */
fun remoteLabel(status: RemoteStatus, filesOnly: Boolean = false): String? =
    if (status.enabled) (if (filesOnly) "원격 조종 허용됨(파일만)" else "원격 조종 허용됨") else null

/** '조종 중' 띠의 마지막 명령 이름. 파일 명령은 사람 말로. */
fun remoteOpLabel(op: String?): String = when (op) {
    "fs_roots", "fs_list", "fs_stat" -> "폴더 보기"
    "fs_preview" -> "미리보기"
    "fs_search" -> "파일 찾기"
    "fs_usage", "fs_scan" -> "저장 공간 보기"
    "fs_mkdir" -> "새 폴더"
    "fs_rename" -> "이름 바꾸기"
    "fs_trash" -> "휴지통으로"
    "fs_restore" -> "되살리기"
    "fs_move" -> "옮기기"
    "fs_send" -> "받기"
    "fs_recv" -> "올리기"
    else -> op.orEmpty()
}

/** 창 메뉴 막대 "원격 조종". 켜는 것은 여기서만 한다(서버·AI는 끄기만). 켜면 끌 때까지 유지된다. */
@Composable
fun FrameWindowScope.RemoteControlMenu(agent: RemoteControlAgent) {
    val status by agent.status.collectAsState()
    MenuBar {
        Menu("원격 조종") {
            val off = if (agent.filesOnly) "꺼짐 — 다른 기기의 Moonlet이 이 맥의 파일을 볼 수 없어요" else "꺼짐 — 맥미니 AI가 이 PC를 조종할 수 없어요"
            Item(remoteLabel(status, agent.filesOnly) ?: off, enabled = false, onClick = {})
            Separator()
            Item(if (agent.filesOnly) "원격 조종 허용(파일만)" else "이 기기 원격 조종 허용", enabled = !status.enabled, onClick = agent::enable)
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
        icon = MoonletAppIcon,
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
            val who = if (status.lastOp?.startsWith("fs_") == true) "맥미니에서 파일을 다루는 중" else "맥미니 AI가 조종 중"
            BasicText("$who · 마지막: ${remoteOpLabel(status.lastOp)} (${ago}초 전)", style = WHITE)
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
