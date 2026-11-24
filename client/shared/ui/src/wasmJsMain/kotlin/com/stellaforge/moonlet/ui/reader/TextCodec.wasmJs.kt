package com.stellaforge.moonlet.ui.reader

// 브라우저 TextDecoder("euc-kr")는 WHATWG 정의대로 CP949(windows-949) 전체를 푼다.
private fun newBytes(len: Int): JsAny = js("new Uint8Array(len)")

private fun setByte(a: JsAny, i: Int, v: Int): Unit = js("{ a[i] = v; }")

private fun eucKr(a: JsAny): String = js("new TextDecoder('euc-kr').decode(a)")

internal actual fun decodeCp949(bytes: ByteArray): String {
    val a = newBytes(bytes.size)
    for (i in bytes.indices) setByte(a, i, bytes[i].toInt() and 0xff)
    return eucKr(a)
}
