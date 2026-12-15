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
    /** 기기끼리 보내기 줄이면 그 묶음의 전송 띠 글("작업 PC → 맥미니 · 문서 · 3개", LEADER-1361 7번). [sent]는 끝까지의 진행 바이트. */
    val send: String? = null,
) {
    val ended: Boolean get() = phase in setOf("done", "failed", "canceled")
    val toDevice: Boolean get() = up && target != SERVER_TARGET && send == null
}

/** 보낼 곳: 기기 [target]의 폴더 [dir]. [place]는 알림 글의 폴더 이름("문서"), [sep]·[root]는 [열기]로 그 폴더 화면을 열 때. */
data class SendDest(val target: String, val targetName: String, val dir: String, val place: String, val sep: String, val root: String?)

/** 보내기 한 묶음이 끝남 — [done]개 보냄, [failed]개 실패(건너뛴 것은 둘 다 아님). */
data class SendDone(val dest: SendDest, val done: Int, val failed: Int)

/** 전송 띠 한 줄 글(UX-434 7번): "작업 PC → 맥미니 · 문서 · 3개". */
fun sendLabel(fromName: String, dest: SendDest, count: Int): String = "$fromName → ${dest.targetName} · ${dest.place} · ${count}개"

/** 받침이 있으면(ㄹ 빼고) "으로", 없으면 "로" — "문서로"·"홈으로"·"다운로드로". 한글이 아니면 "로". */
fun withRo(word: String): String {
    val last = word.lastOrNull() ?: return word
    if (last !in '가'..'힣') return "${word}로"
    val jong = (last - '가') % 28
    return if (jong == 0 || jong == 8) "${word}로" else "${word}으로"
}

/** 끝난 뒤 알림 글(스낵바): "맥미니 문서로 보냈어요". 일부 실패면 수를 밝힌다. */
fun sentMessage(d: SendDone): String {
    val where = "${d.dest.targetName} ${withRo(d.dest.place)}"
    return if (d.failed == 0) "$where 보냈어요" else "$where ${d.done}개 보냈어요(${d.failed}개 실패)"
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

    private val _sent = MutableSharedFlow<SendDone>(extraBufferCapacity = 8, onBufferOverflow = BufferOverflow.DROP_OLDEST)
    /** 보내기 한 묶음이 끝났을 때 — 화면이 "맥미니 문서로 보냈어요" + [열기]를 띄운다. */
    val sent: SharedFlow<SendDone> = _sent

    /**
     * 기기끼리 보내기(LEADER-1361 7번, UX-434): [from] 기기의 파일들을 [dest] 폴더로 복사한다(원본은 그대로). 한 파일씩 차례로.
     * - 서버 대상끼리(맥미니·연결된 PC): 서버가 바로 잇는다 — 이 앱은 진행만 본다(휴대폰에 내려받지 않음).
     * - 이 휴대폰/이 PC가 보내면: 지금의 올리기 그대로. 받으면: 서버 받기 → 이 기기에 쓰기를 이어서.
     * 같은 이름이면 올리기와 같은 [ask]로 묻는다.
     */
    fun send(from: String, fromName: String, entries: List<FileEntry>, dest: SendDest, ask: suspend (String, Int) -> Pair<Conflict, Boolean>) {
        val files = entries.filter { !it.isDir }
        if (files.isEmpty()) return
        val label = sendLabel(fromName, dest, files.size)
        val keys = files.map { add(TransferItem(nextKey++, it.name, dest.target, dest.targetName, up = false, size = it.size, send = label)) }
        jobs[keys.first()] = scope.launch {
            val asker = Asker(ask)
            var done = 0
            var failed = 0
            files.forEachIndexed { i, e ->
                val key = keys[i]
                asker.name = e.name
                asker.rest = files.size - i - 1
                val outcome = try {
                    set(key) { it.copy(phase = "sending") }
                    sendOne(key, from, e, dest, asker)
                } catch (x: CancellationException) {
                    throw x
                } catch (x: ApiException) {
                    fail(key, x.message); false
                } catch (x: Throwable) {
                    fail(key, "보내지 못했어요"); false
                }
                when (outcome) {
                    true -> { done++; set(key) { it.copy(phase = "done", sent = it.size) } }
                    false -> failed++
                    null -> set(key) { it.copy(phase = "canceled", detail = "건너뜀") }
                }
            }
            if (done > 0) _changed.tryEmit(dest.target to dest.dir)
            if (done + failed > 0) _sent.tryEmit(SendDone(dest, done, failed))
        }
    }

    /** 같은 이름 묻기(올리기와 같은 물음) — "남은 N개도 같게"면 다음 파일부터 묻지 않는다. */
    private class Asker(private val ask: suspend (String, Int) -> Pair<Conflict, Boolean>) {
        var name = ""
        var rest = 0
        private var always: Conflict? = null

        /** [start]("fail") → 같은 이름이면 물어 고른 방식으로 다시. 건너뛰기면 null. */
        suspend fun <T> run(start: suspend (String) -> T): T? = try {
            start("fail")
        } catch (x: ApiException) {
            if (x.code != "exists") throw x
            val choice = always ?: ask(name, rest).let { (c, all) -> if (all) always = c; c }
            choice.wire?.let { start(it) }
        }
    }

    /** 파일 하나 보내기. true = 보냄 · false = 실패(줄에 적음) · null = 건너뜀. */
    private suspend fun sendOne(key: Int, from: String, e: FileEntry, dest: SendDest, asker: Asker): Boolean? {
        val local = from == LOCAL_TARGET
        val toLocal = dest.target == LOCAL_TARGET
        val path = dest.dir.trimEnd(dest.sep.first()) + dest.sep + e.name
        when {
            !local && !toLocal -> {
                var x = asker.run { mode -> files.copy(from, e.path, dest.target, dest.dir, mode) } ?: return null
                set(key) { it.copy(xfer = x.id, size = x.size) }
                while (!x.ended) {
                    // 기기에서 맥미니까지(received)와 맥미니에서 받는 쪽까지(delivered)의 평균 — 맥미니 원본이면 delivered만
                    val p = if (from == SERVER_TARGET) x.delivered else if (dest.target == SERVER_TARGET) x.received else (x.received + x.delivered) / 2
                    set(key) { it.copy(sent = p, size = x.size) }
                    delay(POLL_MS)
                    x = files.xfer(x.id)
                }
                if (x.state != "done") { fail(key, x.detail ?: "보내지 못했어요"); return false }
                return true
            }
            local && !toLocal -> {
                val (xfer, chunk) = asker.run { mode -> files.startUpload(dest.target, dest.dir, e.name, e.size, mode) } ?: return null
                set(key) { it.copy(xfer = xfer.id) }
                var x = files.sendChunks(xfer, chunk, { off, max -> files.readLocal(e.path, off, max) }) { s ->
                    set(key) { it.copy(sent = if (dest.target == SERVER_TARGET) s else s / 2) }
                }
                while (x.state == "delivering" || x.state == "receiving") {
                    set(key) { it.copy(sent = (x.received + x.delivered) / 2) }
                    delay(POLL_MS)
                    x = files.xfer(x.id)
                }
                if (x.state != "done") { fail(key, x.detail ?: "보내지 못했어요"); return false }
                return true
            }
            else -> {
                val writer = asker.run { mode -> files.writeLocal(path, mode) } ?: return null
                try {
                    if (local) {
                        var at = 0L
                        while (at < e.size) {
                            val b = files.readLocal(e.path, at, FILE_CHUNK)
                            if (b.isEmpty()) break
                            writer.write(b); at += b.size
                            set(key) { it.copy(sent = at) }
                        }
                    } else {
                        // 서버 받기(기기면 맥미니까지 올라옴) → 받기 링크에서 조각씩 이 기기에 쓴다. 링크는 10분이라 조각마다 새로 받는다
                        var x = files.download(from, e.path)
                        set(key) { it.copy(xfer = x.id, size = x.size) }
                        while (x.state == "receiving") {
                            set(key) { it.copy(sent = x.received / 2, size = x.size) }
                            delay(POLL_MS)
                            x = files.xfer(x.id)
                        }
                        if (x.state != "ready") { writer.abort(); fail(key, x.detail ?: "보내지 못했어요"); return false }
                        var at = 0L
                        while (at < x.size) {
                            val b = files.range(files.xfer(x.id), at, FILE_CHUNK)
                            if (b.isEmpty()) break
                            writer.write(b); at += b.size
                            set(key) { it.copy(sent = x.size / 2 + at / 2) }
                        }
                    }
                    writer.commit()
                    return true
                } catch (t: Throwable) {
                    writer.abort()
                    throw t
                }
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
