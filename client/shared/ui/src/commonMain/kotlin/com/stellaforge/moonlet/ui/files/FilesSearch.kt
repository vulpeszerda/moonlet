package com.stellaforge.moonlet.ui.files

import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.Stable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.produceState
import androidx.compose.runtime.setValue
import androidx.compose.foundation.layout.Box
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import coil3.compose.AsyncImage
import com.stellaforge.moonlet.core.files.FileEntry
import com.stellaforge.moonlet.core.files.FileSearch
import com.stellaforge.moonlet.core.files.FileTarget
import com.stellaforge.moonlet.core.files.LOCAL_TARGET
import com.stellaforge.moonlet.core.network.ApiException
import com.stellaforge.moonlet.ui.components.CardVariant
import com.stellaforge.moonlet.ui.components.ListGroup
import com.stellaforge.moonlet.ui.components.ListRow
import com.stellaforge.moonlet.ui.components.MoonletCard
import com.stellaforge.moonlet.ui.sdui.highlightWords
import com.stellaforge.moonlet.ui.theme.Inset
import com.stellaforge.moonlet.ui.theme.MoonletIcons
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.theme.Space
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.launch
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive

/*
 * 파일 첫 화면 "모든 기기에서 찾기"(UX-434 4번, 집주인 지시 LEADER-1361).
 * 찾기 칸에 2자 이상 쓰고 0.5초 멈추면 켜진 기기마다 따로 `search`를 부르고, 먼저 끝난 기기부터 카드로 보인다.
 * 맥미니는 이름 + 글 내용(Spotlight), 연결된 PC는 이름(fs_search), 이 휴대폰/이 PC는 앱이 직접 이름만.
 */

/** 이만큼 글자를 써야 찾는다. */
internal const val SEARCH_MIN_CHARS = 2

/** 입력을 이만큼 멈추면 찾는다. */
internal const val ALL_SEARCH_DELAY_MS = 500L

internal val ALL_SEARCH_SPEC = JsonObject(mapOf("placeholder" to JsonPrimitive("모든 기기에서 파일 찾기")))

/** 한 기기의 찾기. [problem]이 있으면 결과 맨 아래 한 줄("작업 PC — 꺼져 있어 못 찾았어요"). [sep]·[root]는 결과를 열 때 쓴다. */
internal data class DeviceHits(
    val target: FileTarget,
    val sep: String,
    val root: String?,
    val searching: Boolean = true,
    val entries: List<FileEntry> = emptyList(),
    val truncated: Boolean = false,
    val timedOut: Boolean = false,
    val problem: String? = null,
)

/** 첫 화면 찾기 상태. [devices]는 끝난 기기가 앞(끝난 순서), 찾는 중인 기기가 뒤. [query]가 비면 기기 카드를 보인다. */
@Stable
internal class AllSearch {
    var query by mutableStateOf("")
    var devices by mutableStateOf<List<DeviceHits>>(emptyList())
    val thumbs = mutableStateMapOf<String, ByteArray?>()

    val active: Boolean get() = query.isNotEmpty()

    fun clear() {
        query = ""
        devices = emptyList()
    }

    /** 기기 하나가 끝났다 — 끝난 기기들 바로 뒤(찾는 중인 기기 앞)로 옮긴다. */
    fun finish(hits: DeviceHits) {
        val rest = devices.filter { it.target.id != hits.target.id }
        val settled = rest.count { !it.searching }
        devices = rest.take(settled) + hits + rest.drop(settled)
    }
}

/** 준비 안 된 기기(서버 targets의 reason) → 결과 맨 아래 한 줄. */
internal fun searchProblem(reason: String?, detail: String?): String = when (reason) {
    "offline" -> "꺼져 있어 못 찾았어요"
    "needs_update", "unsupported" -> "업데이트해야 찾을 수 있어요"
    "disabled" -> "원격 조종 허용이 꺼져 있어 못 찾았어요"
    else -> detail ?: "지금은 찾을 수 없어요"
}

/** 경로에서 구분자 짐작(기기 시작 정보를 못 받았을 때). */
private fun guessSep(path: String) = if ('\\' in path || Regex("^[A-Za-z]:").containsMatchIn(path)) "\\" else "/"

/**
 * [cards]의 기기마다 [q]로 찾는다 — 기기마다 따로 불러 먼저 온 것부터 [state]에 넣는다. 준비 안 된 기기는 묻지 않고 이유 한 줄.
 * [localBlocked]: 이 휴대폰 "모든 파일 접근" 허용 전.
 */
internal suspend fun runAllSearch(
    state: AllSearch,
    q: String,
    cards: List<TargetCard>,
    localBlocked: Boolean,
    search: suspend (target: String, q: String) -> FileSearch,
) = coroutineScope {
    state.query = q
    val start = cards.map { card ->
        val t = card.target
        val sep = card.roots?.sep ?: "/"
        val root = card.roots?.roots?.firstOrNull()?.path
        when {
            !t.ready -> DeviceHits(t, sep, root, searching = false, problem = searchProblem(t.reason, t.detail))
            t.id == LOCAL_TARGET && localBlocked -> DeviceHits(t, sep, root, searching = false, problem = "파일 접근을 허용해야 찾을 수 있어요")
            else -> DeviceHits(t, sep, root)
        }
    }
    // 이유 줄만 있는 기기는 끝난 것 — 찾는 중인 기기 앞에 둔다(그리기는 따로 맨 아래)
    state.devices = start.filter { !it.searching } + start.filter { it.searching }
    for (d in start.filter { it.searching }) launch {
        val done = try {
            val r = search(d.target.id, q)
            d.copy(searching = false, entries = r.entries, truncated = r.truncated, timedOut = r.timedOut)
        } catch (e: CancellationException) {
            throw e
        } catch (e: ApiException) {
            d.copy(searching = false, problem = when (e.code) {
                "offline" -> "꺼져 있어 못 찾았어요"
                "needs_update", "unsupported" -> "업데이트해야 찾을 수 있어요"
                else -> e.message
            })
        }
        state.finish(done)
    }
}

/** 결과 줄을 누르면 열 것: 폴더면 그 폴더, 파일이면 들어 있는 폴더에서 연 것처럼(뷰어·미리보기). */
internal fun parentOf(path: String, sep: String): String {
    val s = if (path.contains(sep)) sep else guessSep(path)
    val trimmed = path.trimEnd(s.first())
    val cut = trimmed.lastIndexOf(s.first())
    return when {
        cut < 0 -> path
        cut == 0 -> s
        trimmed[cut - 1] == ':' -> trimmed.substring(0, cut + 1) // C:\
        else -> trimmed.substring(0, cut)
    }
}

/** 결과 줄 둘째 줄: `[내용 일치 · ]상위 폴더 경로 · 크기 · 날짜`. */
internal fun hitSupporting(e: FileEntry, sep: String): String = buildList {
    add(parentOf(e.path, sep))
    if (!e.isDir) add(sizeText(e.size))
    add(stampText(e.mtime))
}.filter { it.isNotEmpty() }.joinToString(" · ").let { if (e.match == "content") "내용 일치 · $it" else it }

/** 카드로 보일 기기: 찾는 중이거나 찾은 것이 있는 기기. */
internal fun searchCards(s: AllSearch): List<DeviceHits> =
    s.devices.filter { it.problem == null && (it.searching || it.entries.isNotEmpty()) }

/** 가운데 "찾은 파일이 없어요": 다 끝났는데 카드가 하나도 없을 때. */
internal fun searchEmpty(s: AllSearch): Boolean = searchCards(s).isEmpty() && s.devices.none { it.searching }

/**
 * 맨 아래 회색 줄(testTag to 글). 찾아봤는데 0개인 기기가 먼저("찾아봤다"),
 * 그다음 못 찾은 기기(꺼짐·업데이트 필요 등, "못 찾아봤다") — issue #1094.
 */
internal fun searchFootLines(s: AllSearch): List<Pair<String, String>> =
    s.devices.filter { it.problem == null && !it.searching && it.entries.isEmpty() }
        .map { "search-zero-${it.target.id}" to "${it.target.name} — 찾은 파일이 없어요" } +
        s.devices.filter { it.problem != null }
            .map { "search-problem-${it.target.id}" to "${it.target.name} — ${it.problem}" }

/**
 * 찾은 결과(첫 화면 목록 자리). 기기마다 카드 하나(머리 = 이름 + N개, 찾는 중이면 끝에 작은 진행 표시),
 * 0개인 기기·못 찾은 기기는 맨 아래 한 줄씩, 다 끝났는데 하나도 없으면 "찾은 파일이 없어요"(아래 줄은 그대로).
 */
internal fun androidx.compose.foundation.lazy.LazyListScope.searchResults(
    s: AllSearch,
    thumb: suspend (target: String, path: String) -> ByteArray?,
    onOpen: (DeviceHits, FileEntry) -> Unit,
    onOpenFolder: (DeviceHits, FileEntry) -> Unit,
) {
    val lines = searchFootLines(s)
    if (searchEmpty(s)) item(key = "#none") {
        com.stellaforge.moonlet.ui.components.EmptyState("찾은 파일이 없어요", Modifier.testTag("search-empty"), icon = MoonletIcons.Search)
    }
    searchCards(s).forEach { d ->
        item(key = "hits-${d.target.id}") { HitsCard(d, s.query, s, thumb, onOpen, onOpenFolder) }
    }
    if (lines.isNotEmpty()) item(key = "#problems") {
        Column(Modifier.padding(horizontal = Space.XS), verticalArrangement = Arrangement.spacedBy(Space.XS)) {
            lines.forEach { (tag, text) ->
                Text(text, color = MoonletTheme.colors.textMuted, style = MaterialTheme.typography.bodyMedium,
                    modifier = Modifier.testTag(tag))
            }
        }
    }
}

@OptIn(ExperimentalFoundationApi::class)
@Composable
private fun HitsCard(
    d: DeviceHits,
    q: String,
    s: AllSearch,
    thumb: suspend (target: String, path: String) -> ByteArray?,
    onOpen: (DeviceHits, FileEntry) -> Unit,
    onOpenFolder: (DeviceHits, FileEntry) -> Unit,
) {
    val c = MoonletTheme.colors
    val t = d.target
    val words = listOf(q.lowercase())
    val hit = SpanStyle(color = c.accent, fontWeight = FontWeight.Bold)
    MoonletCard(Modifier.fillMaxWidth().testTag("hits-${t.id}"), variant = CardVariant.ELEVATED) {
        Row(Modifier.fillMaxWidth().padding(horizontal = Inset.PAGE, vertical = Space.MD), verticalAlignment = Alignment.CenterVertically) {
            Icon(MoonletIcons.Computer, contentDescription = null, tint = c.accent, modifier = Modifier.size(20.dp))
            Column(Modifier.weight(1f).padding(start = Space.SM)) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text(t.name, style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.Bold, color = c.text)
                    if (!d.searching) Text(if (d.truncated) "${d.entries.size}개+" else "${d.entries.size}개",
                        style = MaterialTheme.typography.labelLarge, color = c.textMuted, modifier = Modifier.padding(start = Space.SM).testTag("hits-count-${t.id}"))
                }
                if (d.truncated || d.timedOut) Text("더 좁혀 찾아 보세요", style = MaterialTheme.typography.labelSmall, color = c.textMuted)
            }
            if (d.searching) CircularProgressIndicator(Modifier.size(20.dp).testTag("hits-searching-${t.id}"), color = c.accent, strokeWidth = 2.dp)
        }
        if (d.entries.isNotEmpty()) {
            HorizontalDivider(thickness = 0.5.dp, color = c.line)
            ListGroup(d.entries.map { e ->
                @Composable {
                    val name = displayName(e.name)
                    ListRow(name, headlineStyled = highlightWords(name, words, hit), supporting = hitSupporting(e, d.sep),
                        leading = { HitPicture(t.id, e, s, thumb) },
                        modifier = Modifier.combinedClickable(onClick = { onOpen(d, e) }, onLongClick = { onOpenFolder(d, e) })
                            .testTag("hit-${t.id}-${e.name}"))
                }
            })
        }
    }
}

@Composable
private fun HitPicture(target: String, e: FileEntry, s: AllSearch, thumb: suspend (String, String) -> ByteArray?) {
    val c = MoonletTheme.colors
    val key = "$target|${e.path}"
    if (e.hasPicture) { // 폴더 목록과 같은 그림(그림·PDF 첫 장·동영상 장면 + ▶, LEADER-1361 6번)
        val bytes by produceState(s.thumbs[key], key) {
            if (!s.thumbs.containsKey(key)) {
                s.thumbs[key] = null
                value = thumb(target, e.path)
                s.thumbs[key] = value
            }
        }
        bytes?.let {
            Box(contentAlignment = Alignment.Center) {
                AsyncImage(it, contentDescription = null, contentScale = ContentScale.Crop, modifier = Modifier.size(40.dp).clip(RoundedCornerShape(6.dp)))
                if (e.isVideo) PlayBadge(20.dp)
            }
            return
        }
    }
    Icon(e.icon(), contentDescription = null, tint = if (e.isDir) c.accent else c.textMuted, modifier = Modifier.size(24.dp))
}
