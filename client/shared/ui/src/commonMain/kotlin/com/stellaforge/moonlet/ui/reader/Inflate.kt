package com.stellaforge.moonlet.ui.reader

/*
 * DEFLATE(RFC 1951) 풀기 — zip·cbz 안 그림(방식 8)을 모든 플랫폼(웹 포함)에서 같은 코드로 푼다(DV-1719).
 * 플랫폼 라이브러리(java.util.zip·DecompressionStream)를 플랫폼마다 잇는 대신 짧은 순수 Kotlin 하나로 둔다.
 * 그림은 대개 이미 압축돼 묶음 안에서 방식 0(그대로)이고, 방식 8이어도 한 장(몇 MB)씩만 푼다.
 */

internal class InflateException(message: String) : Exception(message)

/** 날 DEFLATE 바이트 [src]를 푼다. [sizeHint]는 풀린 크기(zip 중앙 목록 값, 모르면 0). */
internal fun inflateRaw(src: ByteArray, sizeHint: Int = 0): ByteArray = Inflater(src, sizeHint).run()

private class Inflater(private val src: ByteArray, sizeHint: Int) {
    private var pos = 0
    private var bitBuf = 0
    private var bitCnt = 0
    private var out = ByteArray(if (sizeHint > 0) sizeHint else maxOf(1024, src.size * 3))
    private var outLen = 0

    fun run(): ByteArray {
        do {
            val last = bits(1)
            when (bits(2)) {
                0 -> stored()
                1 -> codes(FIXED_LIT, FIXED_DIST)
                2 -> dynamic()
                else -> throw InflateException("잘못된 묶음 블록")
            }
        } while (last == 0)
        return if (outLen == out.size) out else out.copyOf(outLen)
    }

    private fun bits(n: Int): Int {
        while (bitCnt < n) {
            if (pos >= src.size) throw InflateException("묶음이 중간에 끊겼어요")
            bitBuf = bitBuf or ((src[pos++].toInt() and 0xff) shl bitCnt)
            bitCnt += 8
        }
        val v = bitBuf and ((1 shl n) - 1)
        bitBuf = bitBuf ushr n
        bitCnt -= n
        return v
    }

    private fun put(b: Int) {
        if (outLen == out.size) out = out.copyOf(out.size * 2)
        out[outLen++] = b.toByte()
    }

    private fun stored() {
        bitBuf = 0
        bitCnt = 0
        if (pos + 4 > src.size) throw InflateException("묶음이 중간에 끊겼어요")
        val len = (src[pos].toInt() and 0xff) or ((src[pos + 1].toInt() and 0xff) shl 8)
        pos += 4
        if (pos + len > src.size) throw InflateException("묶음이 중간에 끊겼어요")
        if (outLen + len > out.size) out = out.copyOf(maxOf(out.size * 2, outLen + len))
        src.copyInto(out, outLen, pos, pos + len)
        outLen += len
        pos += len
    }

    private fun decode(h: Huffman): Int {
        var code = 0
        var first = 0
        var index = 0
        for (len in 1..15) {
            code = code or bits(1)
            val count = h.counts[len]
            if (code - count < first) return h.symbols[index + (code - first)]
            index += count
            first = (first + count) shl 1
            code = code shl 1
        }
        throw InflateException("잘못된 묶음 부호")
    }

    private fun codes(lit: Huffman, dist: Huffman) {
        while (true) {
            val sym = decode(lit)
            when {
                sym < 256 -> put(sym)
                sym == 256 -> return
                else -> {
                    val i = sym - 257
                    if (i >= 29) throw InflateException("잘못된 길이 부호")
                    val len = LEN_BASE[i] + bits(LEN_EXTRA[i])
                    val d = decode(dist)
                    if (d >= 30) throw InflateException("잘못된 거리 부호")
                    val back = DIST_BASE[d] + bits(DIST_EXTRA[d])
                    if (back > outLen) throw InflateException("잘못된 거리")
                    if (outLen + len > out.size) out = out.copyOf(maxOf(out.size * 2, outLen + len))
                    var from = outLen - back
                    repeat(len) { out[outLen++] = out[from++] }
                }
            }
        }
    }

    private fun dynamic() {
        val nlen = bits(5) + 257
        val ndist = bits(5) + 1
        val ncode = bits(4) + 4
        val lengths = IntArray(320)
        val clen = IntArray(19)
        for (i in 0 until ncode) clen[CL_ORDER[i]] = bits(3)
        val lencode = Huffman(clen, 19)
        var i = 0
        while (i < nlen + ndist) {
            var sym = decode(lencode)
            if (sym < 16) {
                lengths[i++] = sym
            } else {
                var len = 0
                when (sym) {
                    16 -> { if (i == 0) throw InflateException("잘못된 길이 반복"); len = lengths[i - 1]; sym = 3 + bits(2) }
                    17 -> sym = 3 + bits(3)
                    else -> sym = 11 + bits(7)
                }
                if (i + sym > nlen + ndist) throw InflateException("길이가 너무 많아요")
                repeat(sym) { lengths[i++] = len }
            }
        }
        codes(Huffman(lengths.copyOfRange(0, nlen), nlen), Huffman(lengths.copyOfRange(nlen, nlen + ndist), ndist))
    }
}

/** 부호 길이 → 정규 허프만 표(길이별 개수 + 길이순 기호). */
private class Huffman(lengths: IntArray, n: Int) {
    val counts = IntArray(16)
    val symbols = IntArray(n)

    init {
        for (s in 0 until n) counts[lengths[s]]++
        counts[0] = 0
        val offs = IntArray(16)
        for (len in 1 until 15) offs[len + 1] = offs[len] + counts[len]
        for (s in 0 until n) if (lengths[s] != 0) symbols[offs[lengths[s]]++] = s
    }
}

private val LEN_BASE = intArrayOf(3, 4, 5, 6, 7, 8, 9, 10, 11, 13, 15, 17, 19, 23, 27, 31, 35, 43, 51, 59, 67, 83, 99, 115, 131, 163, 195, 227, 258)
private val LEN_EXTRA = intArrayOf(0, 0, 0, 0, 0, 0, 0, 0, 1, 1, 1, 1, 2, 2, 2, 2, 3, 3, 3, 3, 4, 4, 4, 4, 5, 5, 5, 5, 0)
private val DIST_BASE = intArrayOf(1, 2, 3, 4, 5, 7, 9, 13, 17, 25, 33, 49, 65, 97, 129, 193, 257, 385, 513, 769, 1025, 1537, 2049, 3073,
    4097, 6145, 8193, 12289, 16385, 24577)
private val DIST_EXTRA = intArrayOf(0, 0, 0, 0, 1, 1, 2, 2, 3, 3, 4, 4, 5, 5, 6, 6, 7, 7, 8, 8, 9, 9, 10, 10, 11, 11, 12, 12, 13, 13)
private val CL_ORDER = intArrayOf(16, 17, 18, 0, 8, 7, 9, 6, 10, 5, 11, 4, 12, 3, 13, 2, 14, 1, 15)

private val FIXED_LIT = Huffman(IntArray(288) { when { it < 144 -> 8; it < 256 -> 9; it < 280 -> 7; else -> 8 } }, 288)
private val FIXED_DIST = Huffman(IntArray(30) { 5 }, 30)
