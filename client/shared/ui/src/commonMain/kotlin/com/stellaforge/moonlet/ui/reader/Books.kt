package com.stellaforge.moonlet.ui.reader

import com.stellaforge.moonlet.core.MoonletCore
import com.stellaforge.moonlet.core.files.FileEntry
import com.stellaforge.moonlet.core.files.LOCAL_TARGET
import com.stellaforge.moonlet.core.files.Xfer
import com.stellaforge.moonlet.core.network.ApiException
import kotlinx.coroutines.delay

/*
 * 뷰어가 여는 것(책)과 그 바이트를 읽는 길(UX-304 3절 출처).
 * - 맥미니: 받기 xfer(바로 ready) → 받기 링크 Range로 필요한 자리만. 50MB 묶음도 끝의 목록 + 첫 장만 받는다.
 * - PC: 받기 xfer(기기가 맥미니로 파일을 다 올리면 ready) → 그다음은 맥미니와 같다. 올리는 동안 진행을 보인다.
 *   PC 쪽에 "자리만 읽기" 명령이 없어(rc fs_*) 묶음 전체가 먼저 맥미니로 온다 — PC 앱 업데이트 없이 되는 길.
 * 받기 링크는 10분 서명이라, 읽다가 링크가 끝나면 새로 받아 한 번 다시 읽는다.
 */

/** 뷰어로 열 것. 폴더 그림이면 [folder] = true, [path] = 폴더 경로, [start] = 처음 볼 그림 이름. */
internal data class ReadRequest(
    val source: String,
    val sourceName: String,
    val path: String,
    val name: String,
    val size: Long,
    val sep: String,
    val kind: String,
    val folder: Boolean = false,
    val start: String? = null,
) {
    val key: String get() = readingKey(source, path, if (folder) 0 else size)
}

internal fun ReadingRecord.request() = ReadRequest(source, sourceName, path, name, size, sep, kind, folder = kind == KIND_COMIC && size == 0L && !isBundle(name))

/** 뷰어가 읽는 그림 확장자(UX-304 5절). 파일 탐색기 미리보기 그림(IMAGE_EXT)보다 좁다. */
internal val COMIC_IMAGE_EXT = setOf("jpg", "jpeg", "png", "webp", "gif")

private fun extOf(name: String) = name.substringAfterLast('/').substringAfterLast('.', "").lowercase()

internal fun isBundle(name: String) = extOf(name) in setOf("zip", "cbz")
internal fun isComicImage(name: String) = extOf(name) in COMIC_IMAGE_EXT
internal fun isReadableText(name: String) = extOf(name) == "txt"

/** 이 파일을 어느 뷰어로 여나(txt → 텍스트, zip·cbz·그림 → 만화). 그 밖은 null(지금처럼 미리보기). */
internal fun readerKind(e: FileEntry): String? = when {
    e.isDir -> null
    isReadableText(e.name) -> KIND_TEXT
    isBundle(e.name) || isComicImage(e.name) -> KIND_COMIC
    else -> null
}

/** 이름 순이되 숫자는 숫자 크기대로(2가 10보다 앞). 대소문자는 무시. */
internal fun naturalCompare(a: String, b: String): Int {
    var i = 0
    var j = 0
    while (i < a.length && j < b.length) {
        val ca = a[i]
        val cb = b[j]
        if (ca.isDigit() && cb.isDigit()) {
            var ei = i; while (ei < a.length && a[ei].isDigit()) ei++
            var ej = j; while (ej < b.length && b[ej].isDigit()) ej++
            val na = a.substring(i, ei).trimStart('0')
            val nb = b.substring(j, ej).trimStart('0')
            if (na.length != nb.length) return na.length - nb.length
            val c = na.compareTo(nb)
            if (c != 0) return c
            i = ei; j = ej
        } else {
            val c = ca.lowercaseChar().compareTo(cb.lowercaseChar())
            if (c != 0) return c
            i++; j++
        }
    }
    return (a.length - i) - (b.length - j)
}

internal val NaturalOrder = Comparator<String> { a, b -> naturalCompare(a, b).let { if (it != 0) it else a.compareTo(b) } }

/** 뷰어가 기대는 파일 길(시험에서는 가짜). */
internal interface Shelf {
    /** 파일 하나를 아무 자리에서나 읽는 곳. [onWait] = PC에서 맥미니로 옮기는 중 진행(0~1). */
    suspend fun open(source: String, path: String, size: Long, onWait: (Float) -> Unit = {}): RandomRead
    suspend fun list(source: String, path: String): List<FileEntry>
}

/** 서버 `/api/files`로 읽는 [Shelf](맥미니·PC). "이 기기"([LOCAL_TARGET])는 서버를 거치지 않고 바로 읽는다. */
internal class ApiShelf(private val core: MoonletCore) : Shelf {
    override suspend fun open(source: String, path: String, size: Long, onWait: (Float) -> Unit): RandomRead =
        if (source == LOCAL_TARGET) LocalRead(core, path, size)
        else XferRead(core, source, path, size, onWait).also { it.prepare() }

    override suspend fun list(source: String, path: String): List<FileEntry> = core.files.list(source, path).entries
}

private class LocalRead(private val core: MoonletCore, private val path: String, override val size: Long) : RandomRead {
    override suspend fun read(from: Long, len: Int): ByteArray =
        if (len <= 0 || from >= size) ByteArray(0) else core.files.readLocal(path, from, len)
}

private class XferRead(
    private val core: MoonletCore,
    private val source: String,
    private val path: String,
    override val size: Long,
    private val onWait: (Float) -> Unit,
) : RandomRead {
    private var xfer: Xfer? = null

    suspend fun prepare() {
        var x = core.files.download(source, path)
        while (x.state != "ready") {
            if (x.ended) throw ApiException(0, x.detail ?: "파일을 받지 못했어요", x.error)
            onWait(if (x.size > 0) x.received.toFloat() / x.size else 0f)
            delay(400)
            x = core.files.xfer(x.id)
        }
        onWait(1f)
        xfer = x
    }

    override suspend fun read(from: Long, len: Int): ByteArray {
        if (len <= 0 || from >= size) return ByteArray(0)
        val x = xfer ?: prepare().let { xfer!! }
        return try {
            core.files.range(x, from, len)
        } catch (e: ApiException) {
            // 링크 10분이 지났거나 서버가 다시 켜졌다 — 새로 받아 한 번만 다시
            if (e.status !in setOf(400, 403, 404, 410) && e.code !in setOf("bad_link", "not_found")) throw e
            prepare()
            core.files.range(xfer!!, from, len)
        }
    }
}

/** 만화 한 권: 장 이름(보일 이름)과 장 바이트 읽기. */
internal class ComicPages(val names: List<String>, val load: suspend (Int) -> ByteArray)

/** zip·cbz 안 그림(묶음 안 폴더는 펼쳐 한 줄로, 경로 전체로 이름 순). */
internal suspend fun zipComic(src: RandomRead): ComicPages {
    val entries = zipEntries(src).filter { isComicImage(it.name) }.sortedWith(compareBy(NaturalOrder) { it.name })
    return ComicPages(entries.map { it.name.substringAfterLast('/') }) { zipRead(src, entries[it]) }
}

/** 폴더 안 그림(숨김 파일 뺌, 이름 순). */
internal fun folderComic(shelf: Shelf, source: String, entries: List<FileEntry>): ComicPages {
    val images = folderImages(entries)
    return ComicPages(images.map { it.name }) { i -> images[i].let { e -> shelf.open(source, e.path, e.size).read(0, e.size.toInt()) } }
}

internal fun folderImages(entries: List<FileEntry>): List<FileEntry> =
    entries.filter { !it.isDir && !it.hidden && isComicImage(it.name) }.sortedWith(compareBy(NaturalOrder) { it.name })

/** 같은 폴더에서 이름 순 다음 묶음(zip·cbz). 없으면 null. */
internal fun nextBundle(entries: List<FileEntry>, name: String): FileEntry? =
    entries.filter { !it.isDir && !it.hidden && isBundle(it.name) }.sortedWith(compareBy(NaturalOrder) { it.name })
        .firstOrNull { NaturalOrder.compare(it.name, name) > 0 }

/** 같은 폴더에서 이름 순 앞 묶음(데스크톱 `[` 키, UX-410 A4). 없으면 null. */
internal fun prevBundle(entries: List<FileEntry>, name: String): FileEntry? =
    entries.filter { !it.isDir && !it.hidden && isBundle(it.name) }.sortedWith(compareBy(NaturalOrder) { it.name })
        .lastOrNull { NaturalOrder.compare(it.name, name) < 0 }

/** 경로의 부모 폴더. */
internal fun parentOf(path: String, sep: String): String {
    val trimmed = path.trimEnd(sep.first())
    val at = trimmed.lastIndexOf(sep.first())
    return when {
        at < 0 -> path
        at == 0 -> sep
        sep == "\\" && at == 2 && trimmed[1] == ':' -> trimmed.substring(0, 3) // "C:\"
        else -> trimmed.substring(0, at)
    }
}
