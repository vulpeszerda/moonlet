@file:OptIn(ExperimentalTime::class)

package com.stellaforge.moonlet.core.usage

import com.russhwolf.settings.Settings
import com.stellaforge.moonlet.core.network.ApiException
import com.stellaforge.moonlet.core.network.MoonletJson
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.serialization.Serializable
import kotlin.time.Clock
import kotlin.time.ExperimentalTime
import kotlin.time.Instant

/** 이용 기록 한 건. 서버 `POST /api/usage/events`가 받는 모양(설계 AR-17). */
@Serializable
data class UsageEvent(
    val name: String,
    val at: String,
    val target: String? = null,
    val detail: String? = null,
    val status: Int? = null,
    val ms: Long? = null,
)

@Serializable
internal class UsageBatch(val events: List<UsageEvent>)

/**
 * 앱에서만 알 수 있는 이용 기록(앱 시작·화면에 머문 시간·앱 오류)을 모아 우리 서버로만 보낸다.
 * 화면 열기·기능 사용은 서버가 SDUI 요청으로 스스로 남기므로 여기서 다루지 않는다.
 *
 * - 메모리에 쌓아 60초마다, 50개가 차면, 앞으로 올 때 최대 100개씩 보낸다. 로그인했을 때만([canSend]).
 * - 목록은 기기에 저장해(300개까지, 넘으면 오래된 것부터 버림) 꺼졌다 켜져도 다음에 보낸다.
 * - 어떤 실패도 앱에 영향을 주지 않는다: 호출은 예외를 던지지 않고 바로 돌아오며, 디스크·네트워크는 [scope]에서 쓴다.
 *   보내기에 실패하면 두었다 다시 보내고, 서버가 형식을 거절(400·422)하면 그 묶음은 버린다(같은 것을 계속 보내지 않게).
 * - 글자 칸은 서버가 받는 글자만 남긴다 — 입력한 글·오류 메시지는 넣지 않는다.
 */
class UsageTracker(
    private val send: suspend (List<UsageEvent>) -> Unit,
    private val scope: CoroutineScope,
    private val canSend: () -> Boolean = { true },
    private val settings: Settings = Settings(),
    private val now: () -> Long = { Clock.System.now().toEpochMilliseconds() },
) {
    private val queue = ArrayDeque(load())
    private val lock = Mutex()
    private val sending = Mutex()
    private var loop: Job? = null

    /** 지금 쌓여 있는 수(시험용). */
    val pending: Int get() = queue.size

    fun start() {
        if (loop != null) return
        loop = scope.launch {
            while (isActive) {
                delay(FLUSH_INTERVAL_MS)
                flush()
            }
        }
    }

    fun track(name: String, target: String? = null, detail: String? = null, status: Int? = null, ms: Long? = null) {
        runCatching {
            val event = event(name, target, detail, status, ms)
            scope.launch {
                val size = runCatching { lock.withLock { add(event) } }.getOrDefault(0)
                if (size >= SEND_SOON) flush()
            }
        }
    }

    /** 화면 하나에 머문 시간. 너무 길면(앱을 켜 둔 채 자리를 비움) 판단을 흐리므로 남기지 않는다. */
    fun screenTime(key: String, ms: Long) {
        if (ms in 0..MAX_STAY_MS) track("screen_time", target = key, ms = ms)
    }

    /** 서버 요청 실패. 연결 실패와 서버 오류만 — 4xx는 입력 검사 같은 정상 흐름이고 서버가 이미 남긴다. */
    fun apiError(where: String, error: ApiException) {
        when {
            error.status == 0 -> track("client_error", target = where, detail = "network")
            error.status >= 500 -> track("client_error", target = where, detail = "http", status = error.status)
        }
    }

    /** 앱이 꺼지기 직전(처리 안 된 예외). 코루틴을 기다리지 않고 바로 기기에 쓴다 — 다음 실행 때 보낸다. */
    fun recordCrash(error: Throwable) {
        runCatching {
            val saved = load() + event("client_error", null, "crash:${error::class.simpleName ?: "Throwable"}", null, null)
            settings.putString(KEY, MoonletJson.encodeToString(saved.takeLast(MAX_QUEUE)))
        }
    }

    suspend fun flush() {
        if (!runCatching(canSend).getOrDefault(false) || !sending.tryLock()) return
        try {
            val batch = lock.withLock { queue.take(MAX_BATCH) }
            if (batch.isEmpty()) return
            val done = try {
                send(batch)
                true
            } catch (e: CancellationException) {
                throw e
            } catch (e: ApiException) {
                e.status == 400 || e.status == 422
            } catch (e: Exception) {
                false
            }
            // 보내는 동안 뒤에 더 쌓였을 수 있으니 보낸 만큼만 앞에서 뺀다(보내기는 한 번에 하나라 앞은 그대로다).
            if (done) lock.withLock {
                repeat(batch.size) { queue.removeFirstOrNull() }
                save()
            }
        } finally {
            sending.unlock()
        }
    }

    private fun event(name: String, target: String?, detail: String?, status: Int?, ms: Long?) = UsageEvent(
        name = name,
        at = Instant.fromEpochMilliseconds(now()).toString(),
        target = target?.safe(),
        detail = detail?.safe(),
        status = status,
        ms = ms,
    )

    private fun add(event: UsageEvent): Int {
        queue.addLast(event)
        while (queue.size > MAX_QUEUE) queue.removeFirst()
        save()
        return queue.size
    }

    private fun save() = settings.putString(KEY, MoonletJson.encodeToString(queue.toList()))

    private fun load(): List<UsageEvent> = runCatching {
        settings.getStringOrNull(KEY)?.let { MoonletJson.decodeFromString<List<UsageEvent>>(it) }
    }.getOrNull().orEmpty()

    companion object {
        internal const val KEY = "moonlet.usage.queue"
        internal const val MAX_QUEUE = 300
        internal const val MAX_BATCH = 100
        internal const val SEND_SOON = 50
        internal const val FLUSH_INTERVAL_MS = 60_000L
        internal const val MAX_STAY_MS = 30 * 60_000L
        private const val SAFE_EXTRA = "._/:{}-"

        /** 서버가 받는 글자(`[A-Za-z0-9._/:{}-]`, 64자)만 남긴다. */
        internal fun String.safe(): String? =
            filter { (it in 'a'..'z') || (it in 'A'..'Z') || (it in '0'..'9') || it in SAFE_EXTRA }.take(64).ifEmpty { null }
    }
}
