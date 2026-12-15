package com.stellaforge.moonlet.ui.files

import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.Stable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.core.files.DupGroup
import com.stellaforge.moonlet.core.files.FileEntry
import com.stellaforge.moonlet.core.files.FileScan
import com.stellaforge.moonlet.core.files.FileUsage
import com.stellaforge.moonlet.core.network.ApiException
import com.stellaforge.moonlet.ui.common.LocalBottomBarInset
import com.stellaforge.moonlet.ui.common.LocalSnackbar
import com.stellaforge.moonlet.ui.common.LocalTopBarInset
import com.stellaforge.moonlet.ui.common.ScreenScaffold
import com.stellaforge.moonlet.ui.common.insetPadding
import com.stellaforge.moonlet.ui.components.ButtonVariant
import com.stellaforge.moonlet.ui.components.CardVariant
import com.stellaforge.moonlet.ui.components.EmptyState
import com.stellaforge.moonlet.ui.components.ListGroup
import com.stellaforge.moonlet.ui.components.ListRow
import com.stellaforge.moonlet.ui.components.MoonletButton
import com.stellaforge.moonlet.ui.components.MoonletCard
import com.stellaforge.moonlet.ui.components.MoonletDropdownMenu
import com.stellaforge.moonlet.ui.components.MoonletLinearProgress
import com.stellaforge.moonlet.ui.components.Segmented
import com.stellaforge.moonlet.ui.reader.ReadRequest
import com.stellaforge.moonlet.ui.sdui.NativeChrome
import com.stellaforge.moonlet.ui.sdui.NativeHost
import com.stellaforge.moonlet.ui.sdui.NativeKind
import com.stellaforge.moonlet.ui.sdui.NativeScreen
import com.stellaforge.moonlet.ui.theme.Inset
import com.stellaforge.moonlet.ui.theme.MoonletIcons
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.theme.Space
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch
import kotlin.time.Clock
import kotlin.time.ExperimentalTime

/*
 * 저장 공간 분석(파일 메뉴 개선 10번, 집주인 지시 LEADER-1361 · 결정 UP-421 = A · 명세 UX-434).
 * 기기 시트 "저장 공간" 묶음(사용량 막대 + [큰 파일·중복 찾기]) → 분석 화면(큰 파일 50개 · 중복 묶음).
 * 폴더 화면 ⋮ "이 폴더에서 큰 파일 찾기"는 같은 화면을 그 폴더로 좁혀 연다. 누를 때만 훑는다(서버·기기가 60초까지).
 */

/** 분석 화면 route — params: t 대상 · tn 대상 이름 · s 구분자 · p(있으면) 좁힐 폴더. */
internal const val FILES_STORAGE = "files/storage"

internal object StorageKind : NativeKind {
    override fun create(host: NativeHost): NativeScreen = StorageScreen(host)
}

internal const val KIND_LARGE = "large"
internal const val KIND_DUP = "dup"
private const val FULL_RATIO = 0.9

/** 사용량 글의 크기: 10 넘으면 정수("412GB"), 아니면 소수 한 자리("1.2GB") — 360dp에서 한 줄에 들게. */
internal fun diskSize(n: Long): String {
    if (n < 1024) return "${n}B"
    var v = n.toDouble()
    for (unit in listOf("KB", "MB", "GB", "TB")) {
        v /= 1024
        if (v < 1024 || unit == "TB") {
            return if (v >= 10) "${kotlin.math.round(v).toLong()}$unit"
            else "${kotlin.math.round(v * 10).toLong() / 10.0}$unit".replace(".0$unit", unit)
        }
    }
    return "${n}B"
}

/** "412GB / 500GB 사용". */
internal fun usageLine(u: FileUsage) = "${diskSize(u.used)} / ${diskSize(u.total)} 사용"

/** 90%를 넘었나 — 막대 아래 "남은 공간 48GB"(warning). */
internal fun nearlyFull(u: FileUsage) = u.total > 0 && u.used.toDouble() / u.total > FULL_RATIO

internal fun freeLine(u: FileUsage) = "남은 공간 ${diskSize(u.free)}"

internal fun usageRatio(u: FileUsage) = if (u.total > 0) (u.used.toDouble() / u.total).toFloat() else 0f

/** 범위 줄: 폴더를 안 골랐으면 "홈 폴더 안", 골랐으면 끝 두 칸("문서/가족 안"). */
internal fun scopeLabel(path: String?, sep: String): String {
    if (path.isNullOrEmpty()) return "홈 폴더 안"
    val parts = path.split(sep.first()).filter { it.isNotEmpty() }
    return (parts.takeLast(2).joinToString("/").ifEmpty { path }) + " 안"
}

private val STORAGE_VIDEO_EXT = setOf("mp4", "mov", "m4v", "avi", "mkv", "wmv", "webm", "3gp", "mts")
private val AUDIO_EXT = setOf("mp3", "m4a", "wav", "flac", "aac", "ogg")
private val ARCHIVE_EXT = setOf("zip", "7z", "rar", "tar", "gz", "tgz", "bz2", "xz", "alz", "egg", "dmg", "iso", "apk", "exe", "msi", "pkg")
private val DOC_EXT = setOf("pdf", "hwp", "hwpx", "doc", "docx", "xls", "xlsx", "ppt", "pptx", "key", "pages", "numbers")

/** 큰 파일 줄 둘째 줄의 종류. */
internal fun kindLabel(e: FileEntry): String = when {
    e.isImage -> "사진"
    e.ext in STORAGE_VIDEO_EXT || e.mime?.startsWith("video/") == true -> "동영상"
    e.ext in AUDIO_EXT || e.mime?.startsWith("audio/") == true -> "음악"
    e.ext in ARCHIVE_EXT -> "압축·설치"
    e.ext in DOC_EXT -> "문서"
    e.isText -> "글"
    e.ext.isNotEmpty() -> e.ext.uppercase()
    else -> "파일"
}

/** 지난 때: 오늘 · N일 전 · N주 전 · N달 전 · N년 전. */
internal fun agoLabel(ms: Long, nowMillis: Long): String {
    val days = ((nowMillis - ms) / 86_400_000L).coerceAtLeast(0)
    return when {
        days < 1 -> "오늘"
        days < 7 -> "${days}일 전"
        days < 30 -> "${days / 7}주 전"
        days < 365 -> "${days / 30}달 전"
        else -> "${days / 365}년 전"
    }
}

/** 큰 파일 줄 둘째 줄: `종류 · 폴더 끝 · 3달 전 엶`(연 때를 모르면 바꾼 때 "… 바꿈"). */
internal fun largeSupporting(e: FileEntry, sep: String, nowMillis: Long): String {
    val parent = parentOf(e.path, sep)
    val folder = parent.trimEnd(sep.first()).substringAfterLast(sep.first()).ifEmpty { parent }
    val seen = e.atime?.takeIf { it > 0 }?.let { "${agoLabel(it, nowMillis)} 엶" } ?: "${agoLabel(e.mtime, nowMillis)} 바꿈"
    return listOf(kindLabel(e), folder, seen).joinToString(" · ")
}

/** 중복 묶음 머리 "같은 파일 3개 · 1.2GB 아낄 수 있음". */
internal fun dupHeadline(g: DupGroup) = "같은 파일 ${g.files.size}개 · ${sizeText(g.save)} 아낄 수 있음"

internal const val SCANNING = "훑는 중… 최대 1분"
internal const val PARTIAL_NOTE = "다 못 훑었어요(1분 한도). 폴더를 좁혀 다시 찾아 보세요."
internal const val NO_DUP = "1MB 넘는 같은 파일이 없어요"
internal const val NO_FILES = "파일이 없어요"

/** 기기 시트의 사용량(불러오는 중이면 [loading]). 실패하면 [error] 한 줄. */
internal class SheetUsage(val loading: Boolean = false, val usage: FileUsage? = null, val error: String? = null)

/**
 * 기기 시트 "저장 공간" 묶음: 머리("저장 공간" · "412GB / 500GB 사용") · 값 있는 막대(90% 넘으면 "남은 공간 48GB") · [큰 파일·중복 찾기].
 * 불러오는 동안 막대 자리에 값 없는 막대 + "확인 중…".
 */
@Composable
internal fun DeviceStorage(s: SheetUsage, onAnalyze: () -> Unit) {
    val c = MoonletTheme.colors
    val u = s.usage
    Column(Modifier.fillMaxWidth().testTag("device-storage"), verticalArrangement = Arrangement.spacedBy(Space.SM)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text("저장 공간", style = MaterialTheme.typography.labelLarge, color = c.text, modifier = Modifier.weight(1f))
            val right = when {
                s.loading -> "확인 중…"
                u != null -> usageLine(u)
                else -> null
            }
            right?.let { Text(it, style = MaterialTheme.typography.bodyMedium, color = c.textMuted, maxLines = 1, modifier = Modifier.testTag("storage-usage")) }
        }
        when {
            s.loading -> LinearProgressIndicator(Modifier.fillMaxWidth().testTag("storage-loading"), color = c.accent, trackColor = c.track)
            u != null -> {
                MoonletLinearProgress(usageRatio(u), Modifier.fillMaxWidth().testTag("storage-bar"))
                if (nearlyFull(u)) Text(freeLine(u), style = MaterialTheme.typography.bodyMedium, color = c.warning, modifier = Modifier.testTag("storage-free"))
            }
            s.error != null -> Text(s.error, style = MaterialTheme.typography.bodyMedium, color = c.textMuted)
        }
        MoonletButton("큰 파일·중복 찾기", onAnalyze, Modifier.fillMaxWidth().testTag("storage-analyze"), variant = ButtonVariant.TONAL)
    }
}

/** 분석 화면 상태(화면 스택과 떼어 둬 시험에서 그대로 그린다). 결과는 칸(종류)마다 기억한다 — 칸을 오가도 다시 훑지 않는다. */
@Stable
internal open class StorageState(val target: String, val targetName: String, val sep: String, val path: String?) {
    var kind by mutableStateOf(KIND_LARGE)
    val results = mutableStateMapOf<String, FileScan>()
    val errors = mutableStateMapOf<String, String>()
    val scanning = mutableStateMapOf<String, Boolean>()

    /** 휴지통으로 보낸 줄을 두 칸 모두에서 뺀다(중복 묶음이 한 개만 남으면 묶음째). */
    fun drop(path: String) {
        results.keys.toList().forEach { k ->
            val r = results[k] ?: return@forEach
            results[k] = r.copy(
                entries = r.entries.filter { it.path != path },
                groups = r.groups.mapNotNull { g ->
                    val left = g.files.filter { it.path != path }
                    if (left.size < 2) null else g.copy(files = left, save = g.size * (left.size - 1))
                },
            )
        }
    }
}

/** 분석 화면 몸통(스크롤 안): 분할 버튼 · 범위 줄 · 훑는 중/partial/빈 결과 · 줄들. */
internal fun LazyListScope.storageBody(
    s: StorageState,
    nowMillis: Long,
    onKind: (String) -> Unit,
    onOpen: (FileEntry) -> Unit,
    onOpenFolder: (FileEntry) -> Unit,
    onTrash: (FileEntry) -> Unit,
) {
    item(key = "#head") {
        Column(Modifier.padding(horizontal = Space.XS), verticalArrangement = Arrangement.spacedBy(Space.SM)) {
            Segmented(listOf(KIND_LARGE to "큰 파일", KIND_DUP to "중복 파일"), s.kind, onSelect = onKind, modifier = Modifier.fillMaxWidth().testTag("storage-kind"))
            Text(scopeLabel(s.path, s.sep), style = MaterialTheme.typography.labelSmall, color = MoonletTheme.colors.textMuted, modifier = Modifier.testTag("storage-scope"))
        }
    }
    val kind = s.kind
    val r = s.results[kind]
    when {
        s.scanning[kind] == true -> item(key = "#scanning") {
            Column(Modifier.fillMaxWidth().padding(horizontal = Space.XS).testTag("storage-scanning"), verticalArrangement = Arrangement.spacedBy(Space.SM)) {
                LinearProgressIndicator(Modifier.fillMaxWidth(), color = MoonletTheme.colors.accent, trackColor = MoonletTheme.colors.track)
                Text(SCANNING, style = MaterialTheme.typography.bodyMedium, color = MoonletTheme.colors.textMuted)
            }
        }
        s.errors[kind] != null -> item(key = "#error") { EmptyState(s.errors[kind]!!, Modifier.testTag("storage-error"), error = true) }
        r != null -> {
            if (r.partial) item(key = "#partial") {
                Text(PARTIAL_NOTE, style = MaterialTheme.typography.bodyMedium, color = MoonletTheme.colors.textMuted,
                    modifier = Modifier.padding(horizontal = Space.XS).testTag("storage-partial"))
            }
            if (kind == KIND_LARGE) {
                if (r.entries.isEmpty()) item(key = "#empty") { EmptyState(NO_FILES, Modifier.testTag("storage-empty"), icon = MoonletIcons.Folder) }
                else item(key = "#large") {
                    MoonletCard(Modifier.fillMaxWidth().testTag("storage-large"), variant = CardVariant.ELEVATED) {
                        ListGroup(r.entries.map { e -> @Composable { LargeRow(e, s.sep, nowMillis, onOpen, onOpenFolder, onTrash) } })
                    }
                }
            } else {
                if (r.groups.isEmpty()) item(key = "#empty") { EmptyState(NO_DUP, Modifier.testTag("storage-empty"), icon = MoonletIcons.Folder) }
                else r.groups.forEachIndexed { i, g -> item(key = "dup-$i-${g.files.first().path}") { DupCard(g, s.sep, onOpen, onTrash) } }
            }
        }
    }
}

@OptIn(ExperimentalFoundationApi::class)
@Composable
private fun LargeRow(e: FileEntry, sep: String, nowMillis: Long, onOpen: (FileEntry) -> Unit, onOpenFolder: (FileEntry) -> Unit, onTrash: (FileEntry) -> Unit) {
    val c = MoonletTheme.colors
    var menu by remember { mutableStateOf(false) }
    Box {
        ListRow(displayName(e.name), supporting = largeSupporting(e, sep, nowMillis),
            leading = { Icon(e.icon(), contentDescription = null, tint = c.textMuted, modifier = Modifier.size(24.dp)) },
            trailing = { Text(sizeText(e.size), style = MaterialTheme.typography.labelLarge, color = c.text) },
            modifier = Modifier.combinedClickable(onClick = { onOpen(e) }, onLongClick = { menu = true }).testTag("large-${e.name}"))
        MoonletDropdownMenu(menu, onDismissRequest = { menu = false }) {
            DropdownMenuItem(text = { Text("들어 있는 폴더 열기") }, onClick = { menu = false; onOpenFolder(e) }, modifier = Modifier.testTag("large-folder"))
            DropdownMenuItem(text = { Text("휴지통으로") }, onClick = { menu = false; onTrash(e) }, modifier = Modifier.testTag("large-trash"))
        }
    }
}

@Composable
private fun DupCard(g: DupGroup, sep: String, onOpen: (FileEntry) -> Unit, onTrash: (FileEntry) -> Unit) {
    val c = MoonletTheme.colors
    MoonletCard(Modifier.fillMaxWidth().testTag("dup-${g.files.first().name}"), variant = CardVariant.ELEVATED) {
        Text(dupHeadline(g), style = MaterialTheme.typography.labelLarge, color = c.text,
            modifier = Modifier.padding(horizontal = Inset.PAGE, vertical = Space.MD))
        HorizontalDivider(thickness = 0.5.dp, color = c.line)
        ListGroup(g.files.mapIndexed { i, e ->
            @Composable {
                var menu by remember { mutableStateOf(false) }
                ListRow(displayName(e.name), supporting = parentOf(e.path, sep), overline = if (i == 0) "원본으로 보임" else null,
                    leading = { Icon(e.icon(), contentDescription = null, tint = c.textMuted, modifier = Modifier.size(24.dp)) },
                    trailing = {
                        Box {
                            IconButton(onClick = { menu = true }, modifier = Modifier.testTag("dup-menu-${e.path}")) {
                                Icon(MoonletIcons.MoreVert, contentDescription = "더 보기")
                            }
                            MoonletDropdownMenu(menu, onDismissRequest = { menu = false }) {
                                DropdownMenuItem(text = { Text("휴지통으로") }, onClick = { menu = false; onTrash(e) }, modifier = Modifier.testTag("dup-trash"))
                            }
                        }
                    },
                    trailingTouch = true, onClick = { onOpen(e) })
            }
        })
    }
}

private class StorageScreen(private val host: NativeHost) : NativeScreen,
    StorageState(host.link["t"].orEmpty(), host.link["tn"].orEmpty(), host.link["s"] ?: "/", host.link["p"]?.takeIf { it.isNotEmpty() }) {
    var reading by mutableStateOf<ReadRequest?>(null)

    /** 그 칸을 처음 볼 때만 훑는다(처음 열 때는 큰 파일만). */
    fun scan(kind: String) {
        if (results[kind] != null || scanning[kind] == true) return
        scanning[kind] = true
        errors.remove(kind)
        host.scope.launch {
            try {
                results[kind] = host.core.files.scan(target, kind, path)
            } catch (e: CancellationException) {
                throw e
            } catch (e: ApiException) {
                host.apiError(e)
                errors[kind] = e.message
            } finally {
                scanning[kind] = false
            }
        }
    }

    fun open(e: FileEntry) {
        val dir = parentOf(e.path, sep)
        val req = readRequest(target, targetName, dir, sep, e)
        if (req != null) reading = req
        else host.push(FILES_VIEW, mapOf("t" to target, "tn" to targetName, "p" to e.path, "s" to sep))
    }

    fun openFolder(e: FileEntry) {
        host.push(FILES_DIR, mapOf("t" to target, "tn" to targetName, "p" to parentOf(e.path, sep), "s" to sep, "r" to (host.link["r"] ?: sep)))
    }

    @OptIn(ExperimentalTime::class)
    @Composable
    override fun Content(chrome: NativeChrome) {
        LaunchedEffect(Unit) { scan(kind) }
        val snackbar = LocalSnackbar.current?.host ?: remember { SnackbarHostState() }
        var trashing by remember { mutableStateOf<FileEntry?>(null) }
        val now = remember { Clock.System.now().toEpochMilliseconds() }
        ScreenScaffold(
            title = "저장 공간 · $targetName", loading = false, error = null, onBack = chrome.onBack ?: chrome.onClose,
            background = MoonletTheme.colors.bgGrouped,
            scrolled = host.listState.firstVisibleItemIndex > 0 || host.listState.firstVisibleItemScrollOffset > 0,
        ) {
            StorageList(this@StorageScreen, host.listState, now, onKind = { kind = it; scan(it) }, onOpen = ::open, onOpenFolder = ::openFolder, onTrash = { trashing = it })
        }
        // 지금 휴지통 흐름 그대로(확인 → 휴지통 → 토스트). 9번 [되돌리기]가 머지되면 그 스낵바로 바꾼다. 진짜 지우기·여러 개 한꺼번에는 없다
        trashing?.let { e ->
            AlertDialog(
                onDismissRequest = { trashing = null },
                text = { Text("1개를 휴지통으로 옮길까요?") },
                confirmButton = {
                    TextButton(onClick = {
                        trashing = null
                        host.scope.launch {
                            try {
                                val r = host.core.files.trash(target, listOf(e.path))
                                r.failed.firstOrNull()?.let { snackbar.showSnackbar(it.message, withDismissAction = true) }
                                    ?: run { drop(e.path); host.toast("휴지통으로 옮겼어요") }
                            } catch (x: ApiException) { snackbar.showSnackbar(x.message, withDismissAction = true) }
                        }
                    }, Modifier.testTag("storage-trash-confirm")) { Text("휴지통으로") }
                },
                dismissButton = { TextButton(onClick = { trashing = null }) { Text("취소") } },
            )
        }
        reading?.let { r -> Reader(host, r, onChange = { reading = it }) }
    }
}

/** 분석 화면 목록(스냅샷 시험도 이것을 그린다). 고정 영역은 앱 바 하나 — 분할 버튼·범위 줄은 스크롤 안 맨 위. */
@Composable
internal fun StorageList(
    s: StorageState, listState: LazyListState, nowMillis: Long,
    onKind: (String) -> Unit = {}, onOpen: (FileEntry) -> Unit = {}, onOpenFolder: (FileEntry) -> Unit = {}, onTrash: (FileEntry) -> Unit = {},
) {
    LazyColumn(
        Modifier.fillMaxSize().testTag("storage-list"),
        state = listState,
        contentPadding = insetPadding(LocalTopBarInset.current, bottom = LocalBottomBarInset.current + Space.LG),
        verticalArrangement = Arrangement.spacedBy(Space.MD),
    ) {
        storageBody(s, nowMillis, onKind, onOpen, onOpenFolder, onTrash)
    }
}
