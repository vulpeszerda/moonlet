package com.stellaforge.moonlet.ui.components

import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Icon
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.stellaforge.moonlet.ui.common.ScreenScaffold
import com.stellaforge.moonlet.ui.theme.Inset
import com.stellaforge.moonlet.ui.theme.MoonletIcons
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.theme.Space

/*
 * 파일 탐색기(UX-262 안 B)에서 나온 공용 부품 — 디자인 시스템 docs/design-system.md "파일" 절.
 * 색·모양은 테마 토큰만 쓴다(화면 전용 hex 없음, LEADER-505).
 */

/**
 * 경로 표시줄: `기기 이름 › … › 지금 폴더`. [parts]는 (보일 이름, 경로) — 앞 것이 위 폴더. 가로로 밀리고 처음엔 끝(지금 폴더)이 보인다.
 * 지금 폴더는 굵게, 앞 조각을 누르면 [onOpen](그 경로).
 */
@Composable
fun PathBar(parts: List<Pair<String, String>>, onOpen: (String) -> Unit, modifier: Modifier = Modifier) {
    val c = MoonletTheme.colors
    val scroll = rememberScrollState()
    LaunchedEffect(parts) { scroll.scrollTo(scroll.maxValue) }
    Row(modifier.fillMaxWidth().horizontalScroll(scroll).testTag("path-bar"), verticalAlignment = Alignment.CenterVertically) {
        parts.forEachIndexed { i, (label, path) ->
            val last = i == parts.lastIndex
            if (i > 0) Text("›", color = c.textFaint, style = MaterialTheme.typography.bodyMedium, modifier = Modifier.padding(horizontal = 2.dp))
            Text(
                label,
                color = if (last) c.text else c.textMuted,
                fontWeight = if (last) FontWeight.Bold else FontWeight.Normal,
                style = MaterialTheme.typography.bodyMedium,
                maxLines = 1,
                modifier = Modifier.clip(RoundedCornerShape(6.dp))
                    .let { if (last) it else it.clickable { onOpen(path) } }
                    .padding(horizontal = 6.dp, vertical = 8.dp)
                    .testTag("path-$i"),
            )
        }
    }
}

/** 파일 목록 열 머리(넓은 창): [이름 · 수정일 · 크기]. 누르면 그 열로 정렬, 다시 누르면 뒤집기(▲ 오름 / ▼ 내림). */
@Composable
fun FileColumns(sort: String, desc: Boolean, onSort: (String) -> Unit, modifier: Modifier = Modifier) {
    val c = MoonletTheme.colors
    @Composable
    fun Head(key: String, label: String, m: Modifier, end: Boolean = false) {
        val on = key == sort
        Row(m.clip(RoundedCornerShape(6.dp)).clickable { onSort(key) }.padding(vertical = 8.dp, horizontal = 4.dp).testTag("col-$key"),
            horizontalArrangement = if (end) Arrangement.End else Arrangement.Start, verticalAlignment = Alignment.CenterVertically) {
            Text(label, color = if (on) c.text else c.textMuted, style = MaterialTheme.typography.labelLarge,
                fontWeight = if (on) FontWeight.Bold else FontWeight.Normal)
            if (on) Text(if (desc) " ▼" else " ▲", color = c.accent, style = MaterialTheme.typography.labelLarge)
        }
    }
    Row(modifier.fillMaxWidth().padding(horizontal = Inset.PAGE), verticalAlignment = Alignment.CenterVertically) {
        Head(SORT_NAME, "이름", Modifier.weight(1f))
        Head(SORT_MTIME, "수정일", Modifier.width(FileColumnDate))
        Head(SORT_SIZE, "크기", Modifier.width(FileColumnSize), end = true)
    }
}

const val SORT_NAME = "name"
const val SORT_SIZE = "size"
const val SORT_MTIME = "mtime"
val FileColumnDate = 120.dp
val FileColumnSize = 80.dp

/**
 * 격자 칸 하나: 104dp 정사각(썸네일 또는 종류 아이콘) + 이름 12sp 두 줄. [selected]면 강조 테두리 + 체크.
 * 길게 누르면 [onLongClick](선택 모드), 데스크톱 우클릭은 부르는 쪽 [modifier]가 받는다.
 */
@OptIn(ExperimentalFoundationApi::class)
@Composable
fun FileTile(
    name: String,
    selected: Boolean,
    onClick: () -> Unit,
    onLongClick: () -> Unit,
    modifier: Modifier = Modifier,
    picture: @Composable () -> Unit,
) {
    val c = MoonletTheme.colors
    val shape = RoundedCornerShape(12.dp)
    Column(modifier.width(FileTileSize).combinedClickable(onClick = onClick, onLongClick = onLongClick), horizontalAlignment = Alignment.CenterHorizontally) {
        Box(
            Modifier.size(FileTileSize).clip(shape).background(c.surface)
                .border(if (selected) 2.dp else 1.dp, if (selected) c.accent else c.line, shape),
            contentAlignment = Alignment.Center,
        ) {
            picture()
            if (selected) Box(Modifier.align(Alignment.TopEnd).padding(6.dp).size(20.dp).clip(RoundedCornerShape(10.dp)).background(c.accentFill),
                contentAlignment = Alignment.Center) {
                Icon(MoonletIcons.Check, contentDescription = "선택됨", tint = c.onAccent, modifier = Modifier.size(14.dp))
            }
        }
        Text(name, color = c.text, fontSize = 12.sp, lineHeight = 16.sp, maxLines = 2, overflow = TextOverflow.Ellipsis,
            textAlign = TextAlign.Center, modifier = Modifier.padding(top = Space.XS))
    }
}

val FileTileSize = 104.dp

/**
 * 전송 띠: 탭 바 위에 떠 있는 한 줄 "⬆ 올리는 중 2/5 · 38%" + 얇은 진행 막대. 누르면 [onClick](전송 시트).
 * 다크에서는 띠 면(surfaceRaised)과 탭 바(nav)가 그림자로 안 갈리니 색 명도 차로 가른다(UX-262 3절 시험).
 */
@Composable
fun TransferDock(label: String, progress: Float?, onClick: () -> Unit, modifier: Modifier = Modifier, icon: ImageVector? = null) {
    val c = MoonletTheme.colors
    val shape = RoundedCornerShape(14.dp)
    Column(
        modifier.fillMaxWidth().floatingShadow(shape, c.isDark).clip(shape).background(c.surfaceRaised)
            .border(floatingEdge(c), shape).clickable(onClick = onClick).testTag("transfer-dock"),
    ) {
        Row(Modifier.padding(horizontal = 14.dp, vertical = 10.dp), verticalAlignment = Alignment.CenterVertically) {
            icon?.let { Icon(it, contentDescription = null, tint = c.accent, modifier = Modifier.size(18.dp).padding(end = 2.dp)) }
            Text(label, color = c.text, style = MaterialTheme.typography.labelLarge, maxLines = 1, overflow = TextOverflow.Ellipsis,
                modifier = Modifier.padding(start = if (icon != null) 6.dp else 0.dp))
        }
        if (progress != null) LinearProgressIndicator(
            progress = { progress.coerceIn(0f, 1f) },
            modifier = Modifier.fillMaxWidth().height(3.dp),
            color = c.accent,
            trackColor = c.track,
            strokeCap = StrokeCap.Butt,
            gapSize = 0.dp,
            drawStopIndicator = {},
        )
    }
}

/**
 * 선택 모드 앱 바: [✕ · "N개 선택" · 동작…]. 화면 틀(ScreenScaffold)의 머리 줄을 이 모양으로 바꾼다 — 위 고정은 앱 바 하나(UP-252).
 * ✕(또는 뒤로)는 [onClear]로 선택을 끝낸다.
 */
@Composable
fun SelectionScaffold(count: Int, onClear: () -> Unit, actions: @Composable () -> Unit, scrolled: Boolean = false, content: @Composable () -> Unit) =
    ScreenScaffold(title = "${count}개 선택", loading = false, error = null, onBack = onClear, actions = actions,
        scrolled = scrolled, backIcon = MoonletIcons.Close, content = content)
