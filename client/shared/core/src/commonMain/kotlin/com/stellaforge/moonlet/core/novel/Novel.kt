package com.stellaforge.moonlet.core.novel

import com.stellaforge.moonlet.core.network.MoonletApi
import kotlinx.serialization.Serializable

/*
 * 소설 읽기(집주인 지시 LEADER-1507) 데이터: 서버 routers/novel.py. 작품은 해시([NovelWork.id])로만 부르고 파일 경로는 모른다.
 * 위치(pos)는 앱이 센 그 화 안의 글자 수다.
 */

@Serializable
data class NovelEpisode(val n: Int, val title: String = "") {
    val label: String get() = "${n}화 $title".trim()
}

/** [n]화의 [pos]번째 글자. [snip]은 그 자리부터의 글 조각, [len]은 그때 그 화의 글자 수. pos == len이면 끝까지 읽은 것이다. */
@Serializable
data class NovelPlace(val n: Int, val pos: Int = 0, val snip: String = "", val len: Int = 0) {
    val atEnd: Boolean get() = len > 0 && pos >= len
}

@Serializable
data class NovelWork(
    val id: String,
    val title: String,
    val episodes: List<NovelEpisode> = emptyList(),
    val place: NovelPlace,
    /** 읽던 자리가 있나. false면 [place]는 첫 화 처음이다. */
    val started: Boolean = false,
    val done: List<Int> = emptyList(),
    val marks: List<NovelPlace> = emptyList(),
)

@Serializable
data class NovelText(val n: Int, val title: String = "", val text: String)

@Serializable
data class NovelPlaceBody(val n: Int, val pos: Int, val snip: String, val len: Int, val done: List<Int>)

@Serializable
data class NovelMarkBody(val n: Int, val pos: Int, val snip: String, val len: Int, val on: Boolean)

@Serializable
data class NovelMarks(val marks: List<NovelPlace>)

/** 읽기 화면이 기대는 것. 시험은 가짜로 바꾼다. */
interface NovelSource {
    suspend fun work(id: String): NovelWork
    suspend fun text(id: String, n: Int): NovelText
    suspend fun savePlace(id: String, body: NovelPlaceBody)
    suspend fun mark(id: String, body: NovelMarkBody): List<NovelPlace>
}

class NovelApi(private val api: MoonletApi) : NovelSource {
    override suspend fun work(id: String) = api.novel(id)
    override suspend fun text(id: String, n: Int) = api.novelText(id, n)
    override suspend fun savePlace(id: String, body: NovelPlaceBody) = api.novelPlace(id, body)
    override suspend fun mark(id: String, body: NovelMarkBody) = api.novelMark(id, body).marks
}

/** 자리를 다시 찾는 데 쓰는 글 조각의 길이. */
const val SNIP = 40

/** [text]의 [pos]부터의 조각. 두 칸짜리 글자(그림 문자)를 반으로 자르지 않는다. */
fun snipAt(text: String, pos: Int): String {
    val from = pos.coerceIn(0, text.length)
    val s = text.substring(from, minOf(text.length, from + SNIP))
    return if (s.isNotEmpty() && s.last().isHighSurrogate()) s.dropLast(1) else s
}

/**
 * 기억한 자리가 지금 [text]의 어디인가. 글이 그대로면 그 위치, 고쳐졌으면 글 조각이 나오는 곳 중 가장 가까운 곳,
 * 그 조각도 사라졌으면 같은 비율의 자리.
 */
fun findPlace(text: String, place: NovelPlace): Int {
    if (place.atEnd) return text.length
    if (place.pos <= 0) return 0
    if (place.snip.isBlank()) return ratio(text, place)
    if (text.startsWith(place.snip, place.pos)) return place.pos
    val before = text.lastIndexOf(place.snip, place.pos.coerceAtMost(text.length))
    val after = text.indexOf(place.snip, place.pos.coerceAtMost(text.length))
    return when {
        before < 0 && after < 0 -> ratio(text, place)
        before < 0 -> after
        after < 0 -> before
        after - place.pos < place.pos - before -> after
        else -> before
    }
}

private fun ratio(text: String, place: NovelPlace): Int =
    if (place.len == text.length || place.len <= 0) place.pos.coerceAtMost(text.length)
    else (place.pos.toLong() * text.length / place.len).toInt().coerceIn(0, text.length)
