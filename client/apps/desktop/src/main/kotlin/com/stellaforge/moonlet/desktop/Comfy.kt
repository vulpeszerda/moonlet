package com.stellaforge.moonlet.desktop

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.runInterruptible
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.add
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.longOrNull
import kotlinx.serialization.json.put
import kotlinx.serialization.json.putJsonObject
import java.io.File
import java.io.IOException
import java.net.URI
import java.net.http.HttpClient
import java.net.http.HttpRequest
import java.net.http.HttpResponse
import java.time.Duration
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream

/**
 * 그림 생성(comfy_sdxl, 집주인 결정 UP-450 B3). 서버는 크기·장수·seed와 프롬프트 파일만 보내고,
 * ComfyUI를 켜는 명령과 작업 흐름(모델·스텝·샘플러)은 이 표가 만든다. 서버 compute._comfy_check와 같은 범위.
 */
object ComfyArgs {
    const val MODEL = "sd_xl_base_1.0.safetensors"
    val folders = listOf("comfy-in", "comfy-out", "comfy-tmp", "comfy-user")
    private const val PROMPT_MAX = 4000

    class Spec(val width: Int, val height: Int, val count: Int, val seed: Long)
    class Prompt(val prompt: String, val negative: String)

    fun spec(params: JsonObject): Spec? {
        fun value(key: String) = runCatching { params[key]?.jsonPrimitive?.takeIf { !it.isString }?.longOrNull }.getOrNull()
        val width = value("width") ?: return null
        val height = value("height") ?: return null
        val count = value("count") ?: return null
        val seed = value("seed") ?: return null
        val ok = listOf(width, height).all { it in 512..1536 && it % 8 == 0L } && width * height <= 1_500_000 && count in 1..4 && seed in 0..0xFFFFFFFFL
        return if (ok) Spec(width.toInt(), height.toInt(), count.toInt(), seed) else null
    }

    fun prompt(text: String): Prompt? = runCatching {
        val o = Json.parseToJsonElement(text).jsonObject
        Prompt(o["prompt"]!!.jsonPrimitive.contentOrNull!!, o["negative"]?.jsonPrimitive?.contentOrNull.orEmpty())
            .takeIf { it.prompt.isNotBlank() && maxOf(it.prompt.length, it.negative.length) <= PROMPT_MAX }
    }.getOrNull()

    /**
     * 이 PC 안(127.0.0.1)에서만 받고, 쓰는 폴더를 모두 작업 폴더 안(상대 경로)으로 돌린다. PNG에 프롬프트를 넣지 않고
     * (`--disable-metadata`), 다른 사람이 만든 노드와 바깥 서비스 노드를 싣지 않는다.
     * `--windows-standalone-build`는 쓰지 않는다 — 브라우저를 열고, 그림 목록 DB를 켠다.
     */
    fun args(port: Int): List<String> = listOf(
        "--listen", "127.0.0.1", "--port", "$port", "--disable-auto-launch",
        "--input-directory", folders[0], "--output-directory", folders[1], "--temp-directory", folders[2], "--user-directory", folders[3],
        "--disable-metadata", "--disable-assets", "--disable-all-custom-nodes", "--offline",
    )

    /** SDXL 기본 모델로 한 장. 한 번에 한 장씩 그려 VRAM을 아낀다. */
    fun workflow(spec: Spec, prompt: Prompt, seed: Long): JsonObject {
        fun from(node: String, slot: Int) = buildJsonArray { add(node); add(slot) }
        fun kotlinx.serialization.json.JsonObjectBuilder.node(id: String, type: String, inputs: kotlinx.serialization.json.JsonObjectBuilder.() -> Unit) =
            putJsonObject(id) { put("class_type", type); putJsonObject("inputs", inputs) }
        return buildJsonObject {
            node("model", "CheckpointLoaderSimple") { put("ckpt_name", MODEL) }
            node("size", "EmptyLatentImage") { put("width", spec.width); put("height", spec.height); put("batch_size", 1) }
            node("yes", "CLIPTextEncode") { put("text", prompt.prompt); put("clip", from("model", 1)) }
            node("no", "CLIPTextEncode") { put("text", prompt.negative); put("clip", from("model", 1)) }
            node("draw", "KSampler") {
                put("seed", seed); put("steps", 30); put("cfg", 6.0); put("sampler_name", "dpmpp_2m_sde"); put("scheduler", "karras"); put("denoise", 1.0)
                put("model", from("model", 0)); put("positive", from("yes", 0)); put("negative", from("no", 0)); put("latent_image", from("size", 0))
            }
            node("pixels", "VAEDecode") { put("samples", from("draw", 0)); put("vae", from("model", 2)) }
            node("save", "SaveImage") { put("filename_prefix", "img"); put("images", from("pixels", 0)) }
        }
    }
}

/** 켜진 ComfyUI에 한 장씩 시키고 PNG들을 zip 하나로 묶는다. 오류 글에 프롬프트나 ComfyUI의 답을 싣지 않는다. */
internal class ComfySession(
    private val spec: ComfyArgs.Spec,
    port: Int,
    private val http: HttpClient,
    private val startMs: Long = 5 * 60_000,
    private val imageMs: Long = 10 * 60_000,
) : ProgressReader {
    private val base = "http://127.0.0.1:$port"
    @Volatile private var done = 0

    /** 샘플러가 stderr에 찍는 `50%|█████     | 15/30` → 전체 장수 가운데 어디쯤인가. */
    override fun percent(line: String): Int? {
        val pct = bar.find(line)?.groupValues?.get(1)?.toInt() ?: return null
        return (done * 100 + pct.coerceAtMost(100)) / spec.count
    }

    suspend fun draw(dir: File, input: File, output: File, alive: () -> Boolean) {
        val prompt = checkNotNull(ComfyArgs.prompt(input.readText())) { "프롬프트 파일을 읽지 못했어요" }
        waitFor(startMs, alive, "ComfyUI가 켜지지 않았어요") { get("/system_stats") != null }
        repeat(spec.count) { i ->
            val body = buildJsonObject { put("prompt", ComfyArgs.workflow(spec, prompt, spec.seed + i)) }.toString()
            val answer = send(request("/prompt").header("Content-Type", "application/json").POST(HttpRequest.BodyPublishers.ofString(body)).build())
            val id = answer?.get("prompt_id")?.jsonPrimitive?.contentOrNull ?: error("ComfyUI가 그림 작업을 받지 않았어요")
            waitFor(imageMs, alive, "그림을 만들지 못했어요") {
                val status = get("/history/$id")?.get(id)?.jsonObject?.get("status")?.jsonObject
                check((status?.get("status_str") as? JsonPrimitive)?.contentOrNull != "error") { "그림을 만들지 못했어요" }
                status != null
            }
            done = i + 1
        }
        val images = File(dir, ComfyArgs.folders[1]).listFiles { f -> f.name.endsWith(".png") }.orEmpty().sortedBy { it.name }
        check(images.size == spec.count) { "그림이 ${spec.count}장이 아니라 ${images.size}장이에요" }
        ZipOutputStream(output.outputStream().buffered()).use { zip ->
            images.forEachIndexed { i, image ->
                zip.putNextEntry(ZipEntry("%02d.png".format(i + 1)))
                image.inputStream().use { it.copyTo(zip) }
                zip.closeEntry()
            }
        }
    }

    /** withTimeout을 쓰지 않는다 — 그 예외는 취소로 보여 ComputeWorker가 결과를 알리지 않는다. */
    private suspend fun waitFor(ms: Long, alive: () -> Boolean, failure: String, ready: suspend () -> Boolean) {
        val end = System.nanoTime() + ms * 1_000_000
        while (!ready()) {
            check(alive() && System.nanoTime() < end) { failure }
            delay(500)
        }
    }

    /** HTTP/1.1로 못 박는다 — 기본값(HTTP/2)은 `Upgrade` 헤더를 붙여 보내는데, 파이썬 서버가 그 요청의 본문을 놓칠 수 있다. */
    private fun request(path: String) = HttpRequest.newBuilder(URI(base + path)).version(HttpClient.Version.HTTP_1_1).timeout(Duration.ofSeconds(30))

    private suspend fun get(path: String): JsonObject? = send(request(path).GET().build())

    /** 200이 아니거나 아직 안 켜졌으면 null. */
    private suspend fun send(request: HttpRequest): JsonObject? = try {
        val response = runInterruptible(Dispatchers.IO) { http.send(request, HttpResponse.BodyHandlers.ofString()) }
        if (response.statusCode() == 200) Json.parseToJsonElement(response.body()).jsonObject else null
    } catch (e: IOException) {
        null
    }

    private companion object {
        val bar = Regex("""(\d{1,3})%\|""")
    }
}
