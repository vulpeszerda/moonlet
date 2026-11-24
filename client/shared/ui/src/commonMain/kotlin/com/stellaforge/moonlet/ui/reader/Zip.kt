package com.stellaforge.moonlet.ui.reader

/*
 * zip·cbz 읽기(DV-1719): 끝의 중앙 목록만 먼저 읽고, 장을 열 때 그 장의 바이트만 읽는다 —
 * 맥미니 묶음은 받기 링크 Range로 그 자리만 받아 50MB 묶음도 첫 장이 바로 뜬다(UX-304 3절 "3초 안").
 * zip64(4GB 넘는 묶음)는 다루지 않는다 — 만화 묶음은 그보다 훨씬 작다.
 */

/** 묶음 안 파일 하나. [name]은 묶음 안 경로 전체(폴더 포함). */
internal data class ZipEntry(val name: String, val method: Int, val compressed: Long, val size: Long, val localOffset: Long)

/** 바이트를 아무 자리에서나 읽는 곳(받기 링크 Range · 이 기기 파일 · 끌어다 놓은 파일). */
internal interface RandomRead {
    val size: Long
    /** [from]부터 최대 [len]바이트(끝이면 있는 만큼). */
    suspend fun read(from: Long, len: Int): ByteArray
}

internal class ByteArrayRead(private val bytes: ByteArray) : RandomRead {
    override val size: Long get() = bytes.size.toLong()
    override suspend fun read(from: Long, len: Int): ByteArray =
        bytes.copyOfRange(from.coerceIn(0, size).toInt(), minOf(size, from + len).toInt())
}

internal class ZipException(message: String) : Exception(message)

/** [src]의 중앙 목록(폴더 제외, 묶음 순서). */
internal suspend fun zipEntries(src: RandomRead): List<ZipEntry> {
    val tailLen = minOf(src.size, 65_557L).toInt()
    val tail = src.read(src.size - tailLen, tailLen)
    var eocd = -1
    for (i in tail.size - 22 downTo 0) if (tail.u32(i) == 0x06054b50L) { eocd = i; break }
    if (eocd < 0) throw ZipException("zip 묶음이 아니에요")
    val count = tail.u16(eocd + 10)
    val cdSize = tail.u32(eocd + 12)
    val cdOffset = tail.u32(eocd + 16)
    if (cdOffset == 0xffffffffL || count == 0xffff) throw ZipException("너무 큰 묶음(zip64)은 열 수 없어요")
    val tailStart = src.size - tailLen
    val cd = if (cdOffset >= tailStart) tail.copyOfRange((cdOffset - tailStart).toInt(), (cdOffset - tailStart + cdSize).toInt())
        else src.read(cdOffset, cdSize.toInt())
    val out = ArrayList<ZipEntry>(count)
    var p = 0
    repeat(count) {
        if (p + 46 > cd.size || cd.u32(p) != 0x02014b50L) throw ZipException("묶음 목록이 깨졌어요")
        val flags = cd.u16(p + 8)
        val method = cd.u16(p + 10)
        val comp = cd.u32(p + 20)
        val size = cd.u32(p + 24)
        val nameLen = cd.u16(p + 28)
        val extraLen = cd.u16(p + 30)
        val commentLen = cd.u16(p + 32)
        val local = cd.u32(p + 42)
        val raw = cd.copyOfRange(p + 46, p + 46 + nameLen)
        // 이름: UTF-8 표시(비트 11)가 있거나 UTF-8로 깨짐 없이 읽히면 UTF-8, 아니면 CP949(한국 Windows에서 만든 묶음)
        val name = if (flags and 0x800 != 0 || isUtf8(raw, raw.size)) raw.decodeToString() else decodeCp949(raw)
        if (!name.endsWith("/")) out += ZipEntry(name, method, comp, size, local)
        p += 46 + nameLen + extraLen + commentLen
    }
    return out
}

/** 묶음 안 파일 하나의 풀린 바이트. */
internal suspend fun zipRead(src: RandomRead, e: ZipEntry): ByteArray {
    // 머리(30바이트 + 이름·덧붙임)와 본문을 한 번에 받는다 — 머리 길이는 대개 몇백 바이트라 넉넉히 더 받는다(요청 한 번 = 한 장)
    val guess = src.read(e.localOffset, (30 + HEAD_SLACK + e.compressed).toInt())
    if (guess.size < 30 || guess.u32(0) != 0x04034b50L) throw ZipException("묶음 안 파일이 깨졌어요")
    val skip = 30 + guess.u16(26) + guess.u16(28)
    val data = if (skip + e.compressed <= guess.size) guess.copyOfRange(skip, (skip + e.compressed).toInt())
        else src.read(e.localOffset + skip, e.compressed.toInt())
    return when (e.method) {
        0 -> data
        8 -> inflateRaw(data, e.size.toInt())
        else -> throw ZipException("이 묶음의 압축 방식(${e.method})은 열 수 없어요")
    }
}

private const val HEAD_SLACK = 1024

private fun ByteArray.u16(i: Int): Int = (this[i].toInt() and 0xff) or ((this[i + 1].toInt() and 0xff) shl 8)
private fun ByteArray.u32(i: Int): Long = (u16(i).toLong()) or (u16(i + 2).toLong() shl 16)
