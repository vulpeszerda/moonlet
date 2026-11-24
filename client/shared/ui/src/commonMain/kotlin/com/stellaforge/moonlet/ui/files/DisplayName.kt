package com.stellaforge.moonlet.ui.files

private val PERCENT_HEX = Regex("%[0-9A-Fa-f]{2}")

/**
 * 화면에 그릴 파일 이름(집주인 지시 LEADER-1077, UX-312): 퍼센트 인코딩(`%EB%82%A8…`, 공백 `+`)된 이름이면 풀어서 한글로.
 * 디스크의 실제 이름·경로·testTag·열기·읽기 기록은 원래 [raw]를 쓴다 — 이 값은 보일 때만.
 * 모두 맞을 때만 푼다: `%XX`가 하나 이상 · `%` 뒤는 늘 16진 두 자리 · 바이트가 올바른 UTF-8(대체 문자 없음) ·
 * 결과에 `/`·`\`·제어 문자가 없고 비어 있지 않다. 하나라도 어긋나면 [raw] 그대로.
 */
/**
 * 이름 바꾸기 창(UX-312 5절): 처음 값은 [displayName]. 저장한 [typed]가 원래 이름 [raw]와 다를 때만 그 새 이름(실제 rename),
 * 같으면 null(부르지 않음). 인코딩 이름을 처음 값 그대로 저장하면 한글 이름으로 바뀐다 — 의도한 동작.
 */
internal fun renameTo(raw: String, typed: String): String? = typed.takeIf { it != raw }

internal fun displayName(raw: String): String {
    if (!PERCENT_HEX.containsMatchIn(raw)) return raw
    val out = ArrayList<Byte>(raw.length)
    val run = StringBuilder()
    fun flush() { if (run.isNotEmpty()) { run.toString().encodeToByteArray().forEach { out += it }; run.clear() } }
    var i = 0
    while (i < raw.length) {
        val ch = raw[i]
        when (ch) {
            '%' -> {
                if (i + 3 > raw.length) return raw
                val hi = raw[i + 1].digitToIntOrNull(16) ?: return raw
                val lo = raw[i + 2].digitToIntOrNull(16) ?: return raw
                flush()
                out += (hi * 16 + lo).toByte()
                i += 3
                continue
            }
            '+' -> run.append(' ')
            else -> run.append(ch)
        }
        i++
    }
    flush()
    val text = runCatching { out.toByteArray().decodeToString(throwOnInvalidSequence = true) }.getOrNull() ?: return raw
    if (text.isEmpty() || text.any { it == '/' || it == '\\' || it < ' ' || it == '�' }) return raw
    return text
}
