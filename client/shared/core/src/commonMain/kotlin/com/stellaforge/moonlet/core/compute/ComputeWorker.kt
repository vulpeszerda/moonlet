package com.stellaforge.moonlet.core.compute

import com.russhwolf.settings.Settings
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.doubleOrNull
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.longOrNull
import kotlinx.serialization.json.put
import kotlin.concurrent.Volatile

/**
 * 범용 작업 프로토콜의 기기 쪽(집주인 지시 LEADER-1480, 서버 compute.py · 설계 docs/compute-jobs.md).
 * 서버가 내준 작업(job_offer)을 받아 [ComputeHost]로 돌리고 결과를 알린다. 명령줄·코드는 받지 않는다 — kind와 정한 params만.
 */
interface ComputeHost {
    val hostName: String

    /** 이 PC에서 지금 돌릴 수 있는 kind(도구가 있는 것만, 예: ffmpeg를 찾았으면 "ffmpeg"). */
    fun kinds(): Set<String>

    /** 마지막 키보드·마우스 입력 뒤 ms. 모르면 null — 사람이 쓰는지 모르면 맡지 않는다. */
    fun idleMs(): Long?

    /**
     * 키보드·마우스 입력이 없어도 사람이 쓰는 중인가 — 게임패드로 하는 게임, 보고 있는 영상(집주인 결정 UP-450: 게임 중에는 맡지 않음).
     * [working]이면 지금 우리 작업이 돌고 있다(그 작업이 쓰는 GPU를 게임으로 보지 않게).
     */
    suspend fun inUse(working: Boolean): Boolean = false

    /** 앱이 죽어 남은 임시 폴더까지 [tidy]로 지우는 호스트인가. 서버는 이것이 true인 기기에만 nsfw 작업을 준다(집주인 결정 UP-449 A). */
    val wipes: Boolean get() = false

    /** 지난 작업이 남긴 임시 폴더를 지운다(앱이 죽었거나, 파일이 잠겨 못 지운 것). 도는 작업의 폴더는 건드리지 않는다. 1초마다 불린다. */
    fun tidy() {}

    /** 작업 중에는 절전에 들지 않게. */
    fun keepAwake(on: Boolean) {}

    /**
     * 작업 하나를 처음부터 끝까지: 입력 받기(`GET baseUrl+input.url`, 헤더 X-Job-Token) → 실행 → 결과 올리기(`PUT`).
     * 임시 폴더는 끝나면(실패·취소여도) 지운다. 취소(코루틴 cancel)되면 도는 프로세스를 끝낸다.
     */
    suspend fun run(offer: JobOffer, baseUrl: String, onProgress: (Int) -> Unit): JobOutcome
}

class JobOffer(
    val id: String,
    val kind: String,
    val params: JsonObject,
    val inputUrl: String,
    val inputSize: Long,
    val inputSha256: String,
    val inputName: String,
    val outputUrl: String,
    val token: String,
    val leaseSeconds: Int,
) {
    companion object {
        fun parse(frame: JsonObject): JobOffer? = runCatching {
            val input = frame["input"]!!.jsonObject
            JobOffer(
                id = frame.str("id")!!, kind = frame.str("kind")!!, params = frame["params"]?.jsonObject ?: JsonObject(emptyMap()),
                inputUrl = input.str("url")!!, inputSize = input["size"]?.jsonPrimitive?.longOrNull ?: 0,
                inputSha256 = input.str("sha256").orEmpty(), inputName = input.str("name").orEmpty(),
                outputUrl = frame["output"]!!.jsonObject.str("url")!!, token = frame.str("token")!!,
                leaseSeconds = frame["lease_s"]?.jsonPrimitive?.intOrNull ?: 60,
            ).takeIf { it.inputUrl.startsWith("/api/compute/") && it.outputUrl.startsWith("/api/compute/") }
        }.getOrNull()
    }
}

sealed interface JobOutcome {
    class Done(val size: Long, val sha256: String) : JobOutcome
    class Failed(val code: String, val message: String) : JobOutcome
}

/** /UX가 화면(스위치·작업 중 표시)에 쓸 상태. 설계 9절. */
sealed interface ComputeStatus {
    /** "계산 나눠 주기" 꺼짐(기본). */
    data object Off : ComputeStatus
    /** 켜짐 — 사람이 PC를 쓰는 중이거나(입력이 [ComputeWorker.IDLE_BEFORE_WORK]보다 최근) 도구가 없어 맡지 않음. */
    data class Paused(val reason: String) : ComputeStatus
    /** 켜짐 — 작업을 기다림. */
    data object Waiting : ComputeStatus
    /** 작업 중. */
    data class Working(val jobId: String, val kind: String, val percent: Int) : ComputeStatus
}

class ComputeWorker(
    private val host: ComputeHost,
    private val sendText: suspend (String) -> Boolean,
    private val scope: CoroutineScope,
    private val baseUrl: () -> String,
    private val settings: Settings,
    /** 집주인 계정으로 로그인했을 때만 알린다(서버도 집주인 기기에만 맡긴다). */
    private val allowed: () -> Boolean = { true },
) {
    private val _status = MutableStateFlow<ComputeStatus>(if (settings.getBoolean(KEY, false)) ComputeStatus.Waiting else ComputeStatus.Off)
    val status: StateFlow<ComputeStatus> = _status.asStateFlow()

    val enabled: Boolean get() = settings.getBoolean(KEY, false)
    @Volatile private var paused = true
    @Volatile private var pauseReason = "확인 중"
    /** 서버에 마지막으로 알린 kind 목록. 아직 알린 적이 없으면 null. */
    @Volatile private var announced: Set<String>? = null
    @Volatile private var current: Running? = null
    private var watcher: Job? = null

    private class Running(val offer: JobOffer, val job: Job, var percent: Int = 0, var returning: String? = null)

    fun start() {
        if (watcher?.isActive == true) return
        watcher = scope.launch {
            while (isActive) {
                checkIdle()
                delay(CHECK_MS)
            }
        }
    }

    /** 사람이 스위치를 켜고 끈다(기본 꺼짐). 끄면 도는 작업은 돌려준다. */
    fun setEnabled(on: Boolean) {
        settings.putBoolean(KEY, on)
        if (!on) current?.let { stopCurrent(it, "disabled") }
        refreshStatus()
        scope.launch { hello() }
    }

    fun onConnected() {
        scope.launch { hello() }
    }

    fun onFrame(frame: JsonObject) {
        when (frame.str("type")) {
            "job_offer" -> onOffer(frame)
            "job_cancel" -> {
                val id = frame.str("id")
                current?.takeIf { it.offer.id == id }?.let { running ->
                    running.returning = CANCELLED
                    running.job.cancel()
                }
            }
        }
    }

    private suspend fun checkIdle() {
        host.tidy()  // 스위치가 꺼져 있어도 — 앱이 죽어 남은 파일은 켜자마자 지운다
        val idle = host.idleMs()
        val kinds = host.kinds()
        val working = current != null
        val (nowPaused, reason) = when {
            kinds.isEmpty() -> true to "도구 없음"
            idle == null -> true to "사용 여부를 모름"
            idle < (if (working) INPUT_MS else IDLE_BEFORE_WORK) -> true to "사람이 PC를 씀"
            host.inUse(working) -> true to "사람이 PC를 씀"
            else -> false to ""
        }
        if (nowPaused && current != null) current?.let { stopCurrent(it, "paused") }
        // 도구를 깔거나 지웠으면 쓰는 중이어도 바로 알린다 — 안 그러면 서버가 옛 목록으로 안다(#1172)
        val kindsChanged = announced.let { it != null && it != kinds }
        if (nowPaused != paused || kindsChanged) {
            paused = nowPaused
            pauseReason = reason
            refreshStatus()
            hello()
        }
    }

    private fun onOffer(frame: JsonObject) {
        val offer = JobOffer.parse(frame) ?: return
        val reason = when {
            !enabled || !allowed() -> "disabled"
            paused -> "paused"
            current != null -> "busy"
            offer.kind !in host.kinds() -> "unknown_kind"
            else -> null
        }
        if (reason != null) {
            scope.launch { send { put("type", "job_reject"); put("id", offer.id); put("reason", reason) } }
            return
        }
        val job = scope.launch(start = kotlinx.coroutines.CoroutineStart.LAZY) { work(offer) }
        current = Running(offer, job)
        refreshStatus()
        job.start()
    }

    private suspend fun work(offer: JobOffer) {
        val running = current ?: return
        send { put("type", "job_claim"); put("id", offer.id) }
        host.keepAwake(true)
        // heartbeat: 임대(lease_s)의 1/4마다 진행을 알린다 — 오래 걸리는 단계에서도 서버가 회수하지 않게
        val beat = scope.launch {
            while (isActive) {
                delay(offer.leaseSeconds * 1000L / 4)
                send { put("type", "job_progress"); put("id", offer.id); put("pct", running.percent) }
            }
        }
        try {
            val outcome = host.run(offer, baseUrl()) { pct ->
                running.percent = pct.coerceIn(0, 100)
                refreshStatus()
            }
            sendResult(offer.id, outcome)
        } catch (e: CancellationException) {
            val why = running.returning
            if (why != null && why != CANCELLED) {
                scope.launch { sendResult(offer.id, JobOutcome.Failed(why, RETURN_MESSAGES[why].orEmpty())) }
            }
            throw e
        } catch (e: Exception) {
            sendResult(offer.id, JobOutcome.Failed("failed", (e.message ?: e::class.simpleName.orEmpty()).take(200)))
        } finally {
            beat.cancel()
            host.keepAwake(false)
            if (current === running) current = null
            refreshStatus()
        }
    }

    private fun stopCurrent(running: Running, why: String) {
        if (running.returning == null) running.returning = why
        running.job.cancel()
    }

    private suspend fun sendResult(id: String, outcome: JobOutcome) = send {
        put("type", "job_result")
        put("id", id)
        when (outcome) {
            is JobOutcome.Done -> {
                put("ok", true)
                put("output", buildJsonObject { put("size", outcome.size); put("sha256", outcome.sha256) })
            }
            is JobOutcome.Failed -> {
                put("ok", false)
                put("error", buildJsonObject { put("code", outcome.code); put("message", outcome.message) })
            }
        }
    }

    private suspend fun hello() {
        if (!allowed()) return
        val kinds = host.kinds()
        announced = kinds
        send {
            put("type", "job_hello")
            put("version", VERSION)
            put("enabled", enabled)
            put("paused", paused)
            put("kinds", buildJsonArray { kinds.sorted().forEach { add(JsonPrimitive(it)) } })
            put("slots", 1)
            put("host", host.hostName)
            put("wipes", host.wipes)
        }
    }

    private fun refreshStatus() {
        val running = current
        _status.value = when {
            running != null -> ComputeStatus.Working(running.offer.id, running.offer.kind, running.percent)
            !enabled -> ComputeStatus.Off
            paused -> ComputeStatus.Paused(pauseReason)
            else -> ComputeStatus.Waiting
        }
    }

    private suspend fun send(build: kotlinx.serialization.json.JsonObjectBuilder.() -> Unit): Boolean =
        sendText(buildJsonObject(build).toString())

    companion object {
        const val VERSION = 1
        const val KEY = "compute.enabled"
        const val CHECK_MS = 1_000L
        /** 이만큼 입력이 없어야 작업을 맡는다. */
        const val IDLE_BEFORE_WORK = 5 * 60_000L
        /** 작업 중 입력이 이보다 최근이면 사람이 돌아온 것 — 바로 멈추고 돌려준다. */
        const val INPUT_MS = 2_000L
        private const val CANCELLED = "cancelled"
        private val RETURN_MESSAGES = mapOf("paused" to "사람이 PC를 써서 돌려줌", "disabled" to "계산 나눠 주기를 끔")
    }
}

private fun JsonObject.str(key: String): String? = this[key]?.jsonPrimitive?.contentOrNull

/** params에서 숫자 하나(없으면 null). 실행기가 preset 값을 읽을 때 쓴다. */
fun JsonObject.number(key: String): Double? = this[key]?.jsonPrimitive?.doubleOrNull
