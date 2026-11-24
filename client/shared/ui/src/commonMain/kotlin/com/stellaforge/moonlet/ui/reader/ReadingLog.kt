package com.stellaforge.moonlet.ui.reader

import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import com.russhwolf.settings.Settings
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.longOrNull
import kotlin.time.Clock
import kotlin.time.ExperimentalTime

/*
 * 이어 읽기 기록(UX-304 3절) — 이 기기 앱 저장소에만. 두 입구('파일' 첫 화면 카드·'서재')와 두 뷰어가 이 한 벌을 함께 쓴다.
 * 열쇠 = 출처(기기 id 또는 "local") + 경로 + 파일 크기. 값 = 읽던 자리(txt 글자 위치, 만화 장 번호)·책갈피·마지막으로 연 시각.
 */

internal const val KIND_TEXT = "text"
internal const val KIND_COMIC = "comic"

/** 이 기기 출처(PR B에서 '이 휴대폰'·'이 PC'). */
internal const val LOCAL_SOURCE = "local"

internal data class ReadingRecord(
    val source: String,
    val sourceName: String,
    val path: String,
    val size: Long,
    val name: String,
    val kind: String,
    val sep: String = "/",
    /** txt = 글자 위치, 만화 = 장 번호(0부터). */
    val pos: Int = 0,
    /** txt = 글자 수, 만화 = 장 수. 아직 모르면 0. */
    val total: Int = 0,
    val bookmarks: List<Int> = emptyList(),
    /** 고른 인코딩(자동이면 null). */
    val enc: String? = null,
    /** 만화 넘기는 방향(오른쪽→왼쪽) — 묶음마다 기억. */
    val rtl: Boolean = false,
    val openedAt: Long = 0,
    /** txt 마지막 쪽까지 봤다(자리는 마지막 쪽 처음이라 자리만으론 모른다). */
    val finished: Boolean = false,
) {
    val key: String get() = readingKey(source, path, size)

    /** 0~1. 만화는 마지막 장이면 1. */
    val progress: Float get() = when {
        finished -> 1f
        total <= 0 -> 0f
        kind == KIND_COMIC -> ((pos + 1).toFloat() / total).coerceIn(0f, 1f)
        else -> (pos.toFloat() / total).coerceIn(0f, 1f)
    }

    /** 정수 %(내림 — 다 읽기 전에 100%로 보이지 않게). */
    val percent: Int get() = when {
        finished -> 100
        total <= 0 -> 0
        kind == KIND_COMIC -> ((pos + 1) * 100L / total).toInt().coerceIn(0, 100)
        else -> (pos * 100L / total).toInt().coerceIn(0, 100)
    }

    /** 끝까지 읽었나("다 읽음"). txt는 마지막 쪽이 글 끝에 닿은 것을 뷰어가 total로 맞춰 둔다. */
    val done: Boolean get() = finished || (total > 0 && kind == KIND_COMIC && pos >= total - 1)
}

internal fun readingKey(source: String, path: String, size: Long) = "$source|$path|$size"

/** 이어 읽기 기록 저장소(기기 Settings에 JSON 한 덩이, 최근 [MAX]개). */
@OptIn(kotlin.io.encoding.ExperimentalEncodingApi::class)
internal class ReadingLog(private val settings: Settings = Settings(), private val now: () -> Long = ::epochMillis) {
    /** 최근 연 것부터. 화면이 이것을 관찰한다. */
    var records by mutableStateOf(load())
        private set

    fun get(key: String): ReadingRecord? = records.firstOrNull { it.key == key }

    /** 열었다·읽는 자리가 바뀌었다 — 맨 앞으로 올리고 연 시각을 지금으로. */
    fun touch(r: ReadingRecord) = save(listOf(r.copy(openedAt = now())) + records.filter { it.key != r.key })

    /** 자리·책갈피만 고친다(순서·시각 그대로가 아니라 맨 앞으로 — 읽는 중인 것이 최근이다). */
    fun update(key: String, change: (ReadingRecord) -> ReadingRecord) {
        val r = get(key) ?: return
        touch(change(r))
    }

    /** 목록에서 빼기(파일은 그대로). */
    fun remove(key: String) = save(records.filter { it.key != key })

    /** 만화 표지(첫 장을 줄인 PNG) — 최근 [COVERS]개 책만 남긴다. */
    fun cover(key: String): ByteArray? = covers[key] ?: settings.getStringOrNull(K_COVER + key)?.let { runCatching { b64.decode(it) }.getOrNull() }
        ?.also { covers[key] = it }

    fun putCover(key: String, png: ByteArray) {
        covers[key] = png
        settings.putString(K_COVER + key, b64.encode(png))
    }

    private val covers = HashMap<String, ByteArray>()

    private fun save(list: List<ReadingRecord>) {
        val kept = list.take(MAX)
        val keepCovers = kept.take(COVERS).map { it.key }.toSet()
        records.map { it.key }.filter { it !in keepCovers }.forEach { settings.remove(K_COVER + it); covers.remove(it) }
        records = kept
        settings.putString(K_LOG, JsonArray(records.map { it.json() }).toString())
    }

    private fun load(): List<ReadingRecord> = runCatching {
        kotlinx.serialization.json.Json.parseToJsonElement(settings.getString(K_LOG, "[]")).jsonArray.mapNotNull { runCatching { it.jsonObject.record() }.getOrNull() }
    }.getOrDefault(emptyList())

    private companion object {
        const val K_LOG = "moonlet.reader.log"
        const val K_COVER = "moonlet.reader.cover."
        const val MAX = 200
        const val COVERS = 30

        val b64 = kotlin.io.encoding.Base64.Default
    }
}

private fun ReadingRecord.json(): JsonObject = JsonObject(buildMap {
    // buildMap 안의 size는 지도 크기다 — 파일 크기는 this@json.size
    put("s", JsonPrimitive(source)); put("sn", JsonPrimitive(sourceName)); put("p", JsonPrimitive(path)); put("z", JsonPrimitive(this@json.size))
    put("n", JsonPrimitive(name)); put("k", JsonPrimitive(kind)); put("sep", JsonPrimitive(sep)); put("pos", JsonPrimitive(pos))
    put("t", JsonPrimitive(total)); put("b", JsonArray(bookmarks.map(::JsonPrimitive))); enc?.let { put("e", JsonPrimitive(it)) }
    if (rtl) put("rtl", JsonPrimitive(true)); put("at", JsonPrimitive(openedAt)); if (finished) put("f", JsonPrimitive(true))
})

private fun JsonObject.record(): ReadingRecord {
    fun s(k: String) = get(k)?.jsonPrimitive?.contentOrNull
    return ReadingRecord(
        source = s("s")!!, sourceName = s("sn").orEmpty(), path = s("p")!!, size = get("z")?.jsonPrimitive?.longOrNull ?: 0,
        name = s("n").orEmpty(), kind = s("k") ?: KIND_TEXT, sep = s("sep") ?: "/", pos = get("pos")?.jsonPrimitive?.intOrNull ?: 0,
        total = get("t")?.jsonPrimitive?.intOrNull ?: 0, bookmarks = get("b")?.jsonArray?.mapNotNull { it.jsonPrimitive.intOrNull }.orEmpty(),
        enc = s("e"), rtl = get("rtl")?.jsonPrimitive?.booleanOrNull ?: false, openedAt = get("at")?.jsonPrimitive?.longOrNull ?: 0,
        finished = get("f")?.jsonPrimitive?.booleanOrNull ?: false,
    )
}

@OptIn(ExperimentalTime::class)
internal fun epochMillis(): Long = Clock.System.now().toEpochMilliseconds()

/** "어제"·"3일 전"·"11/20" 꼴(이어 읽기 줄 부제, UX-304 2절 "맥미니 · 34% · 어제"). 한국 시각 날짜로 센다. */
internal fun agoText(at: Long, now: Long = epochMillis()): String {
    val kst = 9 * 3_600_000L
    val days = (now + kst).floorDiv(86_400_000L) - (at + kst).floorDiv(86_400_000L)
    return when {
        days <= 0L -> "오늘"
        days == 1L -> "어제"
        days < 7L -> "${days}일 전"
        else -> com.stellaforge.moonlet.ui.files.stampText(at).substringBefore(' ')
    }
}

/** 이어 읽기 줄 부제: "맥미니 · 34% · 어제" (다 읽었으면 "다 읽음"). */
internal fun ReadingRecord.supporting(now: Long = epochMillis()): String =
    listOf(sourceName, if (done) "다 읽음" else "$percent%", agoText(openedAt, now)).filter { it.isNotEmpty() }.joinToString(" · ")
