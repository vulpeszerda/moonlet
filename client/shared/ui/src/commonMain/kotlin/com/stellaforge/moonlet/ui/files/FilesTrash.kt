package com.stellaforge.moonlet.ui.files

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.SnackbarDuration
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.SnackbarResult
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.core.files.FileEntry
import com.stellaforge.moonlet.core.files.TrashEntry
import com.stellaforge.moonlet.core.files.withRo
import com.stellaforge.moonlet.core.network.ApiException
import com.stellaforge.moonlet.ui.common.LocalBottomBarInset
import com.stellaforge.moonlet.ui.common.LocalSnackbar
import com.stellaforge.moonlet.ui.common.LocalTopBarInset
import com.stellaforge.moonlet.ui.common.ScreenScaffold
import com.stellaforge.moonlet.ui.common.insetPadding
import com.stellaforge.moonlet.ui.components.ButtonVariant
import com.stellaforge.moonlet.ui.components.ListRow
import com.stellaforge.moonlet.ui.components.MoonletButton
import com.stellaforge.moonlet.ui.sdui.NativeChrome
import com.stellaforge.moonlet.ui.sdui.NativeHost
import com.stellaforge.moonlet.ui.sdui.NativeKind
import com.stellaforge.moonlet.ui.sdui.NativeScreen
import com.stellaforge.moonlet.ui.theme.Inset
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.theme.Space
import kotlinx.coroutines.launch
import kotlin.time.Clock
import kotlin.time.ExperimentalTime
import kotlin.time.Instant

/*
 * 파일 휴지통·되돌리기(집주인 지시 LEADER-1361 9번, 명세 UX-434, 결정 UP-416 = C "바로 되돌리기 + 휴지통 목록").
 * A. 휴지통으로·이름 바꾸기가 끝나면 스낵바 + [되돌리기](약 4초). 노바가 파일을 바꾼 뒤 폴더를 다시 읽을 때도.
 * B. 기기 카드 맨 아래 "휴지통" 줄(Moonlet에서 지운 것이 30일 안에 있을 때만) → 휴지통 화면 → [되살리기].
 * 새 부품·토큰 없음 — 스낵바·ListRow·MoonletButton·폴더 화면 틀.
 */

/** 휴지통 화면 route. params: t 대상 · tn 대상 이름 · s 구분자 · r 기기 뿌리(되살린 뒤 [열기]가 폴더 화면에 넘긴다). */
internal const val FILES_TRASH = "files/trash"

internal const val UNDO = "되돌리기"
/** 노바 쓰기 알림이 몰려 올 때 마지막 것을 기다리는 시간. */
internal const val NOVA_SETTLE_MS = 1_500L
internal const val TRASH_NOTE = "Moonlet에서 지운 것만, 30일까지 보여요"

internal object TrashKind : NativeKind {
    override fun create(host: NativeHost): NativeScreen = TrashScreen(host)
}

/** [되돌리기] 스낵바 하나 — [message]와 누르면 할 일. */
internal class UndoNotice(val message: String, val undo: suspend () -> Unit)

/**
 * 화면 사이에 넘기는 [되돌리기]. 미리보기에서 휴지통으로 보내고 화면을 떠나면(`host.leave()`) 떠난 폴더 화면이 이것을 받아 띄운다.
 * [novaShown]은 이미 알린 노바 묶음의 마지막 기록 줄(같은 묶음을 두 번 띄우지 않게).
 */
internal object FilesUndo {
    var pending by mutableStateOf<UndoNotice?>(null)
    var novaShown = 0L
}

/** "휴지통으로 옮겼어요" · 여러 개면 "3개를 휴지통으로 옮겼어요". */
internal fun trashedMessage(n: Int) = if (n <= 1) "휴지통으로 옮겼어요" else "${n}개를 휴지통으로 옮겼어요"

internal fun novaChangedMessage(n: Int) = "노바가 ${n}개를 바꿨어요"

/**
 * 스낵바 + [되돌리기](기본 길이 — 약 4초, 명세). 누르면 [undo]를 하고 [after](목록 다시 읽기). 못 하면 그 이유를 스낵바로.
 * actionLabel이 있으면 Material 기본이 '닫을 때까지'라 길이를 Short로 못 박는다.
 */
internal suspend fun showUndo(snackbar: SnackbarHostState, n: UndoNotice, after: () -> Unit) {
    val r = snackbar.showSnackbar(n.message, actionLabel = UNDO, duration = SnackbarDuration.Short)
    if (r != SnackbarResult.ActionPerformed) return
    try {
        n.undo()
    } catch (x: ApiException) {
        snackbar.showSnackbar(x.message, withDismissAction = true)
    }
    after()
    FilesHomeSignal.bump()  // 첫 화면 "휴지통" 줄 개수도 다시
}

/** 되살린 뒤 스낵바: "문서/가족으로 되살렸어요". [path]는 실제로 놓인 경로. */
internal fun restoredMessage(path: String) = withRo(pathTail(parentOf(path, sepOf(path)))) + " 되살렸어요"

/** 1분 안 "방금", 1시간 안 "N분 전", 하루 안 "N시간 전", 그 밖 "N일 전". */
@OptIn(ExperimentalTime::class)
internal fun agoLabel(iso: String?, nowMillis: Long = Clock.System.now().toEpochMilliseconds()): String? {
    val at = iso?.let { runCatching { Instant.parse(it).toEpochMilliseconds() }.getOrNull() } ?: return null
    val sec = ((nowMillis - at) / 1000).coerceAtLeast(0)
    return when {
        sec < 60 -> "방금"
        sec < 3600 -> "${sec / 60}분 전"
        sec < 86400 -> "${sec / 3600}시간 전"
        else -> "${sec / 86400}일 전"
    }
}

/** 휴지통 줄 둘째 줄: `원래 자리 경로 끝 · 3일 전 · 노바`(노바가 지웠을 때만 "노바"). */
@OptIn(ExperimentalTime::class)
internal fun trashSupporting(e: TrashEntry, nowMillis: Long = Clock.System.now().toEpochMilliseconds()): String =
    listOfNotNull(pathTail(parentOf(e.origPath, sepOf(e.origPath))), agoLabel(e.trashedAt, nowMillis), "노바".takeIf { e.by == "nova" })
        .joinToString(" · ")

/** 휴지통 화면 몸통(시험에서 그대로 그린다). [busy]는 되살리는 중인 줄 id. */
@Composable
internal fun TrashBody(items: List<TrashEntry>, busy: Set<Long>, onRestore: (TrashEntry) -> Unit, nowMillis: Long? = null) {
    val c = MoonletTheme.colors
    LazyColumn(
        Modifier.fillMaxSize().testTag("trash-list"),
        contentPadding = insetPadding(LocalTopBarInset.current, bottom = LocalBottomBarInset.current + Space.LG),
    ) {
        item(key = "#note") {
            Text(TRASH_NOTE, style = MaterialTheme.typography.labelSmall, color = c.textMuted,
                modifier = Modifier.padding(horizontal = Inset.PAGE, vertical = Space.SM))
        }
        items(items, key = { it.id }) { e ->
            val icon = FileEntry(e.name, e.origPath, "file").icon()
            ListRow(
                displayName(e.name),
                supporting = if (nowMillis != null) trashSupporting(e, nowMillis) else trashSupporting(e),
                leading = { Icon(icon, contentDescription = null, modifier = Modifier.size(24.dp)) },
                trailing = {
                    MoonletButton("되살리기", { onRestore(e) }, Modifier.testTag("restore-${e.id}"), variant = ButtonVariant.TONAL,
                        loading = e.id in busy, padding = PaddingValues(horizontal = Space.MD))
                },
                trailingTouch = true,
                modifier = Modifier.testTag("trash-row-${e.id}"),
            )
        }
    }
}

private class TrashScreen(val host: NativeHost) : NativeScreen {
    val target = host.link["t"].orEmpty()
    val targetName = host.link["tn"].orEmpty()
    var items by mutableStateOf<List<TrashEntry>?>(null)
    var error by mutableStateOf<String?>(null)
    var loading by mutableStateOf(false)
    val busy = mutableStateListOf<Long>()

    fun load() {
        host.scope.launch {
            loading = true
            try {
                items = host.core.files.trashList(target)
                error = null
            } catch (e: ApiException) {
                host.apiError(e)
                error = e.message
            } finally {
                loading = false
            }
        }
    }

    @Composable
    override fun Content(chrome: NativeChrome) {
        LaunchedEffect(Unit) { load() }
        val snackbar = LocalSnackbar.current?.host ?: remember { SnackbarHostState() }
        fun restore(e: TrashEntry) {
            if (e.id in busy) return
            busy += e.id
            host.scope.launch {
                try {
                    val put = host.core.files.restore(target, e)
                    items = items?.filter { it.id != e.id }
                    FilesHomeSignal.bump()
                    launch {
                        val r = snackbar.showSnackbar(restoredMessage(put), actionLabel = "열기", duration = SnackbarDuration.Short)
                        if (r == SnackbarResult.ActionPerformed) {
                            val sep = host.link["s"] ?: sepOf(put)
                            host.push(FILES_DIR, mapOf("t" to target, "tn" to targetName, "p" to parentOf(put, sepOf(put)), "s" to sep,
                                "r" to (host.link["r"] ?: sep)))
                        }
                    }
                } catch (x: ApiException) {
                    snackbar.showSnackbar(x.message, withDismissAction = true)
                } finally {
                    busy -= e.id
                }
            }
        }
        ScreenScaffold(title = "휴지통 · $targetName", loading = loading && items == null, error = error, onBack = chrome.onBack ?: chrome.onClose) {
            Box(Modifier.fillMaxSize()) {
                TrashBody(items.orEmpty(), busy.toSet(), ::restore)
            }
        }
    }
}
