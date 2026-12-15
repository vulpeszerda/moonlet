package com.stellaforge.moonlet.core.remote

import com.stellaforge.moonlet.core.files.FILE_CHUNK
import com.stellaforge.moonlet.core.network.ApiException
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Semaphore
import kotlinx.coroutines.sync.withPermit
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put

/*
 * 파일 탐색기의 기기 쪽(설계 AR-51 3절): 서버가 rc `fs_*`로 이 기기의 파일을 보고·주고받는다.
 * 명령은 웹소켓으로 오고, 파일 내용은 HTTP로 서버와 주고받는다([RemoteTransfers]) — 웹소켓 받기 루프를 막지 않게.
 * 실제 파일 일은 플랫폼의 [RemoteFilesHost](데스크톱 맥·Windows, `java.nio.file`). Android·iOS·웹은 없다.
 */

/** 항목 하나(서버 `files_log`·목록과 같은 모양). [mtime]은 밀리초. */
data class RemoteFileEntry(
    val name: String,
    val path: String,
    val kind: String,
    val size: Long,
    val mtime: Long,
    val hidden: Boolean,
    val mime: String?,
    val linkTarget: String? = null,
    val linkKind: String? = null,
    val readable: Boolean = true,
    val writable: Boolean = true,
)

data class RemoteFileRoots(val home: String, val roots: List<Pair<String, String>>, val sep: String, val os: String)

data class RemoteFileList(val path: String, val parent: String?, val entries: List<RemoteFileEntry>, val total: Int, val truncated: Boolean)

/** 올리기 받는 쪽 — `<최종 이름>.moonlet-part`에 쓰고 [commit]에서 이름을 바꾼다. 실패하면 [abort]가 조각 파일을 지운다. */
interface RemoteFileWriter {
    suspend fun write(bytes: ByteArray)
    /** 실제로 쓴 최종 경로(같은 이름이 있어 rename이면 바뀐 이름). */
    suspend fun commit(): String
    suspend fun abort()
}

/**
 * 플랫폼이 구현하는 파일 일. 실패는 [RemoteError] — code는 서버 표(not_found·permission·exists·no_trash·not_dir·is_dir·not_image·bad_name)로.
 * 지우기는 휴지통만 — 휴지통이 없는 곳(Windows 이동식·네트워크 드라이브 등)은 `no_trash`로 거절한다(영구 삭제 없음).
 */
/** 네트워크 카드 하나(이름·표시 이름·MAC "aa:bb:…"·사설 IPv4) — [pickNetwork]이 고른다. */
data class NetCard(val name: String, val display: String, val mac: String, val ip: String)

private val VIRTUAL_NET = listOf("virtual", "vmware", "hyper-v", "vbox", "virtualbox", "vpn", "tap", "tun", "bluetooth", "docker",
    "wsl", "loopback", "utun", "bridge", "awdl", "llw", "zerotier", "tailscale")
private val WIFI_NET = listOf("wi-fi", "wifi", "wireless", "wlan", "802.11", "무선")

/** 깨우기에 쓸 카드: 가상 카드는 빼고 유선 우선(Wi-Fi는 꺼진 뒤 신호를 못 받는 경우가 많다). 없으면 null. */
fun pickNetwork(cards: List<NetCard>): Pair<String, String>? {
    fun has(c: NetCard, words: List<String>) = words.any { it in c.name.lowercase() || it in c.display.lowercase() }
    return cards.filter { !has(it, VIRTUAL_NET) }
        .sortedBy { if (has(it, WIFI_NET)) 1 else 0 }
        .firstOrNull()?.let { it.mac to it.ip }
}

interface RemoteFilesHost {
    val hostName: String
    /** "macos" | "windows". 서버 targets가 기기 OS를 보인다. */
    val os: String
    /** 이 기기의 (MAC 주소, 사설 IPv4) — 유선 우선. 꺼진 뒤 맥미니가 Wake-on-LAN으로 깨울 때 쓴다(LEADER-1361 2번). 모르면 null. */
    fun network(): Pair<String, String>? = null
    suspend fun roots(): RemoteFileRoots
    suspend fun list(path: String, max: Int): RemoteFileList
    suspend fun stat(path: String): RemoteFileEntry
    /** 글 앞 [maxBytes]바이트와 전체 크기. */
    suspend fun readText(path: String, maxBytes: Int): Pair<ByteArray, Long>
    /** 그림을 긴 변 [maxSide]px JPEG로. 그림이 아니면 RemoteError("not_image"). */
    suspend fun thumb(path: String, maxSide: Int): ByteArray
    /** PDF [n]쪽(1부터)을 긴 변 [maxSide]px JPEG로 + 전체 쪽 수(LEADER-1361 6번). 못 그리는 플랫폼·파일은 RemoteError("not_image"). */
    suspend fun pdfPage(path: String, n: Int, maxSide: Int): Pair<ByteArray, Int> = throw RemoteError("not_image", "PDF를 그릴 수 없어요")
    suspend fun pdfPages(path: String): Int = throw RemoteError("not_image", "PDF를 그릴 수 없어요")
    suspend fun mkdir(path: String): RemoteFileEntry
    suspend fun rename(path: String, name: String): RemoteFileEntry
    /** 같은 기기 안 다른 폴더 [toDir]로 옮기기(파일 노바, LEADER-1361). 같은 이름이 있으면 덮지 않고 `exists`. 못 하는 플랫폼은 `failed`. */
    suspend fun move(path: String, toDir: String): RemoteFileEntry = throw RemoteError("failed", "이 기기는 옮기기를 할 수 없어요")
    suspend fun trash(path: String)
    /**
     * 휴지통으로 보내고 휴지통 안 경로를 돌려준다(되살리기용, LEADER-1361 9번). 그 자리를 모르는 플랫폼은 null —
     * 그 줄은 휴지통 목록에 보이지만 되살릴 수 없다.
     */
    suspend fun trashTo(path: String): String? { trash(path); return null }
    /** 휴지통 안 [trashPath]를 원래 자리 [path]로. 같은 이름이 있으면 "이름 (2)", 원래 폴더가 없으면 만든다. 실제로 놓인 항목을 돌려준다. */
    suspend fun restore(trashPath: String, path: String): RemoteFileEntry = throw RemoteError("needs_update", "이 기기는 되살리기를 할 수 없어요")
    /** 파일의 [offset]부터 최대 [max]바이트. 끝이면 빈 배열. */
    suspend fun read(path: String, offset: Long, max: Int): ByteArray
    /** 올리기 받는 쪽. [onConflict]: fail(있으면 exists) · rename("이름 (2).확장자") · replace(있던 파일은 휴지통 — 못 넣으면 no_trash). */
    suspend fun openWrite(path: String, onConflict: String): RemoteFileWriter
    /** 홈이 있는 디스크 사용량(저장 공간 분석, 파일 메뉴 개선 10번). 못 하는 플랫폼은 `unsupported`. */
    suspend fun usage(): RemoteDiskUsage = throw RemoteError("unsupported", "이 기기는 저장 공간을 볼 수 없어요")
    /** 파일 [path]의 앞 [limit]바이트(null이면 전체) 내용 해시(SHA-256 hex) — 중복 찾기가 쓴다. 읽은 뒤 연 때(atime)는 되돌린다. */
    suspend fun digest(path: String, limit: Long? = null): String = throw RemoteError("unsupported", "이 기기는 중복 찾기를 할 수 없어요")
}

/** 디스크 사용량(바이트). used = total - free. */
data class RemoteDiskUsage(val total: Long, val used: Long, val free: Long)

/** 서버와의 파일 내용 HTTP. [MoonletApi]의 전송 길을 감싼다(시험에서는 가짜). */
interface RemoteTransferApi {
    suspend fun putChunk(xfer: String, token: String, offset: Long, data: ByteArray): Long
    suspend fun received(xfer: String, token: String): Long?
    suspend fun download(url: String, token: String, from: Long, sink: suspend (ByteArray) -> Unit): Long
    suspend fun finish(xfer: String, token: String, ok: Boolean, code: String?, message: String?, path: String?)
}

/**
 * 전송 담당(기기에서 동시 [PARALLEL]개). `fs_send`·`fs_recv`는 시작만 알리고 바로 답하고, 실제 전송은 여기서 뒤에서 돈다 —
 * 몇 분 걸리는 전송이 화면 조종·목록 보기 명령을 막지 않는다. 끊기면 서버가 받은 곳(`received`)부터 이어 보낸다(1·4·15초 뒤 3번).
 */
class RemoteTransfers(
    private val host: RemoteFilesHost,
    private val api: RemoteTransferApi,
    private val scope: CoroutineScope,
    private val retryDelaysMs: List<Long> = listOf(1_000, 4_000, 15_000),
    private val chunk: Int = FILE_CHUNK,
    private val onActivity: (String) -> Unit = {},
) {
    private val slots = Semaphore(PARALLEL)

    /** 받기: 이 기기 파일을 서버로 조각 올린다. */
    fun send(xfer: String, token: String, path: String, size: Long) {
        scope.launch {
            slots.withPermit {
                var offset = 0L
                var failures = 0
                while (offset < size) {
                    try {
                        val data = host.read(path, offset, chunk)
                        if (data.isEmpty()) break
                        offset = api.putChunk(xfer, token, offset, data)
                        failures = 0
                    } catch (e: CancellationException) {
                        throw e
                    } catch (e: Throwable) {
                        // 서버가 조각 순서를 고쳐 주면(409 offset) 그 자리부터. 전송이 끝났거나 취소됐으면(bad_state) 멈춘다.
                        if ((e as? ApiException)?.code in STOP_CODES) return@withPermit
                        if (failures >= retryDelaysMs.size) return@withPermit
                        delay(retryDelaysMs[failures++])
                        offset = runCatching { api.received(xfer, token) }.getOrNull() ?: offset
                    }
                }
                onActivity("받기")
            }
        }
    }

    /** 올리기: 서버에 모인 파일을 받아 [path]에 쓴다. 끝나면 finish로 알린다. */
    fun recv(xfer: String, token: String, url: String, path: String, size: Long, onConflict: String) {
        scope.launch {
            slots.withPermit {
                val writer = try {
                    host.openWrite(path, onConflict)
                } catch (e: CancellationException) {
                    throw e
                } catch (e: Throwable) {
                    report(xfer, token, e)
                    return@withPermit
                }
                var got = 0L
                var failures = 0
                while (got < size || size == 0L) {
                    try {
                        // 쓴 만큼 센다 — 도중에 끊겨도 다음 시도는 쓴 곳부터(Range)
                        api.download(url, token, got) { writer.write(it); got += it.size }
                        if (size == 0L) break
                        if (got < size) throw RemoteError("disconnected", "도중에 끊겼어요")
                    } catch (e: CancellationException) {
                        writer.abort()
                        throw e
                    } catch (e: Throwable) {
                        if (failures >= retryDelaysMs.size || (e as? ApiException)?.code in STOP_CODES) {
                            writer.abort()
                            report(xfer, token, e)
                            return@withPermit
                        }
                        delay(retryDelaysMs[failures++])
                    }
                }
                try {
                    val final = writer.commit()
                    api.finish(xfer, token, true, null, null, final)
                    onActivity("올리기")
                } catch (e: CancellationException) {
                    throw e
                } catch (e: Throwable) {
                    writer.abort()
                    report(xfer, token, e)
                }
            }
        }
    }

    private suspend fun report(xfer: String, token: String, e: Throwable) {
        val code = (e as? RemoteError)?.code ?: (e as? ApiException)?.code ?: "failed"
        runCatching { api.finish(xfer, token, false, code, e.message ?: "실패", null) }
    }

    companion object {
        const val PARALLEL = 2
        private val STOP_CODES = setOf("bad_state", "not_found", "bad_token", "not_owner")
    }
}

/** 이름으로 찾은 것([searchNames]). [truncated] = [SEARCH_MAX]개를 넘음, [timedOut] = 시간 안에 다 못 봄. */
data class RemoteSearchResult(val entries: List<RemoteFileEntry>, val truncated: Boolean, val timedOut: Boolean)

const val SEARCH_MAX = 50
const val SEARCH_TIMEOUT_MS = 10_000L

/** 찾을 때 들어가지 않는 폴더(소문자) — 서버 `files.py` SEARCH_SKIP과 같은 표. 숨김(.으로 시작)·앱 묶음(.app 등)은 따로 뺀다. */
private val SEARCH_SKIP = setOf(
    "node_modules", "__pycache__", "library", "system", "applications", "private", "usr", "bin", "sbin", "cores", "dev",
    "opt", "etc", "var", "tmp", "volumes", "windows", "program files", "program files (x86)", "programdata", "appdata",
    "\$recycle.bin", "system volume information", "recovery", "perflogs",
)

internal fun searchSkip(name: String): Boolean {
    val low = name.lowercase()
    return low.startsWith(".") || low in SEARCH_SKIP || low.endsWith(".app") || low.endsWith(".bundle") || low.endsWith(".photoslibrary")
}

/**
 * 이름에 [query]가 든 파일·폴더를 찾는다(모든 기기에서 찾기, UX-434 4번 — 기기 `fs_search`와 "이 휴대폰"/"이 PC"가 같이 쓴다).
 * 홈부터, 이어 드라이브 뿌리를 폭 우선으로 내려간다. 숨김·시스템 폴더·node_modules·.git·링크는 들어가지 않는다.
 * [max]개를 넘거나 [timeoutMs]가 지나면 거기서 멈춘다. 못 여는 폴더는 건너뛴다.
 */
suspend fun searchNames(
    host: RemoteFilesHost,
    query: String,
    max: Int = SEARCH_MAX,
    timeoutMs: Long = SEARCH_TIMEOUT_MS,
    time: kotlin.time.TimeSource = kotlin.time.TimeSource.Monotonic,
): RemoteSearchResult {
    val q = query.trim().lowercase()
    if (q.isEmpty()) return RemoteSearchResult(emptyList(), false, false)
    val started = time.markNow()
    val roots = host.roots()
    // Android 내장 저장소의 Android 폴더(앱 데이터)는 들어가지 않는다
    val skipPaths = setOf(roots.home.trimEnd('/', '\\') + roots.sep + "Android")
    val queue = ArrayDeque<String>()
    val seen = HashSet<String>()
    (listOf(roots.home) + roots.roots.map { it.second }).forEach { if (seen.add(it)) queue.addLast(it) }
    val found = mutableListOf<RemoteFileEntry>()
    while (queue.isNotEmpty()) {
        if (started.elapsedNow().inWholeMilliseconds >= timeoutMs) return RemoteSearchResult(found, false, true)
        val dir = queue.removeFirst()
        val list = try {
            host.list(dir, 5000)
        } catch (e: CancellationException) {
            throw e
        } catch (e: Throwable) {
            continue
        }
        for (e in list.entries) {
            if (e.hidden || e.name.startsWith(".")) continue
            if (q in e.name.lowercase()) {
                if (found.size >= max) return RemoteSearchResult(found, true, false)
                found += e
            }
            if (e.kind == "dir" && !searchSkip(e.name) && e.path !in skipPaths && seen.add(e.path)) queue.addLast(e.path)
        }
    }
    return RemoteSearchResult(found, false, false)
}

/*
 * 저장 공간 분석(파일 메뉴 개선 10번, 결정 UP-421 = A) — 서버 `files_storage.py`와 같은 규칙. 연결된 PC(`fs_scan`)와 이 휴대폰·이 PC가 같이 쓴다.
 * large: 큰 순서 [SCAN_LARGE_MAX]개. dup: 크기가 같은 것끼리 묶고 내용 해시로 확인, [SCAN_DUP_MIN] 미만은 건너뜀, 아낄 크기 순서 [SCAN_DUP_MAX]묶음,
 * 묶음 안은 오래된(바꾼 때가 이른) 것부터. 숨은 폴더·`Library`·`Android/data`는 들어가지 않는다. [timeoutMs]가 지나면 거기까지 + partial.
 */
const val SCAN_TIMEOUT_MS = 60_000L
const val SCAN_LARGE_MAX = 50
const val SCAN_DUP_MAX = 30
const val SCAN_DUP_MIN = 1024L * 1024
private const val SCAN_HEAD = 64L * 1024

/** 한 무리(중복 찾기) — [files]는 오래된 것부터. */
data class RemoteDupGroup(val size: Long, val save: Long, val files: List<RemoteFileEntry>)

data class RemoteScan(val path: String, val entries: List<RemoteFileEntry>, val groups: List<RemoteDupGroup>, val partial: Boolean, val files: Int)

private fun scanSkip(e: RemoteFileEntry): Boolean {
    if (e.name.startsWith(".") || e.hidden || e.name == "Library") return true
    val parts = e.path.replace('\\', '/').trimEnd('/').split('/')
    return parts.size >= 2 && parts[parts.size - 2] == "Android" && parts.last() == "data"
}

suspend fun scanStorage(
    host: RemoteFilesHost,
    path: String?,
    kind: String,
    timeoutMs: Long = SCAN_TIMEOUT_MS,
    time: kotlin.time.TimeSource = kotlin.time.TimeSource.Monotonic,
): RemoteScan {
    if (kind != "large" && kind != "dup") throw RemoteError("bad_args", "kind는 large|dup입니다")
    val started = time.markNow()
    var partial = false
    fun over(): Boolean {
        if (!partial && started.elapsedNow().inWholeMilliseconds >= timeoutMs) partial = true
        return partial
    }
    val root = path?.takeIf { it.isNotEmpty() } ?: host.roots().home
    val stack = ArrayDeque<String>().apply { addLast(root) }
    val files = mutableListOf<RemoteFileEntry>()
    var count = 0
    while (stack.isNotEmpty() && !over()) {
        val list = try {
            host.list(stack.removeLast(), 5000)
        } catch (e: CancellationException) {
            throw e
        } catch (e: Throwable) {
            if (count == 0 && stack.isEmpty() && e is RemoteError) throw e  // 고른 폴더 자체를 못 열면 그 이유 그대로
            continue
        }
        for (e in list.entries) {
            if (scanSkip(e)) continue
            when (e.kind) {
                "dir" -> stack.addLast(e.path)
                "file" -> { count++; if (kind == "large" || e.size >= SCAN_DUP_MIN) files += e }
            }
        }
    }
    if (kind == "large") {
        val top = files.sortedWith(compareByDescending<RemoteFileEntry> { it.size }.thenBy { it.path }).take(SCAN_LARGE_MAX)
        return RemoteScan(root, top, emptyList(), partial, count)
    }
    val candidates = files.groupBy { it.size }.values.filter { it.size >= 2 }.sortedByDescending { it[0].size * (it.size - 1) }
    suspend fun split(items: List<RemoteFileEntry>, limit: Long?): List<List<RemoteFileEntry>> {
        val by = LinkedHashMap<String, MutableList<RemoteFileEntry>>()
        for (e in items) {
            if (over()) break
            val h = try { host.digest(e.path, limit) } catch (x: CancellationException) { throw x } catch (x: Throwable) { continue }
            by.getOrPut(h) { mutableListOf() } += e
        }
        return by.values.filter { it.size >= 2 }
    }
    val groups = mutableListOf<RemoteDupGroup>()
    for (same in candidates) {
        if (over()) break
        val size = same[0].size
        val heads = if (size > SCAN_HEAD) split(same, SCAN_HEAD) else listOf(same)
        for (head in heads) for (g in split(head, null)) {
            groups += RemoteDupGroup(size, size * (g.size - 1), g.sortedWith(compareBy<RemoteFileEntry> { it.mtime }.thenBy { it.path }))
        }
    }
    val top = groups.sortedWith(compareByDescending<RemoteDupGroup> { it.save }.thenBy { it.files[0].path }).take(SCAN_DUP_MAX)
    return RemoteScan(root, emptyList(), top, partial, count)
}

internal fun RemoteScan.toJson(): JsonObject = buildJsonObject {
    put("path", path)
    put("partial", partial)
    put("files", files)
    put("entries", kotlinx.serialization.json.JsonArray(entries.map { it.toJson() }))
    put("groups", kotlinx.serialization.json.JsonArray(groups.map { g ->
        buildJsonObject {
            put("size", g.size)
            put("save", g.save)
            put("files", kotlinx.serialization.json.JsonArray(g.files.map { it.toJson() }))
        }
    }))
}

internal fun RemoteFileEntry.toJson(): JsonObject = buildJsonObject {
    put("name", name)
    put("path", path)
    put("kind", kind)
    put("size", size)
    put("mtime", mtime)
    put("hidden", hidden)
    mime?.let { put("mime", it) }
    if (linkTarget != null) put("link", buildJsonObject { put("target", linkTarget); put("kind", linkKind ?: "other") })
    put("readable", readable)
    put("writable", writable)
}
