package com.stellaforge.moonlet.core.files

import com.stellaforge.moonlet.core.network.ApiException
import com.stellaforge.moonlet.core.network.MoonletApi
import com.stellaforge.moonlet.core.remote.RemoteError
import com.stellaforge.moonlet.core.remote.RemoteFileEntry
import com.stellaforge.moonlet.core.remote.RemoteFilesHost
import com.stellaforge.moonlet.core.remote.RemoteTransferApi
import com.stellaforge.moonlet.core.remote.scanStorage
import com.stellaforge.moonlet.core.remote.searchNames
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.delay

/**
 * 파일 탐색기(앱 화면 쪽) — 서버 `/api/files/…`를 부른다(설계 AR-51). 실패는 [ApiException](message = 서버 detail 한국어 한 줄).
 * 올리기는 서버가 준 조각 크기(8MB)로 순서대로 보내고, 끊기면 서버가 받은 곳(`received`)부터 이어 보낸다(1·4·15초 뒤 3번).
 */
class FilesRepository internal constructor(
    private val api: MoonletApi,
    private val local: RemoteFilesHost? = null,
    /** 이 기기 휴지통 장부(LEADER-1361 9번). 없으면(시험) 이 기기 휴지통 목록은 비어 있다. */
    private val localTrash: LocalTrashBook? = null,
) {
    /** 이 기기 파일을 바로 읽을 수 있나("이 휴대폰"/"이 PC" 카드, UX-304). */
    val hasLocal: Boolean get() = local != null
    /** 이 기기의 OS("android"·"macos"·"windows"). 없으면 null. */
    val localOs: String? get() = local?.os

    suspend fun targets(): List<FileTarget> = api.fileTargets()
    /** 열린 주간 정리안(파일 첫 화면 맨 위 줄). 없거나 못 받으면(옛 서버 등) null — 줄을 그리지 않을 뿐 화면을 막지 않는다. */
    suspend fun tidy(): TidyBrief? = try { api.fileTidy().tidy } catch (e: ApiException) { null }
    /** 기기 별칭 바꾸기(빈 글 = 원래 이름으로). */
    suspend fun renameTarget(target: String, name: String): FileTarget = api.fileTargetName(target, name.trim())
    /** 꺼진 PC에 깨우기 신호(Wake-on-LAN). 켜졌는지는 [targets]로 다시 본다. */
    suspend fun wake(target: String) { api.fileWake(target) }
    /** 첫 화면 즐겨찾기·최근 연 파일(LEADER-1361 5번). "이 기기"(LOCAL_TARGET)는 기기마다 다른 곳이라 넣지 않는다. */
    suspend fun home(): FilesHome = api.filesHome()
    suspend fun addFavorite(target: String, path: String): FilesHome = api.addFileFavorite(target, path)
    suspend fun removeFavorite(target: String, path: String): FilesHome = api.removeFileFavorite(target, path)
    /** 파일 메뉴에서 열거나 받은 파일을 최근 목록 맨 위에. 이 기기 파일은 쌓지 않는다(null). */
    suspend fun addRecent(target: String, path: String, name: String): FilesHome? =
        if (target == LOCAL_TARGET) null else api.addFileRecent(target, path, name)
    suspend fun removeRecent(target: String, path: String): FilesHome = api.removeFileRecent(target, path)
    suspend fun roots(target: String): FileRoots =
        if (target == LOCAL_TARGET) onLocal {r -> r.roots().let { FileRoots(it.home, it.roots.map { (n, p) -> FileRoot(n, p) }, it.sep, it.os) } }
        else api.fileRoots(target)
    suspend fun list(target: String, path: String): FileList =
        if (target == LOCAL_TARGET) onLocal {r -> r.list(path, LOCAL_MAX).let { FileList(it.path, it.parent, it.entries.map { e -> e.toEntry() }, it.total, it.truncated) } }
        else api.fileList(target, path)
    /** 이름(맥미니는 글 내용까지)으로 찾기 — 모든 기기에서 찾기(UX-434 4번). 이 기기는 앱이 직접 이름만. */
    suspend fun search(target: String, q: String): FileSearch =
        if (target == LOCAL_TARGET) onLocal { r ->
            searchNames(r, q).let { FileSearch(it.entries.map { e -> e.toEntry().copy(match = "name") }, it.truncated, it.timedOut) }
        } else api.fileSearch(target, q)
    /** 기기 시트의 사용량 막대(파일 메뉴 개선 10번). 이 기기는 앱이 직접(서버를 거치지 않는다). */
    suspend fun usage(target: String): FileUsage =
        if (target == LOCAL_TARGET) onLocal { r -> r.usage().let { FileUsage(it.total, it.used, it.free) } } else api.fileUsage(target)

    /** 큰 파일([kind] "large")·중복 파일("dup") 찾기 — [path]가 없으면 그 기기 홈. 이 기기는 앱이 직접 같은 규칙([scanStorage])으로. */
    suspend fun scan(target: String, kind: String, path: String? = null): FileScan =
        if (target == LOCAL_TARGET) onLocal { r ->
            scanStorage(r, path, kind).let { s ->
                FileScan(s.path, s.entries.map { it.toEntry() },
                    s.groups.map { g -> DupGroup(g.size, g.save, g.files.map { it.toEntry() }) }, s.partial)
            }
        } else api.fileScan(target, kind, path)

    suspend fun stat(target: String, path: String): FileEntry =
        if (target == LOCAL_TARGET) onLocal {it.stat(path).toEntry() } else api.fileStat(target, path)
    suspend fun text(target: String, path: String): FileText =
        if (target == LOCAL_TARGET) onLocal {r -> r.readText(path, LOCAL_TEXT).let { (b, total) -> FileText(b.decodeToString(), total, total > b.size) } }
        else api.fileText(target, path)
    suspend fun thumb(target: String, path: String): ByteArray =
        if (target == LOCAL_TARGET) onLocal {it.thumb(path, LOCAL_THUMB) } else api.fileThumb(target, path)
    /** PDF [n]쪽(1부터) 큰 그림 — 서버가 쪽마다 그려 준다(앱에 PDF 엔진 없음, LEADER-1361 6번). 이 기기 파일은 안 됨. */
    suspend fun page(target: String, path: String, n: Int): ByteArray = api.filePage(target, path, n)
    suspend fun pages(target: String, path: String): Int = api.filePages(target, path).pages

    /**
     * 앱 안 재생 주소(동영상) — 받기를 시작하고 그 재생 링크(Range)를 바깥 주소로. 휴대폰에는 파일을 받지 않는다.
     * 연결된 PC 파일은 PC가 서버로 조각을 올리는 대로 재생된다.
     */
    suspend fun playUrl(target: String, path: String): String {
        val x = api.fileDownload(target, path)
        return x.stream?.let(api::publicUrl) ?: throw ApiException(0, x.detail ?: "재생할 수 없어요", x.error ?: "no_stream")
    }
    suspend fun mkdir(target: String, path: String): FileEntry =
        if (target == LOCAL_TARGET) onLocal {it.mkdir(path).toEntry() } else api.fileMkdir(target, path)
    suspend fun rename(target: String, path: String, name: String): FileEntry =
        if (target == LOCAL_TARGET) onLocal {it.rename(path, name).toEntry() } else api.fileRename(target, path, name)
    suspend fun trash(target: String, paths: List<String>): TrashResult {
        if (target != LOCAL_TARGET) return api.fileTrash(target, paths)
        val done = mutableListOf<String>()
        val items = mutableListOf<TrashedItem>()
        val failed = mutableListOf<TrashFailure>()
        for (p in paths) {
            try {
                val moved = onLocal { it.trashTo(p) }
                done += p
                items += TrashedItem(p, moved)
            } catch (e: ApiException) { failed += TrashFailure(p, e.code ?: "failed", e.message) }
        }
        localTrash?.add(items)
        return TrashResult(done, failed, items)
    }

    // ---- 휴지통 목록·되돌리기(LEADER-1361 9번, UP-416 = C) ----

    /** 기기마다 휴지통 줄 수(Moonlet에서 지운 것, 30일 안). 이 기기는 [LOCAL_TARGET]. 옛 서버면 서버 기기는 빈 값. */
    suspend fun trashCounts(): Map<String, Int> {
        // 못 받으면(옛 서버 등) 서버 기기 줄만 안 보인다 — 첫 화면을 막지 않는다
        val server = try { api.fileTrashCounts().counts } catch (e: ApiException) { emptyMap() }
        val here = localTrash?.count() ?: 0
        return if (here > 0) server + (LOCAL_TARGET to here) else server
    }

    suspend fun trashList(target: String): List<TrashEntry> =
        if (target == LOCAL_TARGET) localTrash?.list().orEmpty() else api.fileTrashList(target).items

    /** 휴지통 줄 하나를 원래 자리로 — 실제로 놓인 경로(같은 이름이 있으면 "이름 (2)")를 돌려준다. */
    suspend fun restore(target: String, entry: TrashEntry): String {
        if (target != LOCAL_TARGET) return api.fileTrashRestore(target, entry.id).path ?: entry.origPath
        val from = entry.trashPath ?: throw ApiException(0, "휴지통 안 자리를 몰라 되살릴 수 없어요", "needs_update")
        val put = onLocal { it.restore(from, entry.origPath) }
        localTrash?.remove(entry.id)
        return put.path
    }

    /**
     * 방금 한 휴지통 보내기를 [되돌리기]: 서버 기기는 기록 줄([TrashResult.logId])로 서버가, 이 기기는 휴지통 안 자리에서 바로 되살린다.
     * 되살린 수를 돌려준다. 하나라도 못 하면 첫 실패를 [ApiException]으로.
     */
    suspend fun undoTrash(target: String, r: TrashResult): Int {
        if (target != LOCAL_TARGET) {
            val id = r.logId ?: throw ApiException(0, "이 서버는 되돌리기를 할 수 없어요", "unsupported")
            return undoResult(api.fileUndo(id))
        }
        val book = localTrash?.list().orEmpty()
        var n = 0
        for (i in r.items) {
            val from = i.trashPath ?: throw ApiException(0, "휴지통 안 자리를 몰라 되살릴 수 없어요", "needs_update")
            onLocal { it.restore(from, i.path) }
            book.firstOrNull { it.trashPath == from }?.let { localTrash?.remove(it.id) }
            n++
        }
        return n
    }

    /** 방금 한 이름 바꾸기를 [되돌리기]: 서버 기록 줄이 있으면 서버가(files_log에 undo), 이 기기·옛 서버는 원래 이름으로 다시 바꾼다. */
    suspend fun undoRename(target: String, renamed: FileEntry, oldName: String) {
        val id = renamed.logId
        if (target != LOCAL_TARGET && id != null) undoResult(api.fileUndo(id)) else rename(target, renamed.path, oldName)
    }

    /** 노바가 바꾼 묶음 하나를 [되돌리기](서버가 묶음 전부를). 되돌린 수. */
    suspend fun undo(logId: Long): Int = undoResult(api.fileUndo(logId))

    /** 노바가 마지막으로 파일을 바꾼 묶음(15분 안). 없거나 옛 서버면 null. */
    suspend fun novaChange(): NovaChange? = try { api.fileNovaChange().last } catch (e: ApiException) { null }

    private fun undoResult(r: UndoResult): Int {
        r.failed.firstOrNull()?.let { throw ApiException(0, it.message.ifEmpty { "되돌리지 못한 것이 있어요" }, it.code) }
        return r.done
    }

    /** 이 기기 파일의 [from]부터 최대 [len]바이트(뷰어). 끝이면 빈 배열. */
    suspend fun readLocal(path: String, from: Long, len: Int): ByteArray = onLocal {it.read(path, from, len) }

    /**
     * 이 기기 폴더에 쓰기(보내기 받는 쪽, LEADER-1361 7번). [onConflict]는 올리기와 같다(fail이면 같은 이름이 있을 때 code "exists").
     * 쓰기·commit 실패도 [ApiException]으로.
     */
    suspend fun writeLocal(path: String, onConflict: String): LocalWriter = LocalWriter(onLocal { it.openWrite(path, onConflict) })

    inner class LocalWriter internal constructor(private val w: com.stellaforge.moonlet.core.remote.RemoteFileWriter) {
        suspend fun write(bytes: ByteArray) = onLocal { w.write(bytes) }
        suspend fun commit(): String = onLocal { w.commit() }
        suspend fun abort() { runCatching { w.abort() } }
    }

    /** 기기끼리 보내기(복사, 원본은 그대로) — 서버가 기기 사이를 잇는다. 같은 이름이면 ApiException code "exists". */
    suspend fun copy(from: String, path: String, to: String, dir: String, onConflict: String = "fail"): Xfer =
        api.fileCopy(CopyBody(from, path, to, dir, onConflict))

    /** 이 기기 파일 일 — 실패([RemoteError])는 화면이 쓰는 [ApiException](message 한국어 한 줄)으로 바꾼다. */
    private suspend fun <T> onLocal(block: suspend (RemoteFilesHost) -> T): T {
        val host = local ?: throw ApiException(0, "이 기기 파일은 열 수 없어요", "unsupported")
        return try {
            block(host)
        } catch (e: CancellationException) {
            throw e
        } catch (e: RemoteError) {
            throw ApiException(0, e.message ?: "파일을 다루다 실패했어요", e.code)
        }
    }
    suspend fun download(target: String, path: String): Xfer = api.fileDownload(target, path)
    suspend fun xfer(id: String): Xfer = api.xfer(id)
    suspend fun cancel(id: String): Xfer = api.cancelXfer(id)

    /** 받기 링크(state ready의 [Xfer.url])에서 [from]부터 최대 [len]바이트(뷰어, DV-1719). */
    suspend fun range(xfer: Xfer, from: Long, len: Int): ByteArray =
        api.rangeBytes(xfer.url ?: throw ApiException(0, "받기 링크가 아직 없어요", "not_ready"), from, len)

    /** 받기 링크(서명, 10분)를 바깥 브라우저로 열 주소. */
    fun openUrl(xfer: Xfer): String? = xfer.url?.let(api::publicUrl)

    /** 올리기 시작(폴더·같은 이름·공간을 서버가 먼저 본다). 같은 이름이면 ApiException code "exists". */
    suspend fun startUpload(target: String, dir: String, name: String, size: Long, onConflict: String = "fail"): Pair<Xfer, Int> {
        val box = api.fileUpload(target, dir, name, size, onConflict)
        return box.xfer to (box.chunk ?: FILE_CHUNK)
    }

    /**
     * 조각을 [from]부터 끝까지 보낸다. [read]는 (offset, 최대 바이트) → 그 자리의 바이트. 보낸 끝 위치마다 [onSent].
     * 끝나면 서버의 전송 상태(맥미니는 done, 기기는 delivering → done)를 돌려준다.
     */
    suspend fun sendChunks(
        xfer: Xfer,
        chunk: Int,
        read: suspend (offset: Long, max: Int) -> ByteArray,
        from: Long = 0,
        retryDelaysMs: List<Long> = listOf(1_000, 4_000, 15_000),
        onSent: (Long) -> Unit = {},
    ): Xfer {
        var offset = from
        var failures = 0
        while (offset < xfer.size) {
            try {
                val data = read(offset, chunk)
                if (data.isEmpty()) throw ApiException(0, "파일을 끝까지 읽지 못했어요")
                offset = api.putChunk(xfer.id, offset, data)
                failures = 0
                onSent(offset)
            } catch (e: CancellationException) {
                throw e
            } catch (e: ApiException) {
                if (e.code in STOP || failures >= retryDelaysMs.size) throw e
                delay(retryDelaysMs[failures++])
                offset = runCatching { api.xfer(xfer.id) }.getOrNull()?.also { if (it.ended) return it }?.received ?: offset
            }
        }
        return api.xfer(xfer.id)
    }

    private companion object {
        val STOP = setOf("bad_state", "not_found", "too_large", "no_space", "not_owner", "exists", "protected", "permission")
        /** 서버 목록·글·작은 그림과 같은 한도. */
        const val LOCAL_MAX = 2000
        const val LOCAL_TEXT = 64 * 1024
        const val LOCAL_THUMB = 1024
    }
}

private fun RemoteFileEntry.toEntry() = FileEntry(
    name, path, kind, size, mtime, hidden, mime,
    linkTarget?.let { FileLink(it, linkKind ?: "other") }, readable, writable,
)

/** 기기 쪽 전송([com.stellaforge.moonlet.core.remote.RemoteTransfers])의 서버 길. */
internal class ApiTransfers(private val api: MoonletApi) : RemoteTransferApi {
    override suspend fun putChunk(xfer: String, token: String, offset: Long, data: ByteArray): Long =
        try {
            api.putChunk(xfer, offset, data, token)
        } catch (e: ApiException) {
            // 어긋난 조각(409 offset)은 서버가 받은 곳을 알려 준다 — 그 자리부터 다시
            if (e.code == "offset") received(xfer, token) ?: throw e else throw e
        }

    override suspend fun received(xfer: String, token: String): Long? = runCatching { api.xfer(xfer).received }.getOrNull()

    override suspend fun download(url: String, token: String, from: Long, sink: suspend (ByteArray) -> Unit): Long =
        api.xferData(url, token, from, sink)

    override suspend fun finish(xfer: String, token: String, ok: Boolean, code: String?, message: String?, path: String?) =
        api.finishXfer(xfer, token, ok, code, message, path)
}
