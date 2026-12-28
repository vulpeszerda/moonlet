package com.stellaforge.moonlet.ui.files

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.core.files.FileEntry
import com.stellaforge.moonlet.core.files.FileFavorite
import com.stellaforge.moonlet.core.files.LOCAL_TARGET
import com.stellaforge.moonlet.core.files.SendDest
import com.stellaforge.moonlet.core.network.ApiException
import com.stellaforge.moonlet.ui.common.FullScreenDialog
import com.stellaforge.moonlet.ui.common.LocalBottomBarInset
import com.stellaforge.moonlet.ui.common.LocalChromeVisibility
import com.stellaforge.moonlet.ui.common.LocalTopBar
import com.stellaforge.moonlet.ui.common.LocalTopBarInset
import com.stellaforge.moonlet.ui.common.NoTopBarInset
import com.stellaforge.moonlet.ui.common.ScreenScaffold
import com.stellaforge.moonlet.ui.common.SystemBarColors
import com.stellaforge.moonlet.ui.common.systemBarInsets
import com.stellaforge.moonlet.ui.components.ButtonVariant
import com.stellaforge.moonlet.ui.components.CardVariant
import com.stellaforge.moonlet.ui.components.ListGroup
import com.stellaforge.moonlet.ui.components.ListRow
import com.stellaforge.moonlet.ui.components.MoonletButton
import com.stellaforge.moonlet.ui.components.MoonletCard
import com.stellaforge.moonlet.ui.components.PathBar
import com.stellaforge.moonlet.ui.components.StatusIndicator
import com.stellaforge.moonlet.ui.sdui.BottomSheet
import com.stellaforge.moonlet.ui.sdui.NativeHost
import com.stellaforge.moonlet.ui.sdui.SheetFrame
import com.stellaforge.moonlet.ui.theme.Inset
import com.stellaforge.moonlet.ui.theme.MoonletIcons
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.theme.Space

/*
 * 기기끼리 바로 보내기(집주인 지시 LEADER-1361 7번, 설계 UX-434, 결정 UP-414 = C: 위치 시트 + 즐겨찾기 + "다른 폴더…").
 * 입구는 고른 상태 앱 바 ⋮ · 파일 줄 ⋮ · 미리보기 ⋮의 "다른 기기로 보내기" 한 줄(늘 보이는 버튼은 늘지 않음).
 * 보내기는 복사(원본은 그대로). 실제 전송은 core.fileTransfers.send — 전송 띠에 한 줄, 끝나면 "맥미니 문서로 보냈어요" + [열기].
 * 시트 맨 위 즐겨찾기 칸(5번 목록 `/api/files/home`을 다시 씀, DV-14314)은 즐겨찾기가 있을 때만 — 줄 꼴은 첫 화면 즐겨찾기 카드 그대로.
 */

/** 받는 곳을 고르는 흐름: 시트(기기마다 위치 줄) → 또는 "다른 폴더…" → 기기 고르기 → 폴더 고르기 화면. 고르면 보내기를 시작하고 닫는다. */
@Composable
internal fun SendFlow(host: NativeHost, from: String, fromName: String, entries: List<FileEntry>, onClose: () -> Unit) {
    var cards by remember { mutableStateOf<List<TargetCard>?>(null) }
    var error by remember { mutableStateOf<String?>(null) }
    var step by remember { mutableStateOf(SendStep.PLACES) }
    var picking by remember { mutableStateOf<TargetCard?>(null) }
    var favorites by remember { mutableStateOf<List<FileFavorite>>(emptyList()) }
    LaunchedEffect(Unit) {
        try { cards = targetCards(host, filesTargets(host)) } catch (e: ApiException) { error = e.message }
    }
    // 즐겨찾기는 못 읽어도 시트는 그대로(칸만 없음)
    LaunchedEffect(Unit) {
        favorites = try { host.core.files.home().favorites } catch (e: ApiException) { emptyList() }
    }
    fun go(card: TargetCard, dir: String, place: String) {
        // 이 휴대폰에 처음 보낼 때(허용 전) "모든 파일 접근"부터(UX-304 3절) — 허용 뒤 다시 고른다
        val access = host.core.localAccess
        if (card.target.id == LOCAL_TARGET && access != null && !access.granted) { access.request(); onClose(); return }
        val roots = card.roots ?: return
        val dest = SendDest(card.target.id, card.target.name, dir, place, roots.sep, roots.roots.firstOrNull()?.path ?: roots.sep)
        host.core.fileTransfers.send(from, fromName, entries, dest) { name, rest -> askConflict(name, rest) }
        onClose()
    }
    picking?.let { card ->
        FolderPicker(host, card, onPick = { dir -> go(card, dir, folderName(dir, card.roots?.sep ?: "/")) }, onClose = { picking = null })
        return
    }
    BottomSheet(onClose) {
        SheetFrame(if (step == SendStep.PLACES) "어디로 보낼까요" else "어느 기기로 보낼까요", onClose) {
            when {
                error != null -> Text(error.orEmpty(), color = MoonletTheme.colors.danger, modifier = Modifier.padding(horizontal = Inset.PAGE))
                cards == null -> Box(Modifier.fillMaxWidth().padding(Space.LG), contentAlignment = Alignment.Center) { CircularProgressIndicator(Modifier.size(24.dp)) }
                step == SendStep.PLACES -> SendPlacesBody(cards.orEmpty(), onPlace = { card, place -> go(card, place.path, place.name) },
                    onOther = { step = SendStep.DEVICES },
                    favorites = favoriteRows(favorites, cards.orEmpty().map { it.target }),
                    onFavorite = { row -> cards.orEmpty().firstOrNull { it.target.id == row.target }?.let { go(it, row.path, row.title) } })
                else -> SendDevicesBody(cards.orEmpty(), onPick = { picking = it })
            }
        }
    }
}

private enum class SendStep { PLACES, DEVICES }

/** 경로의 마지막 폴더 이름(보이는 이름) — 알림 글 "맥미니 사진으로 보냈어요". 드라이브 뿌리면 그대로("D:\"). */
internal fun folderName(dir: String, sep: String): String =
    displayName(dir.trimEnd(sep.first()).substringAfterLast(sep.first()).ifEmpty { dir })

/**
 * 받는 곳 시트 본문(UX-434 7번): 즐겨찾기 폴더(있을 때만) → 기기마다 묶음(머리 = 기기 이름, 줄 = 위치) → 맨 아래 "다른 폴더…".
 * 보내는 기기 자신도 둔다(같은 기기 다른 폴더로 복사). 준비 안 된 기기는 머리·줄을 흐리게(text_muted) + 머리 끝 상태("꺼져 있음"), 누를 수 없다.
 * 즐겨찾기 줄도 같다 — 꺼진 기기 줄은 흐리게 + "· 꺼져 있음", 누를 수 없다.
 */
@Composable
internal fun SendPlacesBody(
    cards: List<TargetCard>, onPlace: (TargetCard, Place) -> Unit, onOther: () -> Unit,
    favorites: List<HomeRow> = emptyList(), onFavorite: (HomeRow) -> Unit = {},
) {
    val c = MoonletTheme.colors
    if (favorites.isNotEmpty()) FavoritesCard(favorites, onFavorite, onMenu = null, tag = "send-favorites")
    cards.forEach { card ->
        val t = card.target
        MoonletCard(Modifier.fillMaxWidth().testTag("send-device-${t.id}"), variant = CardVariant.ELEVATED) {
            Row(Modifier.fillMaxWidth().padding(horizontal = Inset.PAGE, vertical = Space.MD), verticalAlignment = Alignment.CenterVertically) {
                Icon(MoonletIcons.Computer, contentDescription = null, tint = if (t.ready) c.accent else c.textMuted, modifier = Modifier.size(20.dp))
                Text(t.name, style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.Bold, color = if (t.ready) c.text else c.textMuted,
                    modifier = Modifier.weight(1f).padding(start = Space.SM))
                if (!t.ready) StatusIndicator(reasonPill(t.reason), if (t.reason == "offline") "idle" else "blocked")
            }
            if (card.places.isNotEmpty()) {
                HorizontalDivider(thickness = 0.5.dp, color = c.line)
                ListGroup(card.places.map { place ->
                    @Composable {
                        ListRow(place.name, leading = { Icon(if (place.drive) MoonletIcons.Computer else placeIconOf(place.name), contentDescription = null,
                            tint = if (t.ready) c.text else c.textMuted, modifier = Modifier.size(24.dp)) },
                            headlineColor = if (t.ready) c.text else c.textMuted,
                            modifier = Modifier.testTag("send-place-${t.id}-${place.name}"),
                            onClick = if (t.ready) ({ onPlace(card, place) }) else null)
                    }
                })
            }
        }
    }
    MoonletCard(Modifier.fillMaxWidth(), variant = CardVariant.ELEVATED) {
        ListRow("다른 폴더…", leading = { Icon(MoonletIcons.Folder, contentDescription = null, modifier = Modifier.size(24.dp)) },
            modifier = Modifier.testTag("send-other"), onClick = onOther)
    }
}

/** "다른 폴더…" 다음: 켜진 기기 고르기. 꺼진 기기는 흐리게, 누를 수 없다. */
@Composable
internal fun SendDevicesBody(cards: List<TargetCard>, onPick: (TargetCard) -> Unit) {
    val c = MoonletTheme.colors
    MoonletCard(Modifier.fillMaxWidth(), variant = CardVariant.ELEVATED) {
        ListGroup(cards.map { card ->
            @Composable {
                val ok = card.target.ready && card.roots != null
                ListRow(card.target.name, leading = { Icon(MoonletIcons.Computer, contentDescription = null, tint = if (ok) c.accent else c.textMuted, modifier = Modifier.size(24.dp)) },
                    headlineColor = if (ok) c.text else c.textMuted,
                    trailing = if (card.target.ready) null else ({ StatusIndicator(reasonPill(card.target.reason), if (card.target.reason == "offline") "idle" else "blocked") }),
                    modifier = Modifier.testTag("send-pick-${card.target.id}"), onClick = if (ok) ({ onPick(card) }) else null)
            }
        })
    }
}

/**
 * 폴더 고르기 화면("다른 폴더…"): 폴더 화면과 같은 모양(경로 표시줄 + 목록)으로 찾아 들어가고, 화면 맨 아래 고정 [여기로 보내기].
 * 파일은 흐리게(폴더만 누를 수 있음). 앱 상단 바를 쓰지 않는 전체 화면 창이라 머리 줄은 이 화면이 그린다.
 */
@Composable
private fun FolderPicker(host: NativeHost, card: TargetCard, onPick: (String) -> Unit, onClose: () -> Unit) {
    val roots = card.roots ?: return
    var path by remember { mutableStateOf(roots.home) }
    var entries by remember { mutableStateOf<List<FileEntry>?>(null) }
    var error by remember { mutableStateOf<String?>(null) }
    LaunchedEffect(path) {
        entries = null
        error = null
        try { entries = host.core.files.list(card.target.id, path).entries } catch (e: ApiException) { error = e.message }
    }
    val root = roots.roots.firstOrNull()?.path ?: roots.sep
    FullScreenDialog(onClose) {
        FolderPickBody(card.target.name, path, roots.sep, root, entries, error,
            onOpen = { path = it }, onPick = { onPick(path) },
            onBack = { val up = parentOf(path, roots.sep); if (path == root || up == path || up.isEmpty()) onClose() else path = up })
    }
}

/** 폴더 고르기 화면 본문(스냅샷이 같이 쓴다). 앱 상단 바·탭 바 없이 머리 줄을 스스로 그린다. */
@Composable
internal fun FolderPickBody(
    deviceName: String, path: String, sep: String, root: String?, entries: List<FileEntry>?, error: String?,
    onOpen: (String) -> Unit, onPick: () -> Unit, onBack: () -> Unit,
) = CompositionLocalProvider(LocalTopBar provides null, LocalTopBarInset provides NoTopBarInset, LocalBottomBarInset provides 0.dp,
    LocalChromeVisibility provides null) {
    val c = MoonletTheme.colors
    val parts = pathParts(deviceName, path, sep, root).mapIndexed { i, (label, p) -> (if (i == 0) label else displayName(label)) to p }
    SystemBarColors(c.bg, c.bg)
    // 바탕은 화면 끝까지, 목록·버튼은 시스템 바 안쪽(issue #1202)
    Box(Modifier.fillMaxSize().background(c.bg).windowInsetsPadding(systemBarInsets)) {
        ScreenScaffold(folderName(path, sep), loading = entries == null && error == null, error = error, onBack = onBack) {
            Column(Modifier.fillMaxSize()) {
                PathBar(parts, onOpen, Modifier.padding(horizontal = Inset.PAGE - 6.dp))
                LazyColumn(Modifier.weight(1f).fillMaxWidth().testTag("send-picker")) {
                    // 숨김은 빼고 폴더 먼저(보기 설정과 상관없이 이름순)
                    items(entries.orEmpty().filter { !it.hidden }.sortedWith(compareBy<FileEntry>({ !it.isDir }, { displayName(it.name).lowercase() })),
                        key = { it.path }) { e ->
                        Column {
                            ListRow(displayName(e.name),
                                leading = { Icon(e.icon(), contentDescription = null, tint = if (e.isDir) c.accent else c.textMuted, modifier = Modifier.size(24.dp)) },
                                headlineColor = if (e.isDir) c.text else c.textMuted,
                                modifier = Modifier.testTag("pick-${e.name}"),
                                onClick = if (e.isDir) ({ onOpen(e.path) }) else null)
                            HorizontalDivider(Modifier.padding(start = Inset.PAGE), thickness = 0.5.dp, color = c.line)
                        }
                    }
                }
                // 화면 맨 아래 고정(앱 바 아래가 아니라) — 지금 보고 있는 폴더로 보낸다
                Box(Modifier.fillMaxWidth().background(c.bg).padding(horizontal = Inset.PAGE, vertical = Space.MD)) {
                    MoonletButton("여기로 보내기", onPick, Modifier.fillMaxWidth().testTag("send-here"), variant = ButtonVariant.FILLED)
                }
            }
        }
    }
}

/** 첫 화면 위치 줄과 같은 아이콘. */
internal fun placeIconOf(name: String) = when (name) {
    "홈" -> MoonletIcons.Home
    "다운로드" -> MoonletIcons.ArrowDown
    "문서" -> MoonletIcons.Description
    else -> MoonletIcons.Folder
}

// ---- 같은 이름 묻기 ----

/** 보내기의 같은 이름 물음 — 파일 화면 틀(FilesFrame)이 시트로 그린다(보내기는 시트가 닫힌 뒤에도 이어지므로 화면 밖에 둔다). */
internal val sendConflict = mutableStateOf<ConflictAsk?>(null)

private suspend fun askConflict(name: String, rest: Int): Pair<com.stellaforge.moonlet.core.files.Conflict, Boolean> {
    val ask = ConflictAsk(name, rest)
    sendConflict.value = ask
    return ask.answer.await().also { if (sendConflict.value === ask) sendConflict.value = null }
}

/** 남은 물음이 있으면 시트로. 그리던 화면이 사라져도 물음은 남아 다음 파일 화면이 다시 그린다. */
@Composable
internal fun SendConflictSheet() {
    sendConflict.value?.let { ConflictSheet(it) }
}
