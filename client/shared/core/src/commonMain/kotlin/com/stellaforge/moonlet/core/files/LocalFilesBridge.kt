package com.stellaforge.moonlet.core.files

import com.stellaforge.moonlet.core.remote.RemoteControlAgent
import com.stellaforge.moonlet.core.remote.RemoteError
import com.stellaforge.moonlet.core.remote.RemoteFilesHost
import com.stellaforge.moonlet.core.remote.toJson
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.add
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.longOrNull
import kotlinx.serialization.json.put
import kotlinx.serialization.json.putJsonArray
import kotlinx.serialization.json.putJsonObject
import kotlin.io.encoding.Base64
import kotlin.io.encoding.ExperimentalEncodingApi

/**
 * 파일 노바가 이 휴대폰·이 PC 파일을 읽는 길(집주인 지시 LEADER-1360, 설계 UX-433 3절) — 서버 `files_bridge.py`와 짝.
 *
 * 서버는 `local` 파일을 직접 못 읽는다. 그래서 그 노바 대화를 **열어 둔 기기**가 읽어 넘긴다.
 * - 대화 화면이 열리고 닫힐 때 [opened]·[closed]로 대화 번호를 알린다(`files_open`, 연결마다 [onConnected]로 다시).
 * - 서버가 `files_req`(roots·stat·list·read·thumb)를 보내면 [local]로 읽어 `files_result`로 답한다.
 *   쓰기는 mkdir·rename·move뿐 — 서버가 집주인이 확인한 주간 정리안의 이 휴대폰 줄일 때만 보낸다(DV-14463). 지우기·휴지통은 없다.
 * - 집주인으로 로그인했을 때만([enabled]). 이 기기 파일이 없는 플랫폼(iOS·웹)은 [local]이 null — 알리지도 않는다.
 * Android는 파일 화면이 이미 받는 "모든 파일 접근" 허용으로 읽는다(새 권한 없음). 허용 전이면 읽기 실패가 노바에게 그대로 간다.
 */
@OptIn(ExperimentalEncodingApi::class)
class LocalFilesBridge(
    private val local: RemoteFilesHost?,
    private val sendText: suspend (String) -> Boolean,
    private val scope: CoroutineScope,
    private val enabled: () -> Boolean,
) {
    /** 열린 대화 번호 → 그 대화를 그린 화면 수(넓은 창에서 같은 대화가 두 번 열려도 하나를 닫을 때 안 지운다). */
    private val open = MutableStateFlow<Map<Int, Int>>(emptyMap())
    private val announcing = Mutex()

    /** 지금 열린 대화 번호(시험·화면 확인용). */
    val sessions: Set<Int> get() = open.value.keys

    fun opened(sid: Int) {
        open.update { it + (sid to (it[sid] ?: 0) + 1) }
        announce()
    }

    fun closed(sid: Int) {
        open.update { m -> ((m[sid] ?: 0) - 1).let { n -> if (n <= 0) m - sid else m + (sid to n) } }
        announce()
    }

    /** 웹소켓이 (다시) 붙었다 — 서버는 연결마다 열린 대화를 새로 안다. */
    fun onConnected() = announce()

    private fun announce() {
        if (local == null || !enabled()) return
        scope.launch {
            // 잠금 안에서 그때의 값을 읽어 보낸다 — 열고 닫기가 겹쳐도 마지막에 보낸 것이 지금 상태다
            announcing.withLock {
                sendText(buildJsonObject {
                    put("type", "files_open")
                    putJsonArray("sessions") { open.value.keys.sorted().forEach { add(it) } }
                }.toString())
            }
        }
    }

    /** 서버의 `files_req` 하나. 받기 루프를 막지 않게 바로 돌아온다. */
    fun onRequest(frame: JsonObject) {
        val id = frame["id"]?.jsonPrimitive?.contentOrNull ?: return
        val op = frame["op"]?.jsonPrimitive?.contentOrNull.orEmpty()
        val args = runCatching { frame["args"]?.jsonObject }.getOrNull() ?: JsonObject(emptyMap())
        scope.launch {
            val reply = try {
                val host = local?.takeIf { enabled() } ?: throw RemoteError("unsupported", "이 기기는 파일을 읽어 줄 수 없어요")
                val data = handle(host, op, args)
                result(id, true) { put("data", data) }
            } catch (e: CancellationException) {
                throw e
            } catch (e: RemoteError) {
                failure(id, e.code, e.message ?: "읽다 실패했어요")
            } catch (e: Throwable) {
                failure(id, "failed", e.message ?: "읽다 실패했어요")
            }
            sendText(reply.toString())
        }
    }

    private suspend fun handle(host: RemoteFilesHost, op: String, args: JsonObject): JsonElement = when (op) {
        "roots" -> host.roots().let { r ->
            buildJsonObject {
                put("home", r.home)
                putJsonArray("roots") { r.roots.forEach { (name, path) -> add(buildJsonObject { put("name", name); put("path", path) }) } }
                put("sep", r.sep)
                put("os", r.os)
            }
        }
        "stat" -> host.stat(args.str("path")).toJson()
        "list" -> host.list(args.str("path"), LIST_MAX).let { l ->
            buildJsonObject {
                put("path", l.path)
                put("parent", l.parent)
                putJsonArray("entries") { l.entries.forEach { add(it.toJson()) } }
                put("total", l.total)
                put("truncated", l.truncated)
            }
        }
        "read" -> {
            val offset = args["offset"]?.jsonPrimitive?.longOrNull?.takeIf { it >= 0 } ?: throw RemoteError("bad_args", "offset이 필요합니다")
            val length = (args["length"]?.jsonPrimitive?.intOrNull ?: 0).coerceIn(1, RemoteControlAgent.FS_READ_MAX)
            buildJsonObject { put("data_b64", Base64.encode(host.read(args.str("path"), offset, length))) }
        }
        "thumb" -> {
            val side = (args["side"]?.jsonPrimitive?.intOrNull ?: 1024).coerceIn(16, 1024)
            buildJsonObject { put("jpeg_b64", Base64.encode(host.thumb(args.str("path"), side))) }
        }
        // 주간 정리안의 이 휴대폰 줄 실행(DV-14463) — 서버가 집주인이 확인한 정리안 줄과 맞댄 뒤에만 보낸다. 휴지통은 없다
        "mkdir" -> host.mkdir(args.str("path")).toJson()
        "rename" -> host.rename(args.str("path"), args.str("name")).toJson()
        "move" -> host.move(args.str("path"), args.str("to_dir")).toJson()
        else -> throw RemoteError("bad_op", "모르는 명령: $op")
    }

    private fun result(id: String, ok: Boolean, body: kotlinx.serialization.json.JsonObjectBuilder.() -> Unit) = buildJsonObject {
        put("type", "files_result")
        put("id", id)
        put("ok", ok)
        body()
    }

    private fun failure(id: String, code: String, message: String) = result(id, false) {
        putJsonObject("error") { put("code", code); put("message", message) }
    }

    private fun JsonObject.str(key: String): String =
        this[key]?.jsonPrimitive?.contentOrNull?.takeIf { it.isNotEmpty() } ?: throw RemoteError("bad_args", "${key}가 필요합니다")

    private companion object {
        const val LIST_MAX = 2000
    }
}
