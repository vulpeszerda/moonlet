package com.stellaforge.moonlet.ui.griffin

import androidx.compose.ui.text.input.TextFieldValue
import com.stellaforge.moonlet.core.griffin.ChatItem
import com.stellaforge.moonlet.core.griffin.GriffinRepository
import com.stellaforge.moonlet.core.griffin.GriffinView
import com.stellaforge.moonlet.core.griffin.OpResult
import com.stellaforge.moonlet.core.griffin.Waiting
import com.stellaforge.moonlet.core.griffin.WaitingItem
import com.stellaforge.moonlet.core.network.ApiException
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonPrimitive

/**
 * 보낸 말이 화면에 두 번 뜨던 것(집주인 지시 LEADER-775). 서버는 한 번만 저장했는데 앱이 띄운 말풍선이 서버 줄 옆에 남았다.
 * 가짜 서버는 send를 받으면 엔진처럼 cid를 실은 내 말 줄을 저장한다 — 그 뒤 응답을 잃거나(망 끊김), 다음 받기가 실패하는 경우를 흉내 낸다.
 */
class GriffinSendTest {
    private class Server : GriffinRepository {
        val rows = mutableListOf(ChatItem("ev:1", "answer"))
        var waiting: List<WaitingItem> = emptyList()
        var busy = false
        val cids = mutableListOf<String>()
        var loseReply = false
        var failViews = 0
        var duringSend: suspend () -> Unit = {}

        override suspend fun view(sid: Int, pages: Int, since: Int?): GriffinView {
            if (failViews > 0) { failViews--; throw ApiException(0, "서버에 연결할 수 없습니다") }
            return GriffinView(id = sid, seq = rows.size, items = rows.toList(), waiting = waiting.takeIf { it.isNotEmpty() }?.let { Waiting(it) })
        }

        override suspend fun op(sid: Int, name: String, args: JsonObject): OpResult {
            val cid = args["cid"]?.jsonPrimitive?.content
            if (cid == null || cid !in cids) { // 엔진: 같은 cid는 한 번만(cid 없는 옛 앱은 매번)
                cids += cid ?: ""
                val text = args["text"]!!.jsonPrimitive.content
                if (busy) waiting = waiting + WaitingItem(waiting.size + 1, text, cid = cid)
                else rows += ChatItem("ev:${rows.size + 1}", "user", text = text, cid = cid)
            }
            duringSend()
            if (loseReply) throw ApiException(0, "서버에 연결할 수 없습니다 (timeout)")
            return OpResult()
        }
    }

    private fun session(server: Server) = GriffinSession(server, 1, CoroutineScope(Dispatchers.Unconfined)).also { runBlocking { it.load() } }

    private fun GriffinSession.say(t: String) {
        text = TextFieldValue(t)
        send()
    }

    private fun GriffinSession.mine() = view!!.items.count { it.type == "user" } + (view!!.waiting?.items?.size ?: 0) + pending.size

    @Test
    fun lostReplyLeavesNoFailedBubbleBesideTheServerRow() {
        val server = Server().apply { loseReply = true }
        val s = session(server)
        s.say("응답을 잃은 말")
        assertEquals(1, server.cids.size, "서버는 한 번 저장")
        assertTrue(s.pending.isEmpty(), "서버 줄이 왔으니 '보내지 못했어요' 말풍선은 걷힌다: ${s.pending}")
        assertEquals(1, s.mine(), "화면에 한 번만")
    }

    @Test
    fun lostReplyAndOfflineKeepsFailedBubbleUntilTheRowArrives() {
        val server = Server().apply { loseReply = true }
        val s = session(server)
        server.failViews = 1 // send 뒤 받기도 망이 끊겨 실패
        s.say("망이 끊긴 채 보낸 말")
        assertTrue(s.pending.single().failed, "아직 서버 줄을 못 받았으면 실패 말풍선으로 둔다")
        runBlocking { s.load() } // 망이 돌아옴(알림·refresh)
        assertTrue(s.pending.isEmpty())
        assertEquals(1, s.mine())
    }

    @Test
    fun resendAfterLostReplyIsNotStoredTwice() {
        val server = Server().apply { loseReply = true }
        val s = session(server)
        server.failViews = 1
        s.say("다시 보낼 말")
        val key = s.pending.single().key
        server.loseReply = false
        s.resend(key) // 서버는 이미 받았다 — 같은 cid라 또 넣지 않는다
        assertEquals(1, server.rows.count { it.type == "user" })
        assertTrue(s.pending.isEmpty())
    }

    @Test
    fun rowFetchedDuringSendRemovesTheBubbleEvenIfTheNextFetchFails() {
        val server = Server()
        val s = session(server)
        // send 처리 중 웹소켓 알림 → 받기가 서버 줄을 먼저 가져오고, send 뒤의 받기는 실패한다(후보 2·3)
        server.duringSend = { s.load(); server.failViews = 1 }
        s.say("알림이 먼저 온 말")
        assertTrue(s.pending.isEmpty(), "${s.pending}")
        assertEquals(1, s.mine())
    }

    @Test
    fun queuedSendIsMatchedInTheServerQueue() {
        val server = Server().apply { busy = true }
        val s = session(server)
        server.duringSend = { s.load(); server.failViews = 1 }
        s.say("답하는 중에 보낸 말")
        assertTrue(s.pending.isEmpty(), "${s.pending}")
        assertEquals(listOf("답하는 중에 보낸 말"), s.view!!.waiting!!.items.map { it.text })
        assertEquals(1, s.mine())
    }

    @Test
    fun oldServerWithoutCidStillClearsAfterAcceptance() {
        val server = object : GriffinRepository {
            var rows = listOf(ChatItem("ev:1", "answer"))
            override suspend fun view(sid: Int, pages: Int, since: Int?) = GriffinView(id = sid, seq = rows.size, items = rows)
            override suspend fun op(sid: Int, name: String, args: JsonObject): OpResult {
                rows = rows + ChatItem("ev:2", "user", text = args["text"]!!.jsonPrimitive.content)
                return OpResult()
            }
        }
        val s = GriffinSession(server, 1, CoroutineScope(Dispatchers.Unconfined)).also { runBlocking { it.load() } }
        s.say("옛 서버")
        assertTrue(s.pending.isEmpty())
    }
}
