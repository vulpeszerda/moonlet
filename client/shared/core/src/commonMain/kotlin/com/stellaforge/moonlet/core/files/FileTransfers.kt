package com.stellaforge.moonlet.core.files

import com.stellaforge.moonlet.core.network.ApiException
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.channels.BufferOverflow
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharedFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Semaphore
import kotlinx.coroutines.sync.withPermit

/** 올릴 파일 하나 — 이름·크기와 그 자리 바이트를 읽는 함수(플랫폼 고르기 창이 준다). */
class UploadSource(val name: String, val size: Long, val read: suspend (offset: Long, max: Int) -> ByteArray)

/** 같은 이름이 있을 때 고른 것(UX 2-8): 둘 다 두기(rename) · 바꾸기(replace, 있던 파일은 휴지통) · 건너뛰기. */
enum class Conflict(val wire: String?) { RENAME("rename"), REPLACE("replace"), SKIP(null) }

/** 전송 띠·시트의 줄 하나. [phase]: queued · sending · delivering(기기까지) · preparing(받기 준비) · done · failed · canceled. */
data class TransferItem(
    val key: Int,
    val name: String,
    val target: String,
    val targetName: String,
    val up: Boolean,
    val size: Long,
    val sent: Long = 0,
    val delivered: Long = 0,
    val phase: String = "queued",
    val detail: String? = null,
    val xfer: String? = null,
) {
    val ended: Boolean get() = phase in setOf("done", "failed", "canceled")
    val toDevice: Boolean get() = up && target != SERVER_TARGET
}

/**
 * 앱 전체에 하나 — 파일 화면을 떠나도 전송은 이어진다(전송 띠 TransferDock가 이것을 그린다). 올리기는 동시 [PARALLEL]개(서버 한도 4 안).
 * 실패한 줄은 [retry]로 서버가 받은 곳부터 이어 올린다. 받기는 준비되면 [opens]로 링크를 내보내 화면이 브라우저로 연다.
 */
class FileTransfers(private val files: FilesRepository, private val scope: CoroutineScope) {
    private val _items = MutableStateFlow<List<TransferItem>>(emptyList())
    val items: StateFlow<List<TransferItem>> = _items.asStateFlow()

    private val _opens = MutableSharedFlow<String>(extraBufferCapacity = 8, onBufferOverflow = BufferOverflow.DROP_OLDEST)
    /** 받기 링크(공개 주소). 화면이 open_url처럼 바깥 브라우저로 연다. */
    val opens: SharedFlow<String> = _opens

    /** 올리기·받기가 끝나 폴더 목록을 다시 받아야 할 때(대상, 폴더 경로). */
    private val _changed = MutableSharedFlow<Pair<String, String>>(extraBufferCapacity = 8, onBufferOverflow = BufferOverflow.DROP_OLDEST)
    val changed: SharedFlow<Pair<String, String>> = _changed

    private val slots = Semaphore(PARALLEL)
    private val jobs = mutableMapOf<Int, Job>()
    private val sources = mutableMapOf<Int, Triple<String, UploadSource, String>>()  // key → (dir, 원본, onConflict)
    private var nextKey = 0

    /**
     * 여러 파일 올리기. 같은 이름이면 [ask](파일 이름 → 고른 것, "남은 N개도 같게"면 true)를 부른다 — 답을 정하면 남은 파일에 그대로 쓴다.
     */
    fun upload(target: String, targetName: String, dir: String, picked: List<UploadSource>, ask: suspend (String, Int) -> Pair<Conflict, Boolean>) {
        val keys = picked.map { add(TransferItem(nextKey++, it.name, target, targetName, up = true, size = it.size)) }
        scope.launch {
            var always: Conflict? = null
            picked.forEachIndexed { i, src ->
                val key = keys[i]
                var mode = "fail"
                val started = try {
                    files.startUpload(target, dir, src.name, src.size, mode)
                } catch (e: CancellationException) {
                    throw e
                } catch (e: ApiException) {
                    if (e.code != "exists") { fail(key, e.message); null } else {
                        val choice = always ?: ask(src.name, picked.size - i - 1).let { (c, all) -> if (all) always = c; c }
                        val wire = choice.wire
                        if (wire == null) { set(key) { it.copy(phase = "canceled", detail = "건너뜀") }; null } else {
                            mode = wire
                            runCatching { files.startUpload(target, dir, src.name, src.size, wire) }
                                .onFailure { fail(key, (it as? ApiException)?.message ?: "올리지 못했어요") }.getOrNull()
                        }
                    }
                }
                if (started != null) {
                    sources[key] = Triple(dir, src, mode)
                    run(key, started.first, started.second, src, from = 0, dir = dir)
                }
            }
        }
    }

    private fun run(key: Int, xfer: Xfer, chunk: Int, src: UploadSource, from: Long, dir: String) {
        set(key) { it.copy(xfer = xfer.id, phase = "queued", detail = null) }
        jobs[key] = scope.launch {
            slots.withPermit {
                set(key) { it.copy(phase = "sending") }
                try {
                    var x = files.sendChunks(xfer, chunk, src.read, from) { sent -> set(key) { it.copy(sent = sent) } }
                    // 기기 대상: 맥미니까지 다 오면 기기가 받아 간다 — 끝날 때까지 두 단계 진행률
                    while (x.state == "delivering" || x.state == "receiving") {
                        set(key) { it.copy(phase = "delivering", sent = x.received, delivered = x.delivered) }
                        delay(POLL_MS)
                        x = files.xfer(x.id)
                    }
                    if (x.state == "done") {
                        set(key) { it.copy(phase = "done", sent = x.size, delivered = x.size) }
                        _changed.tryEmit(xfer.target to dir)
                    } else fail(key, x.detail ?: "올리지 못했어요")
                } catch (e: CancellationException) {
                    throw e
                } catch (e: ApiException) {
                    fail(key, e.message)
                } catch (e: Throwable) {
                    fail(key, "파일을 읽지 못했어요")
                }
            }
        }
    }

    /** 실패한 올리기를 서버가 받은 곳부터 다시(전송이 사라졌으면 처음부터 새로). */
    fun retry(key: Int) {
        val item = _items.value.firstOrNull { it.key == key } ?: return
        val (dir, src, mode) = sources[key] ?: return
        if (!item.up || item.phase != "failed") return
        scope.launch {
            val old = item.xfer?.let { runCatching { files.xfer(it) }.getOrNull() }
            if (old != null && old.state == "receiving") run(key, old, FILE_CHUNK, src, old.received, dir)
            else runCatching { files.startUpload(item.target, dir, src.name, src.size, mode) }
                .onSuccess { (x, chunk) -> run(key, x, chunk, src, 0, dir) }
                .onFailure { fail(key, (it as? ApiException)?.message ?: "올리지 못했어요") }
        }
    }

    /** 받기: 맥미니는 바로, 기기는 맥미니까지 올라오면 링크를 연다. */
    fun download(target: String, targetName: String, entry: FileEntry) {
        val key = add(TransferItem(nextKey++, entry.name, target, targetName, up = false, size = entry.size, phase = "preparing"))
        jobs[key] = scope.launch {
            try {
                var x = files.download(target, entry.path)
                set(key) { it.copy(xfer = x.id, size = x.size) }
                while (x.state == "receiving") {
                    set(key) { it.copy(sent = x.received, size = x.size) }
                    delay(POLL_MS)
                    x = files.xfer(x.id)
                }
                val url = files.openUrl(x)
                if (x.state == "ready" && url != null) {
                    set(key) { it.copy(phase = "done", sent = x.size) }
                    _opens.tryEmit(url)
                } else fail(key, x.detail ?: "받지 못했어요")
            } catch (e: CancellationException) {
                throw e
            } catch (e: ApiException) {
                fail(key, e.message)
            }
        }
    }

    fun cancelAll() {
        _items.value.filter { !it.ended }.forEach { item ->
            jobs[item.key]?.cancel()
            item.xfer?.let { id -> scope.launch { runCatching { files.cancel(id) } } }
            set(item.key) { it.copy(phase = "canceled") }
        }
    }

    /** 다 끝난 줄을 지운다(띠가 "✓ N개 올렸어요"를 보인 뒤). */
    fun clearEnded() = _items.update { list -> if (list.all { it.ended }) emptyList() else list }

    private fun add(item: TransferItem): Int {
        _items.update { it + item }
        return item.key
    }

    private fun set(key: Int, change: (TransferItem) -> TransferItem) =
        _items.update { list -> list.map { if (it.key == key) change(it) else it } }

    private fun fail(key: Int, detail: String) = set(key) { it.copy(phase = "failed", detail = detail) }

    companion object {
        const val PARALLEL = 2
        private const val POLL_MS = 1_000L
    }
}
