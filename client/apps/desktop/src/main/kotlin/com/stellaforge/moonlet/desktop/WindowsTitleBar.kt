package com.stellaforge.moonlet.desktop

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicText
import androidx.compose.runtime.Composable
import androidx.compose.runtime.SideEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.input.pointer.PointerEventPass
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.jetbrains.JBR
import com.jetbrains.WindowDecorations.CustomTitleBar
import com.stellaforge.moonlet.core.remote.RemoteControlAgent
import java.awt.Frame
import java.awt.MouseInfo
import javax.swing.JMenuItem
import javax.swing.JPopupMenu
import javax.swing.SwingUtilities

/** Windows 제목 줄 높이(OS 기본과 같다). 앱 글·버튼은 이 아래에서 시작한다. */
internal val WindowsTitleBarHeight = 32.dp

/**
 * Windows: OS 제목 표시줄(아이콘·제목 글자)을 없애고 앱 바탕을 창 위끝까지 올린다(DV-658).
 * JetBrains Runtime의 사용자 정의 제목 표시줄이라 끌기·두 번 눌러 최대화·스냅·가장자리 크기 조절·최소화/최대화/닫기 버튼은 OS가 그대로 맡는다.
 * JetBrains Runtime이 아니면(일반 Java로 실행) null — 그때는 OS 제목 표시줄을 그대로 둔다.
 */
internal fun installWindowsTitleBar(frame: Frame): CustomTitleBar? = runCatching {
    if (!JBR.isWindowDecorationsSupported()) return null
    val decorations = JBR.getWindowDecorations()
    decorations.createCustomTitleBar().also {
        it.height = WindowsTitleBarHeight.value
        decorations.setCustomTitleBar(frame, it)
    }
}.getOrNull()

/** 창 위끝 제목 줄 자리. 빈 곳은 OS 제목 표시줄로 넘기고(끌기·스냅), 원격 조종 버튼은 앱이 받는다. */
@Composable
internal fun WindowsTitleBarArea(frame: Frame, titleBar: CustomTitleBar, dark: Boolean, remote: RemoteControlAgent?) {
    // OS가 그리는 최소화·최대화·닫기 버튼 색을 앱 바탕(라이트·다크)에 맞춘다
    SideEffect { titleBar.putProperty("controls.dark", dark) }
    Box(Modifier.fillMaxWidth().height(WindowsTitleBarHeight).titleBarHitTest(titleBar)) {
        // OS 창 버튼(오른쪽 약 138dp) 바로 왼쪽. 창이 뜨기 전에는 rightInset이 0일 수 있다.
        val buttons = titleBar.rightInset.takeIf { it > 0f } ?: 138f
        if (remote != null) RemoteControlButton(frame, remote, dark, Modifier.align(Alignment.CenterEnd).padding(end = buttons.dp + 8.dp))
    }
}

/**
 * 누른 자리를 앱이 받으면(버튼 등) 앱 영역, 아무도 안 받으면 OS 제목 표시줄로 알린다.
 * 그래야 빈 곳 끌기·두 번 누르기·스냅을 OS가 처리한다(JetBrains Runtime은 Compose 화면 전체를 앱 영역으로 본다).
 */
internal fun Modifier.titleBarHitTest(titleBar: CustomTitleBar): Modifier = pointerInput(titleBar) {
    awaitPointerEventScope {
        var pressedInApp = false
        while (true) {
            val event = awaitPointerEvent(PointerEventPass.Main)
            val consumed = event.changes.any { it.isConsumed }
            if (consumed || pressedInApp) {
                if (event.type == PointerEventType.Press) pressedInApp = true
                if (event.type == PointerEventType.Release) pressedInApp = false
                titleBar.forceHitTest(true)
            } else {
                titleBar.forceHitTest(false)
            }
        }
    }
}

/**
 * 제목 줄의 "원격 조종" 버튼 — 전의 창 메뉴 막대 "원격 조종"을 옮긴 것이다(메뉴 막대를 없앰, DV-658).
 * 누르면 같은 항목이 펼쳐진다. 켜는 것은 여기서만 한다(서버·AI는 끄기만).
 */
@Composable
private fun RemoteControlButton(frame: Frame, agent: RemoteControlAgent, dark: Boolean, modifier: Modifier) {
    val status by agent.status.collectAsState()
    val label = remoteLabel(status) ?: "원격 조종"
    val ink = if (dark) Color(0xFFE6EDF3) else Color(0xFF1F2328)
    BasicText(
        label,
        modifier.clip(RoundedCornerShape(6.dp))
            .background(if (status.enabled) Color(0x33B3261E) else ink.copy(alpha = 0.08f))
            .clickable { showRemoteControlMenu(frame, agent) }
            .padding(horizontal = 10.dp, vertical = 4.dp),
        style = TextStyle(color = ink, fontSize = 12.sp),
    )
}

private fun showRemoteControlMenu(frame: Frame, agent: RemoteControlAgent) {
    val status = agent.status.value
    val menu = JPopupMenu().apply {
        // Compose 화면 위에 뜨려면 가벼운(lightweight) 팝업이면 안 된다 — 화면 뒤에 가려진다
        isLightWeightPopupEnabled = false
        add(JMenuItem(remoteLabel(status) ?: "꺼짐 — 맥미니 AI가 이 PC를 조종할 수 없어요").apply { isEnabled = false })
        addSeparator()
        add(JMenuItem("이 기기 원격 조종 허용").apply { isEnabled = !status.enabled; addActionListener { agent.enable() } })
        addSeparator()
        add(JMenuItem("원격 조종 끄기").apply { isEnabled = status.enabled; addActionListener { agent.disable() } })
    }
    val at = MouseInfo.getPointerInfo()?.location ?: return
    SwingUtilities.convertPointFromScreen(at, frame)
    menu.show(frame, at.x, at.y)
}
