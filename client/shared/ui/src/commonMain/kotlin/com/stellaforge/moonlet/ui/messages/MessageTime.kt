package com.stellaforge.moonlet.ui.messages

import kotlin.time.Clock
import kotlin.time.ExperimentalTime
import kotlin.time.Instant

/**
 * 메시지 시간 표시. 가족이 모두 한국에 있어 서버 화면(KST)과 같이 한국 시간으로 보인다.
 * createdAt은 서버가 주는 UTC ISO 문자열("2026-10-29T07:00:00Z").
 */
@OptIn(ExperimentalTime::class)
internal object MessageTime {
    private const val KST_MILLIS = 9 * 3_600_000L
    private const val DAY_MILLIS = 86_400_000L

    /** KST 기준 날짜 번호(1970-01-01부터 며칠째). 못 읽으면 null. */
    fun day(createdAt: String): Long? = local(createdAt)?.floorDiv(DAY_MILLIS)

    /** "오후 3:12" */
    fun clock(createdAt: String): String {
        val local = local(createdAt) ?: return ""
        val minutes = local.mod(DAY_MILLIS) / 60_000
        val hour = (minutes / 60).toInt()
        val h12 = if (hour % 12 == 0) 12 else hour % 12
        return "${if (hour < 12) "오전" else "오후"} $h12:${(minutes % 60).toString().padStart(2, '0')}"
    }

    /** 날짜 구분선: "오늘" · "어제" · "10월 27일". */
    fun dayLabel(day: Long, today: Long = today()): String = when (day) {
        today -> "오늘"
        today - 1 -> "어제"
        else -> {
            val (_, month, date) = civil(day)
            "${month}월 ${date}일"
        }
    }

    /** "12월 14일 23:10"(KST, 24시간). 못 읽으면 null. */
    fun monthDayClock(createdAt: String): String? {
        val local = local(createdAt) ?: return null
        val (_, month, date) = civil(local.floorDiv(DAY_MILLIS))
        val minutes = local.mod(DAY_MILLIS) / 60_000
        return "${month}월 ${date}일 ${(minutes / 60).toString().padStart(2, '0')}:${(minutes % 60).toString().padStart(2, '0')}"
    }

    fun today(): Long = (Clock.System.now().toEpochMilliseconds() + KST_MILLIS).floorDiv(DAY_MILLIS)

    private fun local(createdAt: String): Long? =
        runCatching { Instant.parse(createdAt).toEpochMilliseconds() + KST_MILLIS }.getOrNull()

    /** 날짜 번호 → (년, 월, 일). Howard Hinnant의 civil_from_days. */
    private fun civil(day: Long): Triple<Long, Int, Int> {
        val z = day + 719_468
        val era = z.floorDiv(146_097L)
        val doe = z - era * 146_097
        val yoe = (doe - doe / 1_460 + doe / 36_524 - doe / 146_096) / 365
        val doy = doe - (365 * yoe + yoe / 4 - yoe / 100)
        val mp = (5 * doy + 2) / 153
        val d = (doy - (153 * mp + 2) / 5 + 1).toInt()
        val m = (if (mp < 10) mp + 3 else mp - 9).toInt()
        return Triple(yoe + era * 400 + if (m <= 2) 1 else 0, m, d)
    }
}
