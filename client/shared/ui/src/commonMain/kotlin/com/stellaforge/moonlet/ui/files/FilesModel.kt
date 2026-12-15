package com.stellaforge.moonlet.ui.files

import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.graphics.vector.ImageVector
import com.russhwolf.settings.Settings
import com.stellaforge.moonlet.core.files.BackupProgress
import com.stellaforge.moonlet.core.files.BackupResult
import com.stellaforge.moonlet.core.files.FileEntry
import com.stellaforge.moonlet.core.files.FileTarget
import com.stellaforge.moonlet.ui.components.SORT_MTIME
import com.stellaforge.moonlet.ui.components.SORT_NAME
import com.stellaforge.moonlet.ui.components.SORT_SIZE
import com.stellaforge.moonlet.ui.messages.MessageTime
import com.stellaforge.moonlet.ui.theme.MoonletIcons
import kotlin.time.Clock
import kotlin.time.ExperimentalTime
import kotlin.time.Instant

/** '파일' 메뉴(서버 catalog `files`, AR-51)와 그 안 화면 route. */
internal const val FILES_MENU = "files"
internal const val FILES_DIR = "files/dir"
internal const val FILES_VIEW = "files/view"
/** 미리보기 큰 그림을 눌러 여는 앱 안 보기(LEADER-1361 6번) — PDF 쪽 넘기기 · 동영상 재생. params는 미리보기와 같다(t·tn·p·s). */
internal const val FILES_PDF = "files/pdf"
internal const val FILES_PLAY = "files/play"

/** 보기 설정(⋮ 보기 시트, UX 2-4) — 기기에 남기고 모든 폴더가 같이 쓴다. */
internal class FileViewPrefs(private val settings: Settings = Settings()) {
    var grid by mutableStateOf(settings.getBoolean(K_GRID, false))
        private set
    var sort by mutableStateOf(settings.getString(K_SORT, SORT_NAME))
        private set
    var desc by mutableStateOf(settings.getBoolean(K_DESC, false))
        private set
    var hidden by mutableStateOf(settings.getBoolean(K_HIDDEN, false))
        private set
    /** "길게 누르면 여러 개를 고를 수 있어요"를 이미 보였나(처음 폴더 화면에서 한 번만). */
    var hintShown by mutableStateOf(settings.getBoolean(K_HINT, false))
        private set

    fun grid(on: Boolean) { grid = on; settings.putBoolean(K_GRID, on) }
    fun hidden(on: Boolean) { hidden = on; settings.putBoolean(K_HIDDEN, on) }
    fun hintShown() { hintShown = true; settings.putBoolean(K_HINT, true) }

    /** 같은 열을 다시 누르면 뒤집는다(열 머리·정렬 칩이 같은 값). */
    fun sortBy(key: String) {
        if (key == sort) desc = !desc else { sort = key; desc = key != SORT_NAME }
        settings.putString(K_SORT, sort)
        settings.putBoolean(K_DESC, desc)
    }

    /** 폴더 먼저, 그 안에서 고른 열 순서. 숨김 파일은 스위치가 켜졌을 때만. */
    fun arrange(entries: List<FileEntry>, query: String): List<FileEntry> {
        val words = query.trim().lowercase().split(' ').filter { it.isNotEmpty() }
        // 거르기는 원래 이름·보이는 이름 어느 쪽에 들어 있어도, 이름 정렬은 보이는 이름 순서(LEADER-1077)
        val shown = entries.filter { e ->
            (hidden || !e.hidden) && words.all { w -> w in e.name.lowercase() || w in displayName(e.name).lowercase() }
        }
        val by: Comparator<FileEntry> = when (sort) {
            SORT_SIZE -> compareBy { it.size }
            SORT_MTIME -> compareBy { it.mtime }
            else -> compareBy({ displayName(it.name).lowercase() }, { it.name })
        }
        return shown.sortedWith(compareBy<FileEntry> { !it.isDir }.then(if (desc) by.reversed() else by))
    }

    private companion object {
        const val K_GRID = "moonlet.files.grid"
        const val K_SORT = "moonlet.files.sort"
        const val K_DESC = "moonlet.files.desc"
        const val K_HIDDEN = "moonlet.files.hidden"
        const val K_HINT = "moonlet.files.hint"
    }
}

internal val IMAGE_EXT = setOf("jpg", "jpeg", "png", "gif", "heic", "heif", "webp", "bmp", "tif", "tiff")
private val TEXT_EXT = setOf("txt", "md", "log", "csv", "json", "xml", "yml", "yaml", "toml", "ini", "conf", "py", "kt", "kts", "js", "ts",
    "html", "css", "sh", "ps1", "bat", "java", "c", "h", "cpp", "go", "rs", "sql", "properties", "gradle", "env")

internal val FileEntry.ext: String get() = name.substringAfterLast('.', "").lowercase()
internal val FileEntry.isImage: Boolean get() = !isDir && (ext in IMAGE_EXT || mime?.startsWith("image/") == true)
internal val FileEntry.isText: Boolean get() = !isDir && (ext in TEXT_EXT || mime?.startsWith("text/") == true)

/** 서버 files.VIDEO_EXT와 같은 표 — 서버가 장면 그림을 만들고 앱이 재생기로 연다(LEADER-1361 6번). */
internal val VIDEO_EXT = setOf("mp4", "m4v", "mov", "avi", "mkv", "webm", "3gp", "wmv")
internal val FileEntry.isPdf: Boolean get() = !isDir && (ext == "pdf" || mime == "application/pdf")
internal val FileEntry.isVideo: Boolean get() = !isDir && ext in VIDEO_EXT
/** 목록·미리보기에 작은 그림(thumb)을 부르는 파일 — 그림·PDF 첫 장·동영상 한 장면. 못 만들면 아이콘. */
internal val FileEntry.hasPicture: Boolean get() = isImage || isPdf || isVideo

internal fun FileEntry.icon(): ImageVector = when {
    isDir -> MoonletIcons.Folder
    isImage -> MoonletIcons.Photo
    isVideo || mime?.startsWith("video/") == true -> MoonletIcons.Video
    isText -> MoonletIcons.Description
    else -> MoonletIcons.FilePlain
}

/** 1.2MB 꼴(소수 한 자리, B는 정수). */
internal fun sizeText(n: Long): String {
    if (n < 1024) return "${n}B"
    var v = n.toDouble()
    for (unit in listOf("KB", "MB", "GB", "TB")) {
        v /= 1024
        if (v < 1024 || unit == "TB") return "${kotlin.math.round(v * 10).toLong() / 10.0}$unit".replace(".0$unit", unit)
    }
    return "${n}B"
}

/** 밀리초 → 한국 시각 "11/20 14:03"(가족이 한국에 있다 — 서버 화면도 KST). */
internal fun stampText(ms: Long): String {
    if (ms <= 0) return ""
    val kst = ms / 1000 + 9 * 3600
    val days = kst.floorDiv(86_400L)
    val secs = kst.mod(86_400L)
    // 1970-01-01부터 날 수 → 달·일(그레고리력, Howard Hinnant의 civil_from_days)
    val z = days + 719_468
    val era = z.floorDiv(146_097L)
    val doe = z - era * 146_097
    val yoe = (doe - doe / 1460 + doe / 36_524 - doe / 146_096) / 365
    val doy = doe - (365 * yoe + yoe / 4 - yoe / 100)
    val mp = (5 * doy + 2) / 153
    val d = doy - (153 * mp + 2) / 5 + 1
    val m = if (mp < 10) mp + 3 else mp - 9
    fun two(v: Long) = v.toString().padStart(2, '0')
    return "${two(m)}/${two(d)} ${two(secs / 3600)}:${two(secs % 3600 / 60)}"
}

/** 목록 줄 부제: "1.2MB · 11/20 14:03"(폴더는 수정일만). */
internal fun FileEntry.supporting(): String = if (isDir) stampText(mtime) else listOf(sizeText(size), stampText(mtime)).filter { it.isNotEmpty() }.joinToString(" · ")

/** 경로를 [sep]로 잘라 (보일 이름, 그 경로) 조각들로. 맨 앞은 기기 이름(그 기기의 [root]). */
internal fun pathParts(device: String, path: String, sep: String, root: String?): List<Pair<String, String>> {
    val out = mutableListOf<Pair<String, String>>()
    if (sep == "\\") {
        val drive = path.substringBefore('\\') + "\\"  // "C:\"
        out += "$device ${drive.removeSuffix("\\")}" to drive
        var at = drive
        path.removePrefix(drive).split('\\').filter { it.isNotEmpty() }.forEach { at = at.trimEnd('\\') + "\\" + it; out += it to at }
    } else {
        out += device to (root ?: "/")
        var at = ""
        path.split('/').filter { it.isNotEmpty() }.forEach { at += "/$it"; out += it to at }
    }
    return out
}

/** 폴더 [dir] 안의 [name] 경로. */
internal fun child(dir: String, name: String, sep: String): String = dir.trimEnd(sep.first()) + sep + name

/**
 * '파일'·'서재' 첫 화면이 기기 상태를 다시 묻는 간격(밀리초). 첫 화면은 메뉴 스택이 사는 동안 살아 있어,
 * 처음 연 순간의 상태(PC가 꺼져 있던 때의 "꺼져 있음")가 앱을 다시 켤 때까지 남았다(LEADER-1293).
 * 원격 조종 화면(서버 remote.py REFRESH)과 같은 15초. `GET /api/files/targets`는 기기에 묻지 않는 가벼운 조회다.
 */
internal const val TARGETS_RECHECK_MS = 15_000L

/** 기기 목록의 준비 상태가 바뀌었나(id·ready·reason) — 바뀌었을 때만 카드를 다시 만든다(기기에 폴더를 묻는 일은 그때만). */
internal fun targetsChanged(old: List<FileTarget>?, new: List<FileTarget>): Boolean =
    old?.map { Triple(it.id, it.ready, it.reason) } != new.map { Triple(it.id, it.ready, it.reason) }

/** 기기 OS 이름(카드 둘째 줄·기기 시트). 모르면 null. */
internal fun osLabel(os: String?): String? = when (os) {
    "macos" -> "macOS"
    "windows" -> "Windows"
    "android" -> "Android"
    else -> null
}

/** 마지막 연결 시각: 1분 안 "방금", 1시간 안 "N분 전", 24시간 안 "N시간 전", 그 밖 "12월 14일 23:10"(KST). 못 읽으면 null. */
@OptIn(ExperimentalTime::class)
internal fun lastSeenLabel(iso: String?, nowMillis: Long = Clock.System.now().toEpochMilliseconds()): String? {
    val at = iso?.let { runCatching { Instant.parse(it).toEpochMilliseconds() }.getOrNull() } ?: return null
    val sec = maxOf(0L, (nowMillis - at) / 1000)
    return when {
        sec < 60 -> "방금"
        sec < 3600 -> "${sec / 60}분 전"
        sec < 86400 -> "${sec / 3600}시간 전"
        else -> MessageTime.monthDayClock(iso)
    }
}

/** 기기 카드 머리 둘째 줄(LEADER-1361 1번): 켜짐 = OS, 꺼짐 = "Windows · 마지막 연결 3시간 전". 쓸 것이 없으면 null(줄 생략). */
@OptIn(ExperimentalTime::class)
internal fun deviceSubline(t: FileTarget, nowMillis: Long = Clock.System.now().toEpochMilliseconds()): String? {
    val seen = if (t.online) null else lastSeenLabel(t.lastSeen, nowMillis)?.let { "마지막 연결 $it" }
    return listOfNotNull(osLabel(t.os), seen).joinToString(" · ").ifEmpty { null }
}

/** 기기 시트의 정보 줄: OS · 상태 · (꺼졌으면) 마지막 연결 · (별칭이 있으면) 원래 이름. */
@OptIn(ExperimentalTime::class)
internal fun deviceInfoLines(t: FileTarget, nowMillis: Long = Clock.System.now().toEpochMilliseconds()): List<String> = listOfNotNull(
    osLabel(t.os)?.let { "OS: $it" },
    "상태: ${if (t.online) "연결됨" else "꺼져 있음"}",
    if (t.online) null else lastSeenLabel(t.lastSeen, nowMillis)?.let { "마지막 연결: $it" },
    if (t.alias.isNullOrEmpty()) null else "원래 이름: ${t.host ?: "기기 ${t.id.take(8)}"}",
)

/** 자동 백업 스위치 줄 둘째 줄(UX-434 #8). */
internal const val BACKUP_HINT = "하루 한 번, 충전 중이고 와이파이일 때 사진·다운로드를 맥미니로"
internal const val BACKUP_DENIED = "사진 권한이 있어야 백업할 수 있어요"

/** "마지막 백업 · 오늘 03:12 · 24개" / "마지막 백업 실패 · <이유>" / 한 번도 안 돌았으면 null(줄 없음). 시각은 KST. */
@OptIn(ExperimentalTime::class)
internal fun backupLastLine(last: BackupResult?, nowMillis: Long = Clock.System.now().toEpochMilliseconds()): String? {
    last ?: return null
    if (last.error != null) return "마지막 백업 실패 · ${last.error}"
    val day = MessageTime.day(last.at) ?: return "마지막 백업 · ${last.count}개"
    val today = MessageTime.day(Instant.fromEpochMilliseconds(nowMillis).toString()) ?: day
    val clock = MessageTime.monthDayClock(last.at)?.substringAfterLast(' ').orEmpty()
    return "마지막 백업 · ${MessageTime.dayLabel(day, today)} $clock · ${last.count}개"
}

/** [지금 백업] 버튼 글: 도는 중이면 "백업 중… 12/40"(세기 전이면 "백업 중…"). */
internal fun backupButtonLabel(progress: BackupProgress?): String = when {
    progress == null -> "지금 백업"
    progress.total == 0 -> "백업 중…"
    else -> "백업 중… ${progress.done}/${progress.total}"
}

/** 꺼진 기기 폴더 화면 맨 위 안내(LEADER-1361 2번): "꺼져 있어요 · 12월 14일 23:10에 본 목록". */
internal fun staleNotice(seenAt: String?): String =
    "꺼져 있어요 · " + (seenAt?.let { runCatching { MessageTime.monthDayClock(it) }.getOrNull() }?.let { "${it}에 본 목록" } ?: "전에 본 목록")

internal const val STALE_UNSEEN = "꺼져 있을 때 본 적 없는 폴더예요"

/** [켜기] 뒤 기기가 연결되기를 기다리는 시간과 다시 보는 간격(LEADER-1361 2번). */
internal const val WAKE_WAIT_MS = 90_000L
internal const val WAKE_POLL_MS = 3_000L
internal const val WAKE_FAILED = "켜지지 않았어요. 그 PC의 '네트워크로 깨우기' 설정을 확인해 주세요"

/** 준비 안 된 기기의 알약 글과 할 일 한 줄(UX 2-2). */
internal fun reasonPill(reason: String?): String = when (reason) {
    "offline" -> "꺼져 있음"
    "disabled" -> "허용 꺼짐"
    "needs_update", "unsupported" -> "업데이트 필요"
    else -> "준비 안 됨"
}

internal fun reasonHint(reason: String?, os: String?): String = when (reason) {
    "offline" -> "그 기기를 켜고 Moonlet 앱을 열어요"
    "disabled" -> if (os == "macos") "그 맥의 Moonlet 메뉴 막대 '원격 조종 허용(파일만)'에서 켜요"
        else "그 PC의 Moonlet 창 메뉴 막대 '원격 조종 허용'에서 켜요"
    else -> "그 기기에서 Moonlet 앱을 업데이트해요"
}
