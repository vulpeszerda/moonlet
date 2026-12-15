@file:OptIn(ExperimentalTime::class, ExperimentalEncodingApi::class)

package com.stellaforge.moonlet.core.remote

import com.russhwolf.settings.Settings
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.add
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.longOrNull
import kotlinx.serialization.json.put
import kotlinx.serialization.json.putJsonArray
import kotlinx.serialization.json.putJsonObject
import kotlin.io.encoding.Base64
import kotlin.io.encoding.ExperimentalEncodingApi
import kotlin.math.floor
import kotlin.math.max
import kotlin.math.roundToInt
import kotlin.time.Clock
import kotlin.time.ExperimentalTime

/*
 * 원격 조종(설계 AR-16): 맥미니의 AI가 서버(/ws)를 거쳐 이 기기의 화면을 찍고 마우스·키보드를 움직인다.
 * 허용은 이 기기에서만 켜고 끌 때까지 유지된다(기한 없음, 사람 결정 UP-67). 서버·AI는 끄기만. 실제 캡처·입력은 플랫폼의 [RemoteControlHost](지금은 Windows 데스크톱만).
 * 좌표는 늘 기본 shot 이미지(긴 변 [RemoteCoordinates.MAX_SIDE]px)의 픽셀 — 화면 배율은 호스트가 맞춘다.
 */

/** 조종 좌표 기준 화면 크기와 실제 화면(논리 좌표·배율). */
data class RemoteScreen(val w: Int, val h: Int, val logicalW: Int, val logicalH: Int, val scale: Double, val monitors: Int)

data class RemoteRegion(val x: Int, val y: Int, val w: Int, val h: Int)

class RemoteShot(val format: String, val imageBase64: String, val w: Int, val h: Int, val region: RemoteRegion?)

/** 명령 실패. [code]는 서버·CLI가 그대로 보여 준다(bad_args·failed 등). */
class RemoteError(val code: String, message: String) : Exception(message)

/** 화면의 창 하나. [id]는 OS 창 핸들, [rect]는 조종 좌표(최소화면 null — 주 모니터 밖이면 범위를 벗어난 값). */
data class RemoteWindow(
    val id: Long,
    val title: String,
    val exe: String?,
    val minimized: Boolean,
    val rect: RemoteRegion?,
    val foreground: Boolean,
)

/** 지금 상태. 못 구한 값은 null(예: OS 기능을 못 부름). [idleMs]는 사람·조종 가리지 않고 마지막 입력 뒤 시간. */
data class RemoteInfo(
    val cursorX: Int?,
    val cursorY: Int?,
    val idleMs: Long?,
    val foreground: RemoteWindow?,
    /** 잠금 화면·UAC 확인 창처럼 앱이 못 만지는 보안 화면이 떠 있나. */
    val secureDesktop: Boolean?,
)

/** PowerShell 실행 결과. [exitCode]는 시간 초과로 끝냈으면 null. 출력은 앞 [RemoteControlAgent.PS_OUTPUT_MAX]자까지만. */
data class RemoteShellResult(
    val exitCode: Int?,
    val stdout: String,
    val stderr: String,
    val timedOut: Boolean,
    val truncated: Boolean,
)

/** 플랫폼이 구현하는 캡처·입력. 모든 좌표는 조종 좌표다. */
interface RemoteControlHost {
    val hostName: String
    fun screen(): RemoteScreen
    suspend fun shot(region: RemoteRegion?, cursor: Boolean): RemoteShot
    suspend fun move(x: Int, y: Int)
    /** [mods](ctrl·shift·alt·win)를 누른 채 [count]번(1~3) 누른다. */
    suspend fun click(x: Int, y: Int, button: String, count: Int, mods: List<String>)
    /** (x, y)에서 누르고 (x2, y2)까지 끌어 놓는다. */
    suspend fun drag(x: Int, y: Int, x2: Int, y2: Int, button: String)
    /** [dy] 세로(+아래), [dx] 가로(+오른쪽) 칸 수. */
    suspend fun scroll(x: Int, y: Int, dy: Int, dx: Int)
    /** 글자를 넣고 넣은 글자 수를 돌려준다. */
    suspend fun type(text: String): Int
    /** [RemoteKeys.parse]가 고른 키 이름들을 순서대로 누르고 [holdMs] 동안 있다가 거꾸로 뗀다. */
    suspend fun key(keys: List<String>, holdMs: Int)
    suspend fun info(): RemoteInfo
    /** 보이는 최상위 창들(맨 앞 것부터). */
    suspend fun windows(): List<RemoteWindow>
    /** 창을 앞으로(최소화면 되살림). 앞으로 왔으면 true. */
    suspend fun focus(id: Long): Boolean
    /** Ctrl+C로 지금 선택한 것을 복사해 글자를 돌려준다. 원래 클립보드는 되돌린다 — 사람이 전에 복사한 것은 읽지 않는다. */
    suspend fun copy(): String
    /**
     * [command]를 PowerShell로 돌린다(사람 결정 UP-94). [timeoutMs]가 지나면 끝내고(자식 프로세스까지) timedOut.
     * 표준 출력·오류는 각각 앞 [maxChars]자까지만 돌려준다.
     */
    suspend fun powershell(command: String, timeoutMs: Long, maxChars: Int): RemoteShellResult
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
    /** 문장 부호 키(미국 배열 자리 이름). '+'는 조합 구분자라 이름으로 쓴다. */
    val PUNCTUATION = listOf("minus", "equals", "comma", "period", "slash", "semicolon", "quote",
        "bracketleft", "bracketright", "backslash", "backquote")
    /** 소리·재생 키 — AWT Robot에 없어 플랫폼이 OS 기능으로 누른다. */
    val MEDIA = listOf("volumeup", "volumedown", "volumemute", "playpause", "nexttrack", "prevtrack")
    val NAMES: Set<String> = buildSet {
        addAll(listOf("ctrl", "alt", "shift", "win", "enter", "esc", "tab", "backspace", "delete", "home", "end",
            "pageup", "pagedown", "up", "down", "left", "right", "space", "hangul"))
        addAll(listOf("insert", "printscreen", "capslock", "numlock", "scrolllock", "pause", "menu", "hanja"))
        addAll(PUNCTUATION)
        addAll(MEDIA)
        for (i in 1..24) add("f$i")
        for (c in 'a'..'z') add(c.toString())
        for (c in '0'..'9') add(c.toString())
    }
    private val ALIASES = mapOf("control" to "ctrl", "escape" to "esc", "return" to "enter", "del" to "delete",
        "windows" to "win", "cmd" to "win", "pgup" to "pageup", "pgdn" to "pagedown", "ins" to "insert", "prtsc" to "printscreen",
        "-" to "minus", "=" to "equals", "," to "comma", "." to "period", "/" to "slash", ";" to "semicolon", "'" to "quote",
        "[" to "bracketleft", "]" to "bracketright", "\\" to "backslash", "`" to "backquote")

    fun parse(combo: String): List<String> {
        val keys = combo.lowercase().split('+').map { it.trim() }.map { ALIASES[it] ?: it }
        if (keys.isEmpty() || keys.any { it !in NAMES } || keys.toSet().size != keys.size) {
            throw RemoteError("bad_args", "모르는 키: $combo (가능: ${NAMES.sorted().joinToString(" ")})")
        }
        return keys
    }
}

/** 허용 상태. 마지막 명령은 '조종 중' 표시에 쓴다. */
data class RemoteStatus(
    val enabled: Boolean = false,
    val lastOp: String? = null,
    val lastAtMillis: Long? = null,
)

/**
 * 서버의 rc 명령을 받아 [host]로 하나씩 실행하고 결과를 [send]로 돌려준다. 허용 상태는 이 기기 [settings]에만 둔다.
 * 앱을 다시 켜도 허용은 남는다. 명령은 웹소켓 받기 루프와 다른 코루틴에서 돌아 캡처 중에도 pong을 받는다.
 */
class RemoteControlAgent(
    /** 화면 조종(Windows만). macOS 데스크톱은 null — 파일 명령만 한다(AR-51 3-2). */
    private val host: RemoteControlHost?,
    private val send: suspend (String) -> Boolean,
    private val scope: CoroutineScope,
    private val settings: Settings = Settings(),
    /** 파일 탐색기 명령(fs_*, 데스크톱 맥·Windows). 없으면 null. */
    private val files: RemoteFilesHost? = null,
    private val transfers: RemoteTransfers? = null,
    private val now: () -> Long = { Clock.System.now().toEpochMilliseconds() },
) {
    init {
        require(host != null || files != null) { "화면 조종이나 파일 명령 중 하나는 있어야 합니다" }
    }

    /** 이 기기가 아는 명령(rc_state ops) — 가진 것만 알린다. */
    val ops: List<String> = (if (host != null) OPS else emptyList()) + (if (files != null) FS_OPS else emptyList())

    /** 화면 조종 없이 파일만 다루는 기기(macOS). 창 메뉴 문구가 "(파일만)"이 된다. */
    val filesOnly: Boolean get() = host == null

    private val _status = MutableStateFlow(load())
    val status: StateFlow<RemoteStatus> = _status.asStateFlow()

    private val commands = Channel<JsonObject>(Channel.UNLIMITED)
    private var sentScreen: RemoteScreen? = null
    private var lastInputAt: Long? = null

    fun start() {
        scope.launch { for (command in commands) run(command) }
    }

    /** 이 기기에서만 부른다. 끌 때까지 유지된다. */
    fun enable() {
        settings.putBoolean(KEY_ENABLED, true)
        settings.remove(KEY_UNTIL)
        _status.update { it.copy(enabled = true) }
        publishState()
    }

    fun disable() {
        settings.putBoolean(KEY_ENABLED, false)
        settings.remove(KEY_UNTIL)
        _status.update { it.copy(enabled = false) }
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

    private suspend fun run(frame: JsonObject) {
        val id = frame["id"]?.jsonPrimitive?.contentOrNull ?: return
        val op = frame["op"]?.jsonPrimitive?.contentOrNull.orEmpty()
        val args = runCatching { frame["args"]?.jsonObject }.getOrNull() ?: JsonObject(emptyMap())
        val result = try {
            if (!_status.value.enabled) throw RemoteError("disabled", "이 기기에서 원격 조종 허용이 꺼져 있습니다")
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
        if (op == "shot" && runCatching { host?.screen() }.getOrNull() != sentScreen) publishState()
    }

    private suspend fun execute(op: String, args: JsonObject): JsonElement {
        if (op in FS_OPS) {
            val files = files ?: throw RemoteError("bad_op", "모르는 명령: $op")
            return executeFiles(files, op, args)
        }
        val host = host ?: throw RemoteError("bad_op", "이 기기는 화면 조종을 하지 않습니다: $op")
        return executeScreen(host, op, args)
    }

    /** 파일 명령(AR-51 3-1). fs_send·fs_recv는 시작만 알리고 바로 돌려준다 — 전송은 [transfers]가 뒤에서. */
    private suspend fun executeFiles(files: RemoteFilesHost, op: String, args: JsonObject): JsonElement = when (op) {
        "fs_roots" -> {
            val r = files.roots()
            buildJsonObject {
                put("home", r.home)
                putJsonArray("roots") { r.roots.forEach { (name, path) -> add(buildJsonObject { put("name", name); put("path", path) }) } }
                put("sep", r.sep)
                put("os", r.os)
            }
        }
        "fs_list" -> {
            val l = files.list(args.str("path"), (args["max"]?.jsonPrimitive?.intOrNull ?: 5000).coerceIn(1, 5000))
            buildJsonObject {
                put("path", l.path)
                put("parent", l.parent)
                putJsonArray("entries") { l.entries.forEach { add(it.toJson()) } }
                put("total", l.total)
                put("truncated", l.truncated)
            }
        }
        "fs_stat" -> files.stat(args.str("path")).toJson()
        "fs_preview" -> when (args["kind"]?.jsonPrimitive?.contentOrNull) {
            "thumb" -> {
                val jpeg = files.thumb(args.str("path"), (args["max_side"]?.jsonPrimitive?.intOrNull ?: 320).coerceIn(16, 1024))
                buildJsonObject { put("jpeg_b64", Base64.encode(jpeg)) }
            }
            // PDF 쪽 보기(LEADER-1361 6번) — 서버가 쪽마다 부른다
            "page" -> {
                val (jpeg, pages) = files.pdfPage(args.str("path"), (args["n"]?.jsonPrimitive?.intOrNull ?: 1).coerceAtLeast(1),
                    (args["max_side"]?.jsonPrimitive?.intOrNull ?: 1600).coerceIn(16, 1600))
                buildJsonObject {
                    put("jpeg_b64", Base64.encode(jpeg))
                    put("pages", pages)
                }
            }
            "pages" -> buildJsonObject { put("pages", files.pdfPages(args.str("path"))) }
            else -> {
                val (bytes, size) = files.readText(args.str("path"), (args["max_bytes"]?.jsonPrimitive?.intOrNull ?: 65536).coerceIn(1, 65536))
                buildJsonObject {
                    put("text_b64", Base64.encode(bytes))
                    put("bytes", size)
                    put("truncated", size > bytes.size)
                }
            }
        }
        "fs_search" -> {
            val r = searchNames(files, args.str("q"), (args["max"]?.jsonPrimitive?.intOrNull ?: SEARCH_MAX).coerceIn(1, 200),
                (args["timeout_ms"]?.jsonPrimitive?.longOrNull ?: SEARCH_TIMEOUT_MS).coerceIn(1_000, 12_000))
            buildJsonObject {
                putJsonArray("entries") { r.entries.forEach { add(it.toJson()) } }
                put("truncated", r.truncated)
                put("timed_out", r.timedOut)
            }
        }
        // 저장 공간 분석(파일 메뉴 개선 10번) — 서버 files_storage.py와 같은 규칙
        "fs_usage" -> files.usage().let { u -> buildJsonObject { put("total", u.total); put("used", u.used); put("free", u.free) } }
        "fs_scan" -> scanStorage(files, args["path"]?.jsonPrimitive?.contentOrNull, args.str("kind"),
            (args["timeout_ms"]?.jsonPrimitive?.longOrNull ?: SCAN_TIMEOUT_MS).coerceIn(1_000, SCAN_TIMEOUT_MS)).toJson()
        "fs_mkdir" -> files.mkdir(args.str("path")).toJson()
        "fs_rename" -> files.rename(args.str("path"), args.str("name")).toJson()
        "fs_move" -> files.move(args.str("path"), args.str("to_dir")).toJson()
        // 바이트 범위 읽기 — 파일 노바가 이 PC 파일·zip 속을 읽는다(LEADER-1360). 해석(zip·PDF)은 서버가 한다
        "fs_read" -> {
            val offset = args["offset"]?.jsonPrimitive?.longOrNull?.takeIf { it >= 0 } ?: throw RemoteError("bad_args", "offset이 필요합니다")
            val length = (args["length"]?.jsonPrimitive?.intOrNull ?: 0).takeIf { it in 1..FS_READ_MAX } ?: throw RemoteError("bad_args", "length가 필요합니다")
            buildJsonObject { put("data_b64", Base64.encode(files.read(args.str("path"), offset, length))) }
        }
        "fs_trash" -> {
            val paths = runCatching { args["paths"]!!.jsonArray.map { it.jsonPrimitive.content } }.getOrNull()
                ?: throw RemoteError("bad_args", "paths가 필요합니다")
            val done = mutableListOf<String>()
            val items = mutableListOf<JsonObject>()
            val failed = mutableListOf<JsonObject>()
            for (p in paths) {
                try {
                    val moved = files.trashTo(p)
                    done += p
                    // 휴지통 안 자리 — 서버가 휴지통 목록에 남겨 되살리기(fs_restore)에 쓴다(LEADER-1361 9번)
                    items += buildJsonObject { put("path", p); put("trash_path", moved) }
                } catch (e: CancellationException) {
                    throw e
                } catch (e: Throwable) {
                    failed += buildJsonObject {
                        put("path", p)
                        put("code", (e as? RemoteError)?.code ?: "failed")
                        put("message", e.message ?: "실패")
                    }
                }
            }
            buildJsonObject {
                putJsonArray("done") { done.forEach { add(it) } }
                putJsonArray("items") { items.forEach { add(it) } }
                putJsonArray("failed") { failed.forEach { add(it) } }
            }
        }
        "fs_restore" -> files.restore(args.str("trash_path"), args.str("path")).toJson()
        "fs_send" -> {
            val path = args.str("path")
            val entry = files.stat(path)
            if (entry.kind == "dir" || entry.linkKind == "dir") throw RemoteError("is_dir", "폴더는 받을 수 없어요")
            if (!entry.readable) throw RemoteError("permission", "이 파일을 읽을 권한이 없어요")
            val transfers = transfers ?: throw RemoteError("failed", "전송을 할 수 없는 앱입니다")
            transfers.send(args.str("xfer"), args.str("token"), path, entry.size)
            buildJsonObject { put("size", entry.size); put("name", entry.name) }
        }
        "fs_recv" -> {
            val transfers = transfers ?: throw RemoteError("failed", "전송을 할 수 없는 앱입니다")
            val size = args["size"]?.jsonPrimitive?.longOrNull ?: throw RemoteError("bad_args", "size가 필요합니다")
            transfers.recv(args.str("xfer"), args.str("token"), args.str("url"), args.str("path"), size,
                args["on_conflict"]?.jsonPrimitive?.contentOrNull ?: "fail")
            EMPTY
        }
        else -> throw RemoteError("bad_op", "모르는 명령: $op")
    }

    private fun JsonObject.str(key: String): String =
        this[key]?.jsonPrimitive?.contentOrNull?.takeIf { it.isNotEmpty() } ?: throw RemoteError("bad_args", "${key}가 필요합니다")

    private suspend fun executeScreen(host: RemoteControlHost, op: String, args: JsonObject): JsonElement = when (op) {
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
            val mods = runCatching { args["mods"]?.jsonArray?.map { it.jsonPrimitive.content } }.getOrNull().orEmpty()
            if (mods.any { it !in MODS }) throw RemoteError("bad_args", "mods: $mods")
            host.click(args.int("x"), args.int("y"), args.button(), (args["count"]?.jsonPrimitive?.intOrNull ?: 1).coerceIn(1, 3), mods)
            EMPTY
        }
        "drag" -> { host.drag(args.int("x"), args.int("y"), args.int("x2"), args.int("y2"), args.button()); EMPTY }
        "scroll" -> {
            host.scroll(args.int("x"), args.int("y"), args["dy"]?.jsonPrimitive?.intOrNull ?: 0, args["dx"]?.jsonPrimitive?.intOrNull ?: 0)
            EMPTY
        }
        "type" -> {
            val text = args["text"]?.jsonPrimitive?.contentOrNull
            if (text.isNullOrEmpty()) throw RemoteError("bad_args", "text가 필요합니다")
            buildJsonObject { put("chars", host.type(text)) }
        }
        "key" -> {
            val keys = RemoteKeys.parse(args["combo"]?.jsonPrimitive?.contentOrNull.orEmpty())
            host.key(keys, (args["hold_ms"]?.jsonPrimitive?.intOrNull ?: 0).coerceIn(0, 5000))
            EMPTY
        }
        "info" -> {
            val info = host.info()
            buildJsonObject {
                if (info.cursorX != null && info.cursorY != null) putJsonObject("cursor") { put("x", info.cursorX); put("y", info.cursorY) }
                info.idleMs?.let { put("idle_ms", it) }
                // 마지막 조종 입력 뒤 시간. idle_ms가 이보다 눈에 띄게 짧으면 그 사이에 사람이 만졌다.
                lastInputAt?.let { put("since_rc_input_ms", now() - it) }
                info.secureDesktop?.let { put("secure_desktop", it) }
                info.foreground?.let { put("foreground", it.toJson()) }
            }
        }
        "windows" -> {
            val windows = host.windows()
            buildJsonObject { putJsonArray("windows") { windows.forEach { add(it.toJson()) } } }
        }
        "focus" -> {
            val id = args["id"]?.jsonPrimitive?.longOrNull ?: throw RemoteError("bad_args", "id는 정수여야 합니다")
            buildJsonObject { put("foreground", host.focus(id)) }
        }
        "copy" -> {
            val text = host.copy()
            buildJsonObject {
                put("text", text.take(COPY_MAX))
                put("chars", text.length)
                if (text.length > COPY_MAX) put("truncated", true)
            }
        }
        "powershell" -> {
            val command = args["command"]?.jsonPrimitive?.contentOrNull
            if (command.isNullOrBlank()) throw RemoteError("bad_args", "command가 필요합니다")
            val timeoutS = (args["timeout_s"]?.jsonPrimitive?.intOrNull ?: PS_TIMEOUT_DEFAULT_S).coerceIn(1, PS_TIMEOUT_MAX_S)
            val r = host.powershell(command, timeoutS * 1000L, PS_OUTPUT_MAX)
            buildJsonObject {
                put("exit_code", r.exitCode)
                put("stdout", r.stdout)
                put("stderr", r.stderr)
                put("timed_out", r.timedOut)
                if (r.truncated) put("truncated", true)
            }
        }
        else -> throw RemoteError("bad_op", "모르는 명령: $op")
    }.also { if (op in INPUT_OPS) lastInputAt = now() }

    private fun RemoteWindow.toJson() = buildJsonObject {
        put("id", id)
        put("title", title)
        exe?.let { put("exe", it) }
        put("minimized", minimized)
        put("foreground", foreground)
        rect?.let { putJsonObject("rect") { put("x", it.x); put("y", it.y); put("w", it.w); put("h", it.h) } }
    }

    private fun JsonObject.button(): String {
        val button = this["button"]?.jsonPrimitive?.contentOrNull ?: "left"
        if (button !in setOf("left", "right", "middle")) throw RemoteError("bad_args", "button: $button")
        return button
    }

    private fun publishState() {
        val s = _status.value
        val screen = runCatching { host?.screen() }.getOrNull()
        sentScreen = screen
        val frame = buildJsonObject {
            put("type", "rc_state")
            put("enabled", s.enabled)
            put("host", host?.hostName ?: files?.hostName.orEmpty())
            files?.let { put("os", it.os) }
            // 깨우기 정보(LEADER-1361 2번): 꺼진 뒤 맥미니가 이 PC를 네트워크로 켤 때 쓴다
            runCatching { files?.network() }.getOrNull()?.let { (mac, ip) -> put("mac", mac); put("ip", ip) }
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
            // 4: 파일 명령(fs_*, AR-51). 파일이 없는 앱(화면만)은 3 그대로.
            put("rc_version", if (files != null) 4 else 3)
            putJsonArray("ops") { ops.forEach { add(it) } }
        }
        scope.launch { send(frame.toString()) }
    }

    private fun load(): RemoteStatus {
        if (!settings.getBoolean(KEY_ENABLED, false)) return RemoteStatus()
        // 1.0.9에서 기한을 두고 켠 뒤 앱이 꺼진 채 기한이 지났으면 꺼진 것으로 본다(앱이 떠 있었다면 그때 꺼졌다).
        val legacyUntil = settings.getLong(KEY_UNTIL, FOREVER)
        settings.remove(KEY_UNTIL)
        if (legacyUntil != FOREVER && legacyUntil <= now()) {
            settings.putBoolean(KEY_ENABLED, false)
            return RemoteStatus()
        }
        return RemoteStatus(enabled = true)
    }

    private fun JsonObject.int(key: String): Int =
        this[key]?.jsonPrimitive?.intOrNull ?: throw RemoteError("bad_args", "${key}는 정수여야 합니다")

    companion object {
        /** 이 앱이 아는 명령. rc_state로 서버에 알린다 — 서버는 모르는 명령을 보내지 않고 "앱 업데이트 필요"로 돌려준다. */
        val OPS = listOf("shot", "move", "click", "drag", "scroll", "type", "key", "info", "windows", "focus", "copy", "powershell")
        /** 파일 탐색기 명령(rc_version 4). 서버는 파일 화면·파일 노바만 이것을 보낸다(AI 창구에는 없다).
         *  fs_search = 모든 기기에서 찾기(UX-434 4번). fs_move는 파일 노바 쓰기(LEADER-1361)부터. fs_read는 파일 노바 읽기(LEADER-1360)부터.
         *  fs_usage·fs_scan = 저장 공간 분석(개선 10번).
         *  fs_restore는 휴지통에서 되살리기(LEADER-1361 9번)부터 — 이 앱의 fs_trash는 items(휴지통 안 경로)도 돌려준다. */
        val FS_OPS = listOf("fs_roots", "fs_list", "fs_stat", "fs_preview", "fs_mkdir", "fs_rename", "fs_trash", "fs_send", "fs_recv", "fs_search", "fs_move",
            "fs_read", "fs_usage", "fs_scan", "fs_restore")
        /** fs_read 한 번의 최대 바이트(서버 rc.FS_READ_MAX와 같다). */
        const val FS_READ_MAX = 1024 * 1024
        private val INPUT_OPS = setOf("move", "click", "drag", "scroll", "type", "key", "focus", "copy")
        private val MODS = setOf("ctrl", "shift", "alt", "win")
        const val COPY_MAX = 20_000
        /** powershell 표준 출력·오류 각각의 상한(글자). 서버 결과 한도 4MB 아래. */
        const val PS_OUTPUT_MAX = 100_000
        private const val PS_TIMEOUT_DEFAULT_S = 60
        private const val PS_TIMEOUT_MAX_S = 600
        private val EMPTY = JsonObject(emptyMap())
        private const val KEY_ENABLED = "moonlet.rc.enabled"
        /** 1.0.9가 저장하던 기한. 이제는 지난 기한을 읽고 지우기만 한다. */
        private const val KEY_UNTIL = "moonlet.rc.until"
        private const val FOREVER = -1L
    }
}
