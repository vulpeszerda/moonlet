package com.stellaforge.moonlet.core.files

import com.russhwolf.settings.Settings
import com.stellaforge.moonlet.core.network.ApiException
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.sync.Mutex
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import kotlin.time.Clock
import kotlin.time.ExperimentalTime
import kotlin.time.Instant

/**
 * 휴대폰 자동 백업(LEADER-1361 8번, UX-434 #8 — 집주인 결정 UP-415 A): 사진·다운로드를 맥미니 `~/Moonlet 백업/<기기 이름>/사진·다운로드`로 복사한다.
 * - 휴대폰에서는 지우지 않는다. 같은 이름·같은 크기가 이미 있으면 다시 보내지 않는다. 이름만 같으면 서버가 "이름 (2)"로 쓴다(on_conflict rename).
 * - 보낸 파일은 기기 장부([BackupLedger])에도 적어, 맥미니 폴더가 커져 목록이 잘려도 다시 보내지 않는다.
 * - 언제 도는지(하루 한 번, 충전 중 + 와이파이)는 플랫폼이 정한다([BackupScheduler] — Android WorkManager). [지금 백업]은 조건 없이 [run].
 * - 한 번 돌 때마다 서버 files_log에 op=backup 한 줄(개수 포함).
 */
class PhoneBackup(
    private val source: BackupSource,
    private val server: BackupServer,
    private val ledger: BackupLedger,
    private val scheduler: BackupScheduler,
    private val settings: Settings = Settings(),
    private val now: () -> Long = ::nowMillis,
) {
    private val _enabled = MutableStateFlow(settings.getBoolean(KEY_ON, false))
    /** 스위치(기기마다 따로 — 이 기기 설정에만 저장). */
    val enabled: StateFlow<Boolean> = _enabled.asStateFlow()

    private val _last = MutableStateFlow(settings.getStringOrNull(KEY_LAST)?.let { runCatching { JSON.decodeFromString<BackupResult>(it) }.getOrNull() })
    /** 마지막 백업 결과. 한 번도 안 돌았으면 null. */
    val last: StateFlow<BackupResult?> = _last.asStateFlow()

    private val _progress = MutableStateFlow<BackupProgress?>(null)
    /** 도는 중이면 (끝낸 수, 전체 수). 아니면 null. */
    val progress: StateFlow<BackupProgress?> = _progress.asStateFlow()

    private val running = Mutex()

    /**
     * 스위치. 켤 때 사진 권한을 먼저 묻고([BackupSource.requestAccess]) 거절하면 꺼진 채 false.
     * 켜면 정해진 때 작업을 등록하고, 끄면 지운다.
     */
    suspend fun setEnabled(on: Boolean): Boolean {
        if (on && !source.requestAccess()) {
            save(false)
            return false
        }
        save(on)
        if (on) scheduler.schedule() else scheduler.cancel()
        return true
    }

    /** 앱을 켤 때: 켜져 있으면 등록을 다시 확인한다(지워졌어도 되살린다 — 이미 있으면 그대로 둔다). */
    fun ensureScheduled() {
        if (_enabled.value) scheduler.schedule()
    }

    private fun save(on: Boolean) {
        settings.putBoolean(KEY_ON, on)
        _enabled.value = on
    }

    /**
     * 한 번 돈다([trigger] = "auto" 정해진 때 · "now" [지금 백업]). 이미 도는 중이면 기다리지 않고 null.
     * 결과는 [last]에 남고 서버 files_log에 한 줄.
     */
    suspend fun run(trigger: String): BackupResult? {
        if (!running.tryLock()) return null
        val started = now()
        var copied = 0
        var skipped = 0
        var failed = 0
        var error: String? = null
        val device = safeFolderName(source.deviceName())
        _progress.value = BackupProgress(0, 0)
        try {
            val home = server.home()
            val top = "$home/$BACKUP_DIR"
            val base = "$top/$device"
            val plan = listOf(PHOTOS to source.photos(), DOWNLOADS to source.downloads())
            val total = plan.sumOf { it.second.size }
            _progress.value = BackupProgress(0, total)
            val made = mutableSetOf<String>()
            val listed = mutableMapOf<String, FileList?>()
            suspend fun dir(path: String) {
                if (path in made) return
                server.ensureDir(path)
                made += path
            }
            dir(top)
            dir(base)
            var done = 0
            for ((folder, items) in plan) {
                dir("$base/$folder")
                for (item in items) {
                    val sub = item.rel.substringBeforeLast('/', "")
                    val name = item.rel.substringAfterLast('/')
                    val d = if (sub.isEmpty()) "$base/$folder" else "$base/$folder/$sub"
                    when {
                        ledger.has(item.key) -> skipped++
                        else -> {
                            // 하위 폴더(다운로드/KakaoTalk 등)는 한 단계씩 만든다
                            if (sub.isNotEmpty()) {
                                var p = "$base/$folder"
                                for (part in sub.split('/')) { p = "$p/$part"; dir(p) }
                            }
                            val list = listed.getOrPut(d) { server.list(d) }
                            if (alreadyThere(list, d, name, item.size)) {
                                ledger.add(item.key)
                                skipped++
                            } else if (send(d, name, item)) {
                                ledger.add(item.key)
                                copied++
                            } else {
                                failed++
                            }
                        }
                    }
                    _progress.value = BackupProgress(++done, total)
                }
            }
        } catch (e: CancellationException) {
            error = STOPPED
            throw e
        } catch (e: ApiException) {
            error = reasonOf(e)
        } catch (e: Exception) {
            error = UNREACHABLE
        } finally {
            if (error == null && failed > 0) error = "${failed}개를 보내지 못했어요"
            val result = BackupResult(Instant.fromEpochMilliseconds(now()).toString(), copied, error)
            _last.value = result
            settings.putString(KEY_LAST, JSON.encodeToString(BackupResult.serializer(), result))
            _progress.value = null
            running.unlock()
            // 기록은 실패해도 백업 결과를 바꾸지 않는다(맥미니가 꺼져 있으면 기록도 못 한다)
            runCatching { server.log(BackupLogBody(device, trigger, copied, skipped, failed, error, (now() - started).coerceAtLeast(0))) }
        }
        return _last.value
    }

    /** 같은 이름(또는 앞서 붙은 "이름 (2)"…)에 같은 크기가 이미 있나. 목록이 잘렸으면 그 이름만 따로 본다. */
    private suspend fun alreadyThere(list: FileList?, dir: String, name: String, size: Long): Boolean {
        if (list != null) {
            if (list.entries.any { !it.isDir && it.size == size && sameOrNumbered(it.name, name) }) return true
            if (!list.truncated) return false
        }
        return server.size("$dir/$name") == size
    }

    /** 한 파일 보내기. 이 파일만의 실패(읽기·너무 큼 등)면 false, 맥미니·로그인 문제면 던져 이번 백업을 멈춘다. */
    private suspend fun send(dir: String, name: String, item: BackupItem): Boolean = try {
        server.upload(dir, name, item.size) { offset, max ->
            try {
                source.read(item, offset, max)
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                throw ApiException(0, "휴대폰 파일을 읽지 못했어요", READ_FAILED)
            }
        }
    } catch (e: ApiException) {
        if (e.code in FILE_ONLY) false else throw e
    }

    companion object {
        const val BACKUP_DIR = "Moonlet 백업"
        const val PHOTOS = "사진"
        const val DOWNLOADS = "다운로드"
        internal const val READ_FAILED = "read_failed"
        /** 그 파일만의 실패 — 다음 파일로 간다. 그 밖(연결·로그인·공간)은 이번 백업을 멈춘다. */
        private val FILE_ONLY = setOf(READ_FAILED, "too_large", "bad_name", "bad_args", "not_found", "exists", "permission", "failed")
        internal const val UNREACHABLE = "맥미니에 닿지 않아요"
        /** 충전·와이파이가 끊겨 WorkManager가 멈춘 때 등 — 보낸 것은 장부에 있어 다음에 남은 것만 간다. */
        internal const val STOPPED = "중간에 멈췄어요. 다음 백업 때 이어서 보내요"
        private const val KEY_ON = "moonlet.backup.on"
        private const val KEY_LAST = "moonlet.backup.last"
        private val JSON = Json { ignoreUnknownKeys = true }

        /** 로그인이 풀렸으면 그 안내, 그 밖은 서버가 준 한 줄. */
        internal fun reasonOf(e: ApiException): String = when {
            e.status == 401 -> "로그인이 풀렸어요. 다시 로그인해 주세요"
            e.status == 0 && e.code == null -> UNREACHABLE
            else -> e.message.ifBlank { UNREACHABLE }
        }

        /** 기기 이름을 폴더 이름으로: 경로 글자(/ \ :)는 "_"로, 비면 "이 휴대폰". */
        fun safeFolderName(name: String): String =
            name.map { if (it in "/\\:" || it.code < 32) '_' else it }.joinToString("").trim().trim('.').take(60).ifEmpty { "이 휴대폰" }

        /** "a.jpg" ↔ "a.jpg"·"a (2).jpg"·"a (3).jpg"… (서버 rename이 붙이는 꼴). */
        internal fun sameOrNumbered(have: String, name: String): Boolean {
            if (have == name) return true
            val dot = name.lastIndexOf('.')
            val stem = if (dot > 0) name.substring(0, dot) else name
            val ext = if (dot > 0) name.substring(dot) else ""
            if (!have.startsWith("$stem (") || !have.endsWith(")$ext")) return false
            return have.substring(stem.length + 2, have.length - ext.length - 1).toIntOrNull()?.let { it >= 2 } == true
        }
    }
}

@OptIn(ExperimentalTime::class)
private fun nowMillis(): Long = Clock.System.now().toEpochMilliseconds()

/** 자동 백업의 플랫폼 쪽 셋(Android만 넘긴다). */
class BackupPlatform(val source: BackupSource, val ledger: BackupLedger, val scheduler: BackupScheduler)

/** 백업할 이 기기 파일 하나. [rel] = 백업 폴더(사진·다운로드) 아래 상대 경로("/"로 나눔), [key] = 기기 장부에 적을 값(같은 파일이면 같다). */
data class BackupItem(val rel: String, val size: Long, val key: String)

/** 도는 중인 백업의 (끝낸 수, 전체 수). */
data class BackupProgress(val done: Int, val total: Int)

/** 마지막 백업: [at] ISO 시각, [count] 새로 보낸 수, [error] 실패 이유 한 줄(성공이면 null). */
@Serializable
data class BackupResult(val at: String, val count: Int, val error: String? = null)

/** 이 기기 쪽(Android): 사진·다운로드 목록과 읽기, 사진 권한, 기기 이름. */
interface BackupSource {
    /** 백업 폴더 이름이 될 기기 이름. */
    suspend fun deviceName(): String
    /** 사진 권한을 묻는다(이미 있으면 바로 true). */
    suspend fun requestAccess(): Boolean
    suspend fun photos(): List<BackupItem>
    suspend fun downloads(): List<BackupItem>
    suspend fun read(item: BackupItem, offset: Long, max: Int): ByteArray
}

/** 보낸 파일 장부(기기 안 파일). */
interface BackupLedger {
    fun has(key: String): Boolean
    fun add(key: String)
}

/** 정해진 때 작업(Android WorkManager — 하루 한 번, 충전 중 + 와이파이). */
interface BackupScheduler {
    fun schedule()
    fun cancel()
}

/** 맥미니 쪽 — 지금의 파일 API(목록·폴더 만들기·올리기)와 백업 기록 한 줄. */
interface BackupServer {
    suspend fun home(): String
    /** 폴더가 없으면 만든다(있으면 그대로). */
    suspend fun ensureDir(path: String)
    /** 폴더 목록. 아직 없으면 null. */
    suspend fun list(dir: String): FileList?
    /** 파일 크기. 없으면 null. */
    suspend fun size(path: String): Long?
    /** 올린다(같은 이름이 있으면 "이름 (2)"). 끝까지 갔으면 true. */
    suspend fun upload(dir: String, name: String, size: Long, read: suspend (Long, Int) -> ByteArray): Boolean
    suspend fun log(body: BackupLogBody)
}

@Serializable
data class BackupLogBody(
    val device: String,
    val trigger: String,
    val count: Int,
    val skipped: Int = 0,
    val failed: Int = 0,
    val error: String? = null,
    val ms: Long = 0,
)

/** [BackupServer]의 실제 길 — 맥미니(`server`) 대상 파일 API. */
class ApiBackupServer internal constructor(private val files: FilesRepository, private val log: suspend (BackupLogBody) -> Unit) : BackupServer {
    override suspend fun home(): String = files.roots(SERVER_TARGET).home.trimEnd('/')

    override suspend fun ensureDir(path: String) {
        try {
            files.mkdir(SERVER_TARGET, path)
        } catch (e: ApiException) {
            if (e.code != "exists") throw e
        }
    }

    override suspend fun list(dir: String): FileList? = try {
        files.list(SERVER_TARGET, dir)
    } catch (e: ApiException) {
        if (e.code == "not_found") null else throw e
    }

    override suspend fun size(path: String): Long? = try {
        files.stat(SERVER_TARGET, path).size
    } catch (e: ApiException) {
        if (e.code == "not_found") null else throw e
    }

    override suspend fun upload(dir: String, name: String, size: Long, read: suspend (Long, Int) -> ByteArray): Boolean {
        val (xfer, chunk) = files.startUpload(SERVER_TARGET, dir, name, size, onConflict = "rename")
        val end = if (xfer.ended) xfer else files.sendChunks(xfer, chunk, read)
        if (end.state == "done") return true
        throw ApiException(0, end.detail ?: "파일을 보내지 못했어요", end.error ?: "failed")
    }

    override suspend fun log(body: BackupLogBody) = log.invoke(body)
}
