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
import androidx.compose.foundation.layout.WindowInsetsSides
import androidx.compose.foundation.layout.only
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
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
import androidx.compose.material3.Text
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.material3.surfaceColorAtElevation
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.rotate
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.core.ui.FoldStore
import com.stellaforge.moonlet.ui.common.appSafeInsets
import com.stellaforge.moonlet.ui.components.Elevation
import com.stellaforge.moonlet.ui.components.IconTile
import com.stellaforge.moonlet.ui.components.LocalScreenBackground
import com.stellaforge.moonlet.ui.theme.LocalMoonletColors
import com.stellaforge.moonlet.ui.theme.MoonletIcons
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.theme.Radius
import com.stellaforge.moonlet.ui.theme.Space
import kotlinx.serialization.json.JsonObject

/*
 * 렌더러 12 — 그리핀을 Claude 앱 모양으로(DV-432, LEADER-470·472).
 * 바텀시트(명령 sheet, 입력창 [+]) · 접힌 한 줄(disclosure) · 움직이는 점(status style="working").
 */

/**
 * 시트 안에서 명령을 누르면 시트를 먼저 닫고 실행한다(안에서 또 sheet를 열면 그 시트로 바뀐다).
 * 명령이 없는 누름(action 없는 칩 — 값만 고름)은 닫지 않는다: 시각 시트의 [6시]가 시트를 닫아 [확인]을 못 눌렀다(DV-757).
 */
internal fun RenderScope.closingWith(close: () -> Unit) = RenderScope(
    baseUrl, form, onCommands = { if (it.isNotEmpty()) { close(); onCommands(it) } }, onEdit = onEdit, onUnknown = onUnknown, upload = upload,
)

/**
 * 바텀시트 면: 손잡이 아래 [✕] · 가운데 굵은 제목 · 내용(얇은 간격의 둥근 카드들). 실제 시트와 스냅샷이 같이 쓴다.
 * 라이트 바탕은 bg_grouped — 시트 안은 카드 묶음이라 Moonlet 카드 화면처럼 회색 바탕 + 흰 카드로 나뉜다(moonlet #181, LEADER-505).
 * 다크는 높이만큼 tint로 밝힌다(LEADER-850·857): 면 [Elevation.SHEET](0dp = surface) · 안 카드·타일(surface) [Elevation.SHEET_CARD] ·
 * 원형 아이콘 면 line_strong(tint는 3dp → 12dp가 ΔL* 5.1뿐이라 가장 높은 면 토큰) · 구분선 line_strong.
 * 시트에 진짜 tonalElevation을 주면 안 카드도 같은 높이로 칠해져 시트와 같아지므로, 높이 대신 색을 다시 정해 감싼다.
 */
@Composable
internal fun SheetFrame(title: String, onClose: () -> Unit, content: @Composable () -> Unit) {
    SheetColors {
        val c = MoonletTheme.colors
        Column(Modifier.fillMaxWidth().background(c.bgGrouped).padding(horizontal = Space.LG).padding(bottom = Space.XL).testTag("sheet")) {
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

/** 시트 면 색: 다크 = tint 0dp([Elevation.SHEET], = surface), 라이트 = bg_grouped. [BottomSheet]와 스냅샷의 시트 면이 같이 쓴다. */
@Composable
internal fun sheetSurfaceColor(): Color {
    val c = MoonletTheme.colors
    return if (c.isDark) MaterialTheme.colorScheme.surfaceColorAtElevation(Elevation.SHEET) else c.bgGrouped
}

/** 시트 안 색을 다크에서만 한 단계씩 올려 감싼다([SheetFrame] 설명). 라이트는 그대로. */
@Composable
private fun SheetColors(content: @Composable () -> Unit) {
    val c = MoonletTheme.colors
    if (!c.isDark) {
        CompositionLocalProvider(LocalScreenBackground provides c.bgGrouped, content = content)
        return
    }
    val scheme = MaterialTheme.colorScheme
    val sheet = scheme.surfaceColorAtElevation(Elevation.SHEET)
    val inner = c.copy(bg = sheet, bgGrouped = sheet, surface = scheme.surfaceColorAtElevation(Elevation.SHEET_CARD), line = c.lineStrong)
    CompositionLocalProvider(LocalMoonletColors provides inner, LocalScreenBackground provides sheet) {
        MaterialTheme(colorScheme = scheme.copy(surfaceContainerHigh = c.lineStrong), content = content)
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

/** 모달 바텀시트(위 모서리 28dp, 면은 [SheetFrame]과 같은 [sheetSurfaceColor] — 높이(tonalElevation)는 0, 색으로 칠한다). 길면 안에서 스크롤한다. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
internal fun BottomSheet(onDismiss: () -> Unit, content: @Composable () -> Unit) {
    val c = MoonletTheme.colors
    com.stellaforge.moonlet.ui.common.CoversWeb()
    ModalBottomSheet(
        onDismissRequest = onDismiss,
        sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true),
        shape = RoundedCornerShape(topStart = 28.dp, topEnd = 28.dp),
        containerColor = sheetSurfaceColor(),
        contentColor = c.text,
        // 아래(내비게이션 바·키보드)는 시트 바깥 padding이 아니라 스크롤 안쪽 여백으로 둔다 — 긴 시트의 내용이 제스처 바 뒤까지
        // 그려지고, 맨 아래까지 내리면 마지막 줄이 그 위에 선다(DV-494). 위·좌우는 그대로 안전 영역만큼 들인다.
        contentWindowInsets = { appSafeInsets.only(WindowInsetsSides.Top + WindowInsetsSides.Horizontal) },
        dragHandle = { SheetHandle() },
    ) {
        Column(Modifier.verticalScroll(rememberScrollState()).windowInsetsPadding(appSafeInsets.only(WindowInsetsSides.Bottom))) { content() }
    }
}

/**
 * 시트 손잡이: M3 기본 손잡이와 같은 막대(32×4dp, onSurfaceVariant 40%)에 여백만 위 8 · 아래 4dp.
 * 기본(BottomSheetDefaults.DragHandle)은 위아래 22dp씩이라 시트 위가 뚱뚱해 보였다 — Claude 앱 시트만큼 좁힌다(LEADER-863, UX-215).
 * 기본은 여백을 안에서 붙여 modifier로 못 줄이므로 직접 그린다. 실제 시트와 스냅샷이 같이 쓴다.
 */
@Composable
internal fun SheetHandle() {
    Box(Modifier.fillMaxWidth().padding(top = Space.SM, bottom = Space.XS).testTag("sheet-handle"), contentAlignment = Alignment.Center) {
        Box(Modifier.size(width = 32.dp, height = 4.dp).background(MaterialTheme.colorScheme.onSurfaceVariant.copy(alpha = 0.4f), CircleShape))
    }
}

/** 화면이 연 sheet 명령 하나를 띄운다. */
@Composable
internal fun ServerSheet(command: JsonObject, scope: RenderScope, onDismiss: () -> Unit) {
    BottomSheet(onDismiss) {
        SheetFrame(command.str("title").orEmpty(), onDismiss) { SheetBody(command, scope.closingWith(onDismiss)) }
    }
}

/** 입력창 [+] 시트의 타일 동작. null이면 그 타일을 숨긴다(그 기기에서 못 함 — 데스크톱은 카메라 없음). */
internal data class PlusTiles(
    val photo: (() -> Unit)? = null,
    val video: (() -> Unit)? = null,
    val gallery: (() -> Unit)? = null,
    val files: (() -> Unit)? = null,
) {
    /** 누르면 시트를 먼저 닫고 연다. */
    fun closingWith(close: () -> Unit) = PlusTiles(photo?.then(close), video?.then(close), gallery?.then(close), files?.then(close))

    private fun (() -> Unit).then(close: () -> Unit): () -> Unit = { close(); this() }
}

/**
 * 입력창 [+] 시트(LEADER-470 #2): 위에 큰 타일 — 고르거나 찍으면 입력창 첨부로 —, 아래에 서버가 준 composer.menu.
 * 타일(LEADER-549): 윗줄 사진 찍기 · 동영상 찍기(카메라가 있는 기기만, 지금은 Android), 아랫줄 사진·동영상 · 파일(iOS·웹은 아직 없음).
 */
@Composable
internal fun PlusSheetContent(tiles: PlusTiles, menu: List<JsonObject>, scope: RenderScope) {
    PlusTilesGrid(tiles)
    menu.forEach { UiNode(it, scope, Modifier.fillMaxWidth()) }
}

/** [+] 시트 위의 큰 타일들(사진 찍기 · 동영상 찍기 · 사진·동영상 · 파일). 시트 아래 목록은 부르는 쪽이 잇는다(SDUI menu · 네이티브 그리핀). */
@Composable
internal fun PlusTilesGrid(tiles: PlusTiles) {
    val all = listOfNotNull(
        tiles.photo?.let { Triple(MoonletIcons.Camera, "사진 찍기", it) to "plus-camera" },
        tiles.video?.let { Triple(MoonletIcons.Video, "동영상 찍기", it) to "plus-video" },
        tiles.gallery?.let { Triple(MoonletIcons.Photo, "사진·동영상", it) to "plus-photos" },
        tiles.files?.let { Triple(MoonletIcons.File, "파일", it) to "plus-files" },
    )
    // 한 줄에 둘씩 — 넷이 한 줄이면 폰 폭에서 "동영상 찍기"가 잘린다
    all.chunked(2).forEach { row ->
        Row(horizontalArrangement = Arrangement.spacedBy(Space.SM)) {
            row.forEach { (tile, tag) -> IconTile(tile.first, tile.second, tile.third, Modifier.weight(1f).testTag(tag)) }
        }
    }
}

/**
 * 접힌 한 줄(렌더러 12 disclosure): 회색 제목 + ›. 누르면 아래에 내용을 펼친다(›가 아래를 본다).
 * 렌더러 18: head가 있으면 제목 글 대신 그 노드를 줄 폭 가득(› 앞까지) 그린다 — 점·번호·제목 한 줄(그리핀 tf 진행 띠, LEADER-587).
 * scroll이면 펼친 내용이 받은 높이를 넘을 때 내용만 스크롤하고 머리 줄은 그대로 둔다(화면 dock의 높이 한도 안에서).
 * 렌더러 19: remember 이름이 있으면 사람이 접고 펼친 상태를 기기에 기억해, 화면을 다시 열어도 그대로 둔다(LEADER-590).
 */
@Composable
internal fun UiDisclosure(node: JsonObject, scope: RenderScope, modifier: Modifier) {
    val c = MoonletTheme.colors
    val folds = LocalFoldStore.current
    val name = node.str("remember")
    var open by remember(name) { mutableStateOf(name?.let { folds?.get(it) } ?: (node.bool("open") == true)) }
    val head = node.obj("head")
    Column(modifier.common(node, scope).fillMaxWidth()) {
        // 제목 줄은 누르는 곳이라 고르기에서 빼고, 펼친 내용(도구 출력 등)은 고를 수 있게 둔다(DV-469).
        DisableSelection {
            Row(
                Modifier.then(if (head != null) Modifier.fillMaxWidth().heightIn(min = DisclosureHeadHeight) else Modifier)
                    .clip(RoundedCornerShape(Radius.SM)).clickable { open = !open; if (name != null) folds?.put(name, open) }.padding(vertical = Space.XS).testTag("disclosure"),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                if (head != null) {
                    Box(Modifier.weight(1f)) { UiNode(head, scope) }
                } else {
                    Text(node.str("title").orEmpty(), style = MaterialTheme.typography.bodyMedium, color = c.textMuted,
                        maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f, fill = false))
                }
                Spacer(Modifier.width(Space.XS))
                Icon(MoonletIcons.ChevronRight, contentDescription = if (open) "접기" else "펼치기", tint = c.textMuted,
                    modifier = Modifier.size(18.dp).rotate(if (open) 90f else 0f))
            }
        }
        if (open) {
            val scroll = if (node.bool("scroll") == true) Modifier.weight(1f, fill = false).verticalScroll(rememberScrollState()) else Modifier
            // head를 쓰는 줄(띠의 행)은 들여 쓰지 않는다 — 폭을 다 쓴다(LEADER-587)
            Column(scroll.padding(start = if (head != null) 0.dp else Space.SM, top = Space.XS),
                verticalArrangement = Arrangement.spacedBy(Space.XS)) {
                node.objects("children").forEach { UiNode(it, scope) }
            }
        }
    }
}

/** disclosure remember(렌더러 19)를 기억할 곳. 화면 틀이 [com.stellaforge.moonlet.core.MoonletCore.folds]를 준다 — 없으면(시험 등) 기억하지 않는다. */
val LocalFoldStore = staticCompositionLocalOf<FoldStore?> { null }

/** head가 있는 disclosure 머리 줄의 최소 높이 — 손가락으로 누르기 좋은 크기(그리핀 tf 진행 띠의 접힌 한 줄·행). */
private val DisclosureHeadHeight = 40.dp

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
