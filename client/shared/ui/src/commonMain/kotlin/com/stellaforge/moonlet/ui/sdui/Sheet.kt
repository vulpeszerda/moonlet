package com.stellaforge.moonlet.ui.sdui

import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.background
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
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.selection.DisableSelection
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.rotate
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.ui.components.LocalScreenBackground
import com.stellaforge.moonlet.ui.theme.MoonletIcons
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.theme.Space
import kotlinx.serialization.json.JsonObject

/*
 * 렌더러 12 — 그리핀을 Claude 앱 모양으로(DV-432, LEADER-470·472).
 * 바텀시트(명령 sheet, 입력창 [+]) · 접힌 한 줄(disclosure) · 움직이는 점(status style="working").
 */

/** 시트 안에서 명령을 누르면 시트를 먼저 닫고 실행한다(안에서 또 sheet를 열면 그 시트로 바뀐다). */
internal fun RenderScope.closingWith(close: () -> Unit) = RenderScope(
    baseUrl, form, onCommands = { close(); onCommands(it) }, onEdit = onEdit, onUnknown = onUnknown, upload = upload,
)

/** 바텀시트 면: 손잡이 아래 [✕] · 가운데 굵은 제목 · 내용(얇은 간격의 둥근 카드들). 실제 시트와 스냅샷이 같이 쓴다. */
@Composable
internal fun SheetFrame(title: String, onClose: () -> Unit, content: @Composable () -> Unit) {
    val c = MoonletTheme.colors
    CompositionLocalProvider(LocalScreenBackground provides c.bg) {
        Column(Modifier.fillMaxWidth().background(c.bg).padding(horizontal = Space.LG).padding(bottom = Space.XL).testTag("sheet")) {
            Box(Modifier.fillMaxWidth().height(48.dp)) {
                IconButton(onClick = onClose, modifier = Modifier.align(Alignment.CenterStart).testTag("sheet-close")) {
                    Icon(MoonletIcons.Close, contentDescription = "닫기", tint = c.text)
                }
                Text(title, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold, color = c.text,
                    maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.align(Alignment.Center).padding(horizontal = 56.dp))
            }
            Spacer(Modifier.height(Space.SM))
            Column(verticalArrangement = Arrangement.spacedBy(Space.SM)) { content() }
        }
    }
}

/** 명령 sheet의 내용: 서버 노드를 지금 화면과 같은 폼·액션으로. */
@Composable
internal fun SheetBody(command: JsonObject, scope: RenderScope) {
    // 본문 글은 고를 수 있다(DV-469). 누르는 줄은 UiNode가 고르기에서 뺀다. SelectionContainer는 자식을 겹쳐 놓으므로
    // SheetFrame과 같은 간격의 Column으로 한 번 감싼다.
    SelectableText {
        Column(verticalArrangement = Arrangement.spacedBy(Space.SM)) {
            command.objects("body").forEach { UiNode(it, scope, Modifier.fillMaxWidth()) }
        }
    }
}

/** 모달 바텀시트(위 모서리 28dp, 아주 어두운 면). 길면 안에서 스크롤한다. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
internal fun BottomSheet(onDismiss: () -> Unit, content: @Composable () -> Unit) {
    val c = MoonletTheme.colors
    ModalBottomSheet(
        onDismissRequest = onDismiss,
        sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true),
        shape = RoundedCornerShape(topStart = 28.dp, topEnd = 28.dp),
        containerColor = c.bg,
        contentColor = c.text,
    ) {
        Column(Modifier.verticalScroll(rememberScrollState())) { content() }
    }
}

/** 화면이 연 sheet 명령 하나를 띄운다. */
@Composable
internal fun ServerSheet(command: JsonObject, scope: RenderScope, onDismiss: () -> Unit) {
    BottomSheet(onDismiss) {
        SheetFrame(command.str("title").orEmpty(), onDismiss) { SheetBody(command, scope.closingWith(onDismiss)) }
    }
}

/**
 * 입력창 [+] 시트(LEADER-470 #2): 위에 큰 타일(사진·파일) — 고르면 입력창 첨부로 —, 아래에 서버가 준 composer.menu.
 * 타일은 고를 수 있는 기기에서만(iOS·웹은 아직 없음). 카메라는 아직 없다.
 */
@Composable
internal fun PlusSheetContent(onPhotos: (() -> Unit)?, onFiles: (() -> Unit)?, menu: List<JsonObject>, scope: RenderScope) {
    if (onPhotos != null || onFiles != null) {
        Row(horizontalArrangement = Arrangement.spacedBy(Space.SM)) {
            onPhotos?.let { PickTile(MoonletIcons.Photo, "사진", it, Modifier.weight(1f).testTag("plus-photos")) }
            onFiles?.let { PickTile(MoonletIcons.File, "파일", it, Modifier.weight(1f).testTag("plus-files")) }
        }
    }
    menu.forEach { UiNode(it, scope, Modifier.fillMaxWidth()) }
}

@Composable
private fun PickTile(icon: ImageVector, label: String, onClick: () -> Unit, modifier: Modifier) {
    val c = MoonletTheme.colors
    Surface(onClick = onClick, modifier = modifier, shape = RoundedCornerShape(20.dp), color = c.surface, contentColor = c.text) {
        Column(Modifier.padding(vertical = Space.LG), horizontalAlignment = Alignment.CenterHorizontally) {
            Box(Modifier.size(48.dp).background(c.text.copy(alpha = 0.10f), CircleShape), contentAlignment = Alignment.Center) {
                Icon(icon, contentDescription = null, modifier = Modifier.size(24.dp))
            }
            Spacer(Modifier.height(Space.SM))
            Text(label, style = MaterialTheme.typography.bodyLarge)
        }
    }
}

/** 접힌 한 줄(렌더러 12 disclosure): 회색 제목 + ›. 누르면 아래에 내용을 펼친다(›가 아래를 본다). */
@Composable
internal fun UiDisclosure(node: JsonObject, scope: RenderScope, modifier: Modifier) {
    val c = MoonletTheme.colors
    var open by remember { mutableStateOf(node.bool("open") == true) }
    Column(modifier.common(node, scope).fillMaxWidth()) {
        // 제목 줄은 누르는 곳이라 고르기에서 빼고, 펼친 내용(도구 출력 등)은 고를 수 있게 둔다(DV-469).
        DisableSelection {
            Row(
                Modifier.clickable { open = !open }.padding(vertical = Space.XS).testTag("disclosure"),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text(node.str("title").orEmpty(), style = MaterialTheme.typography.bodyMedium, color = c.textMuted,
                    maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f, fill = false))
                Spacer(Modifier.width(Space.XS))
                Icon(MoonletIcons.ChevronRight, contentDescription = if (open) "접기" else "펼치기", tint = c.textMuted,
                    modifier = Modifier.size(18.dp).rotate(if (open) 90f else 0f))
            }
        }
        if (open) {
            Column(Modifier.padding(start = Space.SM, top = Space.XS), verticalArrangement = Arrangement.spacedBy(Space.XS)) {
                node.objects("children").forEach { UiNode(it, scope) }
            }
        }
    }
}

/** 작업 중 표시: 강조색 점 셋이 차례로 밝아지고 + 짧은 상태 글(Claude 앱 "Noodling…"). */
@Composable
internal fun WorkingStatus(label: String, modifier: Modifier = Modifier) {
    val c = MoonletTheme.colors
    val beat by rememberInfiniteTransition(label = "working").animateFloat(
        0f, 3f, infiniteRepeatable(tween(1200), RepeatMode.Restart), label = "beat",
    )
    Row(modifier.padding(vertical = Space.XS).testTag("working"), verticalAlignment = Alignment.CenterVertically) {
        repeat(3) { i ->
            val lit = beat.toInt() == i
            Box(Modifier.padding(end = 3.dp).size(6.dp).alpha(if (lit) 1f else 0.35f).background(c.accent, CircleShape))
        }
        Spacer(Modifier.width(Space.SM))
        Text(label, style = MaterialTheme.typography.bodyMedium, color = c.accent, maxLines = 1, overflow = TextOverflow.Ellipsis)
    }
}
