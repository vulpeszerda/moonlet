package com.stellaforge.moonlet.core.messaging

import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.serialization.Serializable
import kotlin.time.Clock
import kotlin.time.ExperimentalTime

/**
 * 서버가 `GET /api/notices`로 주는 작업 알림 하나의 상태(issue #589). 푸시의 `rev`·`expires`와 같은 값이다.
 * kind = notice | tf_ask, tag = 푸시 tag(tf_ask는 티켓 번호), state = active | read | resolved, 시각은 밀리초.
 */
@Serializable
data class NoticeState(val kind: String, val tag: String, val state: String, val rev: Long, val expires: Long)

/**
 * 기기 알림(작업 알림·tf 의견 요청)의 tag마다 가장 큰 rev와 그때 떠 있어야 하는지를 기억한다(issue #589).
 *
 * 만들기·지우기 푸시와 서버 조회가 중복·역순으로 와도 rev가 가장 큰 것만 따르므로 같은 최종 상태가 된다 —
 * 지운 뒤 늦게 온 옛 만들기는 띄우지 않고, 새 만들기 뒤에 늦게 온 옛 지우기는 지우지 않는다.
 * 기억은 그 tag의 expires(+여유)까지만 둔다: 그보다 늦게 온 옛 푸시는 expires가 더 일러 만료로 걸러진다.
 * rev가 없는 푸시(옛 서버)는 지금처럼 그대로 띄우고 지운다. key는 플랫폼 알림 tag([key])다.
 */
@OptIn(ExperimentalTime::class)
class NoticeLedger(private val store: DedupStore, private val now: () -> Long = { Clock.System.now().toEpochMilliseconds() }) {
    private class Entry(val rev: Long, val active: Boolean, val expires: Long)

    private val mutex = Mutex()
    private var entries: MutableMap<String, Entry>? = null

    /** 만들기·바꾸기 푸시가 왔다. 띄울 것이면 true. */
    suspend fun admit(key: String, rev: Long?, expires: Long?): Boolean = mutex.withLock {
        if (rev == null) return@withLock true
        val until = expires ?: (now() + DEFAULT_TTL_MS)
        if (now() >= until) return@withLock false
        update(key, rev, true, until)
    }

    /** 지우기 푸시가 왔다. 떠 있는 알림을 지울 것이면 true. */
    suspend fun clear(key: String, rev: Long?, expires: Long?): Boolean = mutex.withLock {
        if (rev == null) return@withLock true
        update(key, rev, false, expires ?: (now() + DEFAULT_TTL_MS))
    }

    /** 서버 조회 결과로 맞춘다(앱 시작·복귀 — 놓친 지우기 푸시). 지울 알림 key를 돌려준다. 떠 있어야 할 것을 새로 띄우지는 않는다. */
    suspend fun reconcile(states: List<NoticeState>): List<String> = mutex.withLock {
        states.sortedBy { it.rev }.mapNotNull { s ->
            val active = s.state == ACTIVE
            key(s.kind, s.tag).takeIf { update(it, s.rev, active, s.expires) && !active }
        }
    }

    /** 더 새 소식이면 기억하고 true. 이미 같은·더 큰 rev를 봤으면 false. */
    private fun update(key: String, rev: Long, active: Boolean, expires: Long): Boolean {
        val map = load()
        val seen = map[key]
        if (seen != null && seen.rev >= rev) return false
        map[key] = Entry(rev, active, expires)
        save(map)
        return true
    }

    private fun load(): MutableMap<String, Entry> = entries ?: store.load().mapNotNull { line ->
        val parts = line.split('\t')
        if (parts.size != 4) return@mapNotNull null
        val rev = parts[1].toLongOrNull() ?: return@mapNotNull null
        val expires = parts[3].toLongOrNull() ?: return@mapNotNull null
        parts[0] to Entry(rev, parts[2] == "1", expires)
    }.toMap(LinkedHashMap()).also { entries = it }

    private fun save(map: MutableMap<String, Entry>) {
        val cutoff = now() - KEEP_AFTER_EXPIRY_MS
        map.entries.removeAll { it.value.expires < cutoff }
        store.save(map.map { (k, e) -> "$k\t${e.rev}\t${if (e.active) 1 else 0}\t${e.expires}" })
    }

    companion object {
        const val ACTIVE = "active"
        const val TF_ASK = "tf_ask"

        /** 서버 NOTICE_TTL_MS와 같다 — expires가 빠진 푸시에만 쓴다. */
        private const val DEFAULT_TTL_MS = 3L * 24 * 3600 * 1000

        /** 기기와 서버 시계가 조금 달라도 만료 전에 기억을 지우지 않게 */
        private const val KEEP_AFTER_EXPIRY_MS = 24L * 3600 * 1000

        /** 플랫폼 알림 tag — Android MessageNotifier가 띄우는 tag와 같다. */
        fun key(kind: String, tag: String): String = if (kind == TF_ASK) "tf:$tag" else "notice:$tag"
    }
}
