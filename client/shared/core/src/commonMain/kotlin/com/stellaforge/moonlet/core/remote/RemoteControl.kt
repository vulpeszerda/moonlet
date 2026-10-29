@file:OptIn(ExperimentalTime::class)

package com.stellaforge.moonlet.core.remote

import com.russhwolf.settings.Settings
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.collectLatest
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import kotlinx.serialization.json.putJsonObject
import kotlin.math.floor
import kotlin.math.max
import kotlin.math.roundToInt
import kotlin.time.Clock
import kotlin.time.Duration
import kotlin.time.Duration.Companion.hours
import kotlin.time.Duration.Companion.milliseconds
import kotlin.time.ExperimentalTime
import kotlin.time.Instant

/*
 * 원격 조종(설계 AR-16): 맥미니의 AI가 서버(/ws)를 거쳐 이 기기의 화면을 찍고 마우스·키보드를 움직인다.
 * 허용은 이 기기에서만 켠다(서버·AI는 끄기만). 실제 캡처·입력은 플랫폼의 [RemoteControlHost](지금은 Windows 데스크톱만).
 * 좌표는 늘 기본 shot 이미지(긴 변 [RemoteCoordinates.MAX_SIDE]px)의 픽셀 — 화면 배율은 호스트가 맞춘다.
 */

/** 조종 좌표 기준 화면 크기와 실제 화면(논리 좌표·배율). */
data class RemoteScreen(val w: Int, val h: Int, val logicalW: Int, val logicalH: Int, val scale: Double, val monitors: Int)

data class RemoteRegion(val x: Int, val y: Int, val w: Int, val h: Int)

class RemoteShot(val format: String, val imageBase64: String, val w: Int, val h: Int, val region: RemoteRegion?)

/** 명령 실패. [code]는 서버·CLI가 그대로 보여 준다(bad_args·failed 등). */
class RemoteError(val code: String, message: String) : Exception(message)

/** 플랫폼이 구현하는 캡처·입력. 모든 좌표는 조종 좌표다. */
interface RemoteControlHost {
    val hostName: String
    fun screen(): RemoteScreen
    suspend fun shot(region: RemoteRegion?, cursor: Boolean): RemoteShot
    suspend fun move(x: Int, y: Int)
    suspend fun click(x: Int, y: Int, button: String, count: Int)
    suspend fun scroll(x: Int, y: Int, dy: Int)
    /** 글자를 넣고 넣은 글자 수를 돌려준다. */
    suspend fun type(text: String): Int
    /** [RemoteKeys.parse]가 고른 키 이름들을 순서대로 누르고 거꾸로 뗀다. */
    suspend fun key(keys: List<String>)
}

/** 조종 좌표(캡처 이미지 픽셀) ↔ 화면 논리 좌표. 배율 100~200%에서 같은 식 하나로 맞는다. */
object RemoteCoordinates {
    /** Claude가 이미지를 읽기 알맞은 긴 변. 더 크게 보내도 더 잘 보지 못한다. */
    const val MAX_SIDE = 1568

    /** 실제 픽셀 크기를 긴 변 [maxSide] 이하로 줄인 크기(키우지는 않는다). */
    fun fit(w: Int, h: Int, maxSide: Int = MAX_SIDE): Pair<Int, Int> {
        val longest = max(w, h)
        if (longest <= maxSide) return w to h
        val ratio = maxSide.toDouble() / longest
        return max(1, (w * ratio).roundToInt()) to max(1, (h * ratio).roundToInt())
    }

    /** 이미지 [imageW]×[imageH]의 픽셀 (x, y) → 모니터 영역(논리 좌표 [bx],[by],[bw],[bh]) 안의 점. 픽셀 가운데를 쓰고 영역 밖으로 안 나간다. */
    fun toLogical(x: Int, y: Int, imageW: Int, imageH: Int, bx: Int, by: Int, bw: Int, bh: Int): Pair<Int, Int> {
        val lx = bx + floor((x + 0.5) * bw / imageW).toInt()
        val ly = by + floor((y + 0.5) * bh / imageH).toInt()
        return lx.coerceIn(bx, bx + bw - 1) to ly.coerceIn(by, by + bh - 1)
    }

    /** 논리 좌표 → 조종 좌표(커서 표시용). */
    fun fromLogical(lx: Int, ly: Int, imageW: Int, imageH: Int, bx: Int, by: Int, bw: Int, bh: Int): Pair<Int, Int> =
        floor((lx - bx).toDouble() * imageW / bw).toInt() to floor((ly - by).toDouble() * imageH / bh).toInt()
}

/** key 명령의 조합 문자열("ctrl+shift+t", "win+r", "enter")을 키 이름 목록으로. 모르는 이름이면 [RemoteError]. */
object RemoteKeys {
    val NAMES: Set<String> = buildSet {
        addAll(listOf("ctrl", "alt", "shift", "win", "enter", "esc", "tab", "backspace", "delete", "home", "end",
            "pageup", "pagedown", "up", "down", "left", "right", "space", "hangul"))
        for (i in 1..12) add("f$i")
        for (c in 'a'..'z') add(c.toString())
        for (c in '0'..'9') add(c.toString())
    }
    private val ALIASES = mapOf("control" to "ctrl", "escape" to "esc", "return" to "enter", "del" to "delete",
        "windows" to "win", "cmd" to "win", "pgup" to "pageup", "pgdn" to "pagedown")

    fun parse(combo: String): List<String> {
        val keys = combo.lowercase().split('+').map { it.trim() }.map { ALIASES[it] ?: it }
        if (keys.isEmpty() || keys.any { it !in NAMES } || keys.toSet().size != keys.size) {
            throw RemoteError("bad_args", "모르는 키: $combo (가능: ${NAMES.sorted().joinToString(" ")})")
        }
        return keys
    }
}

/** 허용 상태. [untilMillis]가 null이면 끌 때까지. 마지막 명령은 '조종 중' 표시에 쓴다. */
data class RemoteStatus(
    val enabled: Boolean = false,
    val untilMillis: Long? = null,
    val lastOp: String? = null,
    val lastAtMillis: Long? = null,
)

/**
 * 서버의 rc 명령을 받아 [host]로 하나씩 실행하고 결과를 [send]로 돌려준다. 허용 상태는 이 기기 [settings]에만 둔다.
 * 기한이 지나면 스스로 끄고 rc_state를 보낸다. 명령은 웹소켓 받기 루프와 다른 코루틴에서 돌아 캡처 중에도 pong을 받는다.
 */
class RemoteControlAgent(
    private val host: RemoteControlHost,
    private val send: suspend (String) -> Boolean,
    private val scope: CoroutineScope,
    private val settings: Settings = Settings(),
    private val now: () -> Long = { Clock.System.now().toEpochMilliseconds() },
) {
    private val _status = MutableStateFlow(load())
    val status: StateFlow<RemoteStatus> = _status.asStateFlow()

    private val commands = Channel<JsonObject>(Channel.UNLIMITED)
    private var sentScreen: RemoteScreen? = null

    fun start() {
        scope.launch { for (command in commands) run(command) }
        // 기한이 되면 끈다(앱을 다시 켜도 저장된 기한까지만).
        scope.launch {
            status.collectLatest { s ->
                val until = s.untilMillis ?: return@collectLatest
                if (!s.enabled) return@collectLatest
                delay(max(0L, until - now()).milliseconds)
                disable()
            }
        }
    }

    /** 이 기기에서만 부른다. [duration]이 null이면 끌 때까지. */
    fun enable(duration: Duration? = DEFAULT_DURATION) {
        val until = duration?.let { now() + it.inWholeMilliseconds }
        settings.putBoolean(KEY_ENABLED, true)
        settings.putLong(KEY_UNTIL, until ?: FOREVER)
        _status.update { it.copy(enabled = true, untilMillis = until) }
        publishState()
    }

    fun disable() {
        settings.putBoolean(KEY_ENABLED, false)
        settings.remove(KEY_UNTIL)
        _status.update { it.copy(enabled = false, untilMillis = null) }
        publishState()
    }

    /** 웹소켓이 ready가 될 때마다 — 서버는 연결마다 상태를 새로 받는다. */
    fun onConnected() = publishState()

    /** 서버에서 온 rc·rc_off 프레임. */
    fun onFrame(frame: JsonObject) {
        when (frame["type"]?.jsonPrimitive?.contentOrNull) {
            "rc" -> commands.trySend(frame)
            "rc_off" -> disable()
        }
    }

    private fun isEnabled(): Boolean {
        val s = _status.value
        if (s.enabled && s.untilMillis != null && s.untilMillis <= now()) disable()
        return _status.value.enabled
    }

    private suspend fun run(frame: JsonObject) {
        val id = frame["id"]?.jsonPrimitive?.contentOrNull ?: return
        val op = frame["op"]?.jsonPrimitive?.contentOrNull.orEmpty()
        val args = runCatching { frame["args"]?.jsonObject }.getOrNull() ?: JsonObject(emptyMap())
        val result = try {
            if (!isEnabled()) throw RemoteError("disabled", "이 기기에서 원격 조종 허용이 꺼져 있습니다")
            _status.update { it.copy(lastOp = op, lastAtMillis = now()) }
            buildJsonObject {
                put("type", "rc_result")
                put("id", id)
                put("ok", true)
                put("data", execute(op, args))
            }
        } catch (e: CancellationException) {
            throw e
        } catch (e: Throwable) {
            val code = (e as? RemoteError)?.code ?: "failed"
            buildJsonObject {
                put("type", "rc_result")
                put("id", id)
                put("ok", false)
                putJsonObject("error") {
                    put("code", code)
                    put("message", e.message ?: e::class.simpleName ?: "실패")
                }
            }
        }
        send(result.toString())
        // 해상도·배율이 바뀌었으면 서버 목록의 화면 크기도 고친다.
        if (op == "shot" && runCatching { host.screen() }.getOrNull() != sentScreen) publishState()
    }

    private suspend fun execute(op: String, args: JsonObject): JsonElement = when (op) {
        "shot" -> {
            val region = args["region"]?.let { r ->
                val o = r.jsonObject
                RemoteRegion(o.int("x"), o.int("y"), o.int("w"), o.int("h"))
            }
            val shot = host.shot(region, args["cursor"]?.jsonPrimitive?.booleanOrNull == true)
            buildJsonObject {
                put("format", shot.format)
                put("image_b64", shot.imageBase64)
                put("w", shot.w)
                put("h", shot.h)
                shot.region?.let { putJsonObject("region") { put("x", it.x); put("y", it.y); put("w", it.w); put("h", it.h) } }
            }
        }
        "move" -> { host.move(args.int("x"), args.int("y")); EMPTY }
        "click" -> {
            val button = args["button"]?.jsonPrimitive?.contentOrNull ?: "left"
            if (button !in setOf("left", "right", "middle")) throw RemoteError("bad_args", "button: $button")
            host.click(args.int("x"), args.int("y"), button, args["count"]?.jsonPrimitive?.intOrNull ?: 1)
            EMPTY
        }
        "scroll" -> { host.scroll(args.int("x"), args.int("y"), args.int("dy")); EMPTY }
        "type" -> {
            val text = args["text"]?.jsonPrimitive?.contentOrNull
            if (text.isNullOrEmpty()) throw RemoteError("bad_args", "text가 필요합니다")
            buildJsonObject { put("chars", host.type(text)) }
        }
        "key" -> { host.key(RemoteKeys.parse(args["combo"]?.jsonPrimitive?.contentOrNull.orEmpty())); EMPTY }
        else -> throw RemoteError("bad_op", "모르는 명령: $op")
    }

    private fun publishState() {
        val s = _status.value
        val screen = runCatching { host.screen() }.getOrNull()
        sentScreen = screen
        val frame = buildJsonObject {
            put("type", "rc_state")
            put("enabled", s.enabled)
            put("until", s.untilMillis?.let { JsonPrimitive(Instant.fromEpochMilliseconds(it).toString()) } ?: JsonNull)
            put("host", host.hostName)
            if (screen != null) {
                putJsonObject("screen") {
                    put("w", screen.w)
                    put("h", screen.h)
                    put("logical_w", screen.logicalW)
                    put("logical_h", screen.logicalH)
                    put("scale", screen.scale)
                }
                put("monitors", screen.monitors)
            }
            put("rc_version", 1)
        }
        scope.launch { send(frame.toString()) }
    }

    private fun load(): RemoteStatus {
        if (!settings.getBoolean(KEY_ENABLED, false)) return RemoteStatus()
        val until = settings.getLong(KEY_UNTIL, FOREVER).takeIf { it != FOREVER }
        if (until != null && until <= now()) return RemoteStatus()
        return RemoteStatus(enabled = true, untilMillis = until)
    }

    private fun JsonObject.int(key: String): Int =
        this[key]?.jsonPrimitive?.intOrNull ?: throw RemoteError("bad_args", "${key}는 정수여야 합니다")

    companion object {
        val DEFAULT_DURATION = 8.hours
        private val EMPTY = JsonObject(emptyMap())
        private const val KEY_ENABLED = "moonlet.rc.enabled"
        private const val KEY_UNTIL = "moonlet.rc.until"
        private const val FOREVER = -1L
    }
}
