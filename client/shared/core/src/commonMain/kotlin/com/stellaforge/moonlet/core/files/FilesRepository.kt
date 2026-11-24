package com.stellaforge.moonlet.core.files

import com.stellaforge.moonlet.core.network.ApiException
import com.stellaforge.moonlet.core.network.MoonletApi
import com.stellaforge.moonlet.core.remote.RemoteTransferApi
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.delay

/**
 * 파일 탐색기(앱 화면 쪽) — 서버 `/api/files/…`를 부른다(설계 AR-51). 실패는 [ApiException](message = 서버 detail 한국어 한 줄).
 * 올리기는 서버가 준 조각 크기(8MB)로 순서대로 보내고, 끊기면 서버가 받은 곳(`received`)부터 이어 보낸다(1·4·15초 뒤 3번).
 */
class FilesRepository internal constructor(private val api: MoonletApi) {
    suspend fun targets(): List<FileTarget> = api.fileTargets()
    suspend fun roots(target: String): FileRoots = api.fileRoots(target)
    suspend fun list(target: String, path: String): FileList = api.fileList(target, path)
    suspend fun stat(target: String, path: String): FileEntry = api.fileStat(target, path)
    suspend fun text(target: String, path: String): FileText = api.fileText(target, path)
    suspend fun thumb(target: String, path: String): ByteArray = api.fileThumb(target, path)
    suspend fun mkdir(target: String, path: String): FileEntry = api.fileMkdir(target, path)
    suspend fun rename(target: String, path: String, name: String): FileEntry = api.fileRename(target, path, name)
    suspend fun trash(target: String, paths: List<String>): TrashResult = api.fileTrash(target, paths)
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
    }
}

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
