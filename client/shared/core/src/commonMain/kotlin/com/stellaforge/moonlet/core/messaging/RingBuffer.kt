package com.stellaforge.moonlet.core.messaging

/**
 * 고정 크기 링버퍼. 꽉 차면 가장 오래된 항목을 덮어쓴다.
 * 최근 [capacity]개의 메시지 ID만 기억하면 중복 판정에 충분하다(같은 메시지가 웹소켓·FCM으로
 * 겹쳐 오는 간격은 길어야 수 초~수 분이다).
 */
class RingBuffer(val capacity: Int) {
    init {
        require(capacity > 0)
    }

    private val slots = arrayOfNulls<String>(capacity)
    private var head = 0 // 다음에 쓸 위치
    private val members = HashSet<String>(capacity * 2)

    val size: Int get() = members.size

    operator fun contains(id: String): Boolean = id in members

    /** 추가하고, 밀려난 항목이 있으면 돌려준다. 이미 있으면 아무것도 하지 않는다. */
    fun add(id: String): String? {
        if (id in members) return null
        val evicted = slots[head]
        if (evicted != null) members.remove(evicted)
        slots[head] = id
        members.add(id)
        head = (head + 1) % capacity
        return evicted
    }

    /** 오래된 것부터 순서대로. */
    fun toList(): List<String> = (0 until capacity).mapNotNull { slots[(head + it) % capacity] }

    companion object {
        /** 저장해 둔 순서대로 다시 채운다. 용량이 줄었으면 최근 것만 남는다. */
        fun of(capacity: Int, idsOldestFirst: List<String>): RingBuffer =
            RingBuffer(capacity).apply { idsOldestFirst.forEach { add(it) } }
    }
}
