package com.stellaforge.moonlet.ui.files

import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.produceState
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.input.pointer.isSecondaryPressed
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import coil3.compose.AsyncImage
import com.stellaforge.moonlet.core.files.FileEntry
import com.stellaforge.moonlet.core.files.FileFavorite
import com.stellaforge.moonlet.core.files.FileRecent
import com.stellaforge.moonlet.core.files.FileTarget
import com.stellaforge.moonlet.ui.components.CardVariant
import com.stellaforge.moonlet.ui.components.ListGroup
import com.stellaforge.moonlet.ui.components.ListRow
import com.stellaforge.moonlet.ui.components.MoonletCard
import com.stellaforge.moonlet.ui.theme.Inset
import com.stellaforge.moonlet.ui.theme.MoonletIcons
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.theme.Space
import kotlinx.coroutines.launch
import kotlin.time.Clock
import kotlin.time.ExperimentalTime

/*
 * '파일' 첫 화면 맨 위 즐겨찾기 폴더·최근 연 파일(집주인 지시 LEADER-1361 5번, 결정 UP-411 = A, 설계 UX-434).
 * 위에서부터 즐겨찾기 카드 → 최근 연 파일 카드 → 기기 카드. 둘 다 비면 카드를 그리지 않는다(지금 화면과 같음).
 * 목록은 서버(`/api/files/home`)에 있어 휴대폰·PC 어디서 열어도 같다. "이 기기"(local)는 기기마다 다른 곳이라 넣지 않는다.
 */

/** 처음 보일 최근 줄 수 — 넘으면 맨 아래 "더 보기"(누르면 서버가 주는 20개까지). */
internal const val RECENT_FOLDED = 5

/** 즐겨찾기·최근이 바뀌었다는 표시 — 넓은 창에서 옆 칸(폴더)에서 넣고 빼도 왼쪽 첫 화면이 다시 읽는다. */
internal object FilesHomeSignal {
    var version by mutableIntStateOf(0)
        private set

    fun bump() { version++ }
}

/** 첫 화면 줄 하나(즐겨찾기·최근 공통). [offline]이면 흐리게 + 둘째 줄 끝 "· 꺼져 있음". */
internal class HomeRow(
    val target: String,
    val path: String,
    val title: String,
    val sub: String,
    val offline: Boolean,
    /** 최근 줄만: 파일(그림이면 썸네일). 즐겨찾기 줄은 null(폴더). */
    val file: FileEntry? = null,
)

/** 경로의 구분자 — Windows 경로(`C:\…`)면 `\`(찾기 결과와 같은 판단). */
internal fun sepOf(path: String): String = if ('\\' in path || Regex("^[A-Za-z]:").containsMatchIn(path)) "\\" else "/"

/** 파일 메뉴에서 열거나 받은 파일을 최근 목록 맨 위에(서재·이 기기는 쌓지 않는다). 실패는 조용히 — 다음에 열 때 다시. */
internal fun recordRecent(host: com.stellaforge.moonlet.ui.sdui.NativeHost, target: String, path: String, name: String) {
    if (target == com.stellaforge.moonlet.core.files.LOCAL_TARGET) return
    host.scope.launch {
        try {
            host.core.files.addRecent(target, path, name)
            FilesHomeSignal.bump()
        } catch (e: com.stellaforge.moonlet.core.network.ApiException) {
        }
    }
}

/** 경로 끝 두 칸("Documents/세금"). 한 칸뿐이면 그것만, 뿌리면 경로 그대로. */
internal fun pathTail(path: String): String {
    val sep = sepOf(path)
    val parts = path.split(sep.first()).filter { it.isNotEmpty() }
    return if (parts.isEmpty()) path else parts.takeLast(2).joinToString(sep) { displayName(it) }
}

/** 폴더 이름(경로 마지막 칸). 뿌리(`/`, `C:\`)면 경로 그대로. */
internal fun folderName(path: String): String =
    path.split(sepOf(path).first()).lastOrNull { it.isNotEmpty() }?.let(::displayName) ?: path

/** 대상 이름 — 기기 목록에 없으면(지운 기기 등) `기기 <앞 8자>`. 꺼짐 = 목록의 그 기기가 준비 안 됨(목록에 없어도 꺼짐). */
private fun nameOf(target: String, targets: List<FileTarget>) =
    targets.firstOrNull { it.id == target }?.name ?: "기기 ${target.take(8)}"

private fun offline(target: String, targets: List<FileTarget>) = targets.firstOrNull { it.id == target }?.ready != true

private fun withOff(sub: String, off: Boolean) = if (off) "$sub · 꺼져 있음" else sub

internal fun favoriteRows(favs: List<FileFavorite>, targets: List<FileTarget>): List<HomeRow> = favs.map { f ->
    val off = offline(f.target, targets)
    HomeRow(f.target, f.path, folderName(f.path), withOff("${nameOf(f.target, targets)} · ${pathTail(f.path)}", off), off)
}

/** 최근 줄: 이름 / "기기 이름 · 3시간 전"(1분 안 "방금", 하루 넘으면 "12월 14일 23:10"). */
@OptIn(ExperimentalTime::class)
internal fun recentRows(recent: List<FileRecent>, targets: List<FileTarget>, nowMillis: Long = Clock.System.now().toEpochMilliseconds()): List<HomeRow> =
    recent.map { r ->
        val off = offline(r.target, targets)
        val sub = listOfNotNull(nameOf(r.target, targets), lastSeenLabel(r.openedAt, nowMillis)).joinToString(" · ")
        HomeRow(r.target, r.path, displayName(r.name), withOff(sub, off), off, FileEntry(r.name, r.path, "file"))
    }

/** 줄 누르기 + 길게 누르기(데스크톱 우클릭도) → [onMenu]. */
@OptIn(ExperimentalFoundationApi::class)
private fun Modifier.homeRowClicks(key: String, onOpen: () -> Unit, onMenu: () -> Unit): Modifier =
    pointerInput(key) {
        awaitPointerEventScope {
            while (true) {
                val ev = awaitPointerEvent()
                if (ev.type == PointerEventType.Press && ev.buttons.isSecondaryPressed) { onMenu(); ev.changes.forEach { it.consume() } }
            }
        }
    }.combinedClickable(onClick = onOpen, onLongClick = onMenu)

/** [onMenu]가 null이면(보내기 받는 곳 시트) 길게 누르기 없이 누르기만, 꺼진 줄은 누를 수 없다. */
@Composable
private fun HomeListCard(title: String, tag: String, rows: List<HomeRow>, onOpen: (HomeRow) -> Unit, onMenu: ((HomeRow) -> Unit)?,
                         leading: @Composable (HomeRow) -> Unit, footer: (@Composable () -> Unit)? = null) {
    val c = MoonletTheme.colors
    MoonletCard(Modifier.fillMaxWidth().testTag(tag), variant = CardVariant.ELEVATED) {
        // 머리는 기기 카드 머리와 같은 글·여백(titleSmall), 아이콘 없이
        Text(title, style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.Bold, color = c.text,
            modifier = Modifier.padding(horizontal = Inset.PAGE, vertical = Space.MD))
        HorizontalDivider(thickness = 0.5.dp, color = c.line)
        ListGroup(rows.map { row ->
            @Composable {
                val color = if (row.offline) c.textMuted else androidx.compose.ui.graphics.Color.Unspecified
                if (onMenu == null) ListRow(row.title, supporting = row.sub, leading = { leading(row) }, headlineColor = color,
                    modifier = Modifier.testTag("$tag-row-${row.title}"), onClick = if (row.offline) null else ({ onOpen(row) }))
                else ListRow(row.title, supporting = row.sub, leading = { leading(row) }, headlineColor = color,
                    modifier = Modifier.homeRowClicks("${row.target}|${row.path}", { onOpen(row) }, { onMenu(row) })
                        .testTag("$tag-row-${row.title}"))
            }
        } + listOfNotNull(footer))
    }
}

/**
 * 1. 즐겨찾기 카드(있을 때만 부른다): 폴더 아이콘 + 폴더 이름 / 기기 이름 · 경로 끝 두 칸.
 * 보내기 받는 곳 시트(7번)도 같은 카드를 [onMenu] = null로 다시 쓴다(꺼진 기기 줄은 흐리게, 누를 수 없음).
 */
@Composable
internal fun FavoritesCard(rows: List<HomeRow>, onOpen: (HomeRow) -> Unit, onMenu: ((HomeRow) -> Unit)?, tag: String = "files-favorites") {
    val c = MoonletTheme.colors
    HomeListCard("즐겨찾기", tag, rows, onOpen, onMenu, leading = { row ->
        Icon(MoonletIcons.Folder, contentDescription = null, tint = if (row.offline) c.textMuted else c.accent, modifier = Modifier.size(24.dp))
    })
}

/**
 * 2. 최근 연 파일 카드(있을 때만 부른다): 5줄 + 넘으면 맨 아래 "더 보기"(누르면 [onExpand] — 20개까지 펼침).
 * 그림 파일은 켜진 기기면 썸네일([thumb]), 아니면 파일 아이콘.
 */
@Composable
internal fun RecentCard(
    rows: List<HomeRow>, expanded: Boolean, onExpand: () -> Unit, onOpen: (HomeRow) -> Unit, onMenu: (HomeRow) -> Unit,
    thumb: suspend (target: String, path: String) -> ByteArray? = { _, _ -> null },
) {
    val c = MoonletTheme.colors
    val shown = if (expanded) rows else rows.take(RECENT_FOLDED)
    val more: (@Composable () -> Unit)? = if (!expanded && rows.size > RECENT_FOLDED) ({
        ListRow("더 보기", headlineColor = c.accent, modifier = Modifier.testTag("files-recent-more"), onClick = onExpand)
    }) else null
    HomeListCard("최근 연 파일", "files-recent", shown, onOpen, onMenu, footer = more, leading = { row ->
        val e = row.file
        val wantsThumb = e != null && e.isImage && !row.offline
        val bytes by produceState<ByteArray?>(null, row.target, row.path, wantsThumb) { if (wantsThumb) value = thumb(row.target, row.path) }
        val img = bytes
        if (img != null) AsyncImage(img, contentDescription = null, contentScale = ContentScale.Crop, modifier = Modifier.size(40.dp).clip(RoundedCornerShape(6.dp)))
        else Icon(e?.icon() ?: MoonletIcons.FilePlain, contentDescription = null, tint = c.textMuted, modifier = Modifier.size(24.dp))
    })
}

/** 길게 누르기 시트 본문: 즐겨찾기 = "즐겨찾기에서 빼기" · 최근 = "목록에서 지우기"·"들어 있는 폴더 열기". */
@Composable
internal fun HomeRowSheetBody(favorite: Boolean, onRemove: () -> Unit, onOpenFolder: () -> Unit) {
    Column(Modifier.padding(bottom = Space.LG)) {
        if (favorite) {
            ListRow("즐겨찾기에서 빼기", leading = { Icon(MoonletIcons.Close, contentDescription = null) },
                modifier = Modifier.testTag("home-row-unfavorite"), onClick = onRemove)
        } else {
            ListRow("목록에서 지우기", leading = { Icon(MoonletIcons.Close, contentDescription = null) },
                modifier = Modifier.testTag("home-row-forget"), onClick = onRemove)
            ListRow("들어 있는 폴더 열기", leading = { Icon(MoonletIcons.Folder, contentDescription = null) },
                modifier = Modifier.testTag("home-row-folder"), onClick = onOpenFolder)
        }
    }
}
