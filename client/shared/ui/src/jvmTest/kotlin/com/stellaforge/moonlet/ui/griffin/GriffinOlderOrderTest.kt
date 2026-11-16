package com.stellaforge.moonlet.ui.griffin

import com.stellaforge.moonlet.core.griffin.GriffinRepository
import com.stellaforge.moonlet.core.griffin.GriffinView
import com.stellaforge.moonlet.core.griffin.OpResult
import com.stellaforge.moonlet.core.network.ApiException
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.serialization.json.JsonObject

/**
 * 대화 [이전 보기]와 알림 갱신이 겹칠 때(#583): 옛 쪽수의 갱신이 먼저 끝나 화면을 바꿔도 [이전 보기]가 실패하면 쪽수를 되돌린다 —
 * 다음 받기가 늘린 쪽수로 전체를 다시 받지 않고 보던 쪽수의 바뀐 줄만 받는다. 성공하면 늘린 쪽수가 남는다.
 */
class GriffinOlderOrderTest {
    private class Repo : GriffinRepository {
        class Call(val pages: Int, val since: Int?, val reply: CompletableDeferred<GriffinView> = CompletableDeferred())
        val calls = mutableListOf<Call>()
        override suspend fun view(sid: Int, pages: Int, since: Int?): GriffinView =
            Call(pages, since).also { calls += it }.reply.await()
        override suspend fun op(sid: Int, name: String, args: JsonObject) = OpResult()
    }

    private fun view(pages: Int, seq: Int) = GriffinView(id = 3, title = "세션", more = true, pages = pages, seq = seq)

    @Test
    fun failedOlderAfterOverlappingRefreshRestoresThePageCount() {
        val repo = Repo()
        val scope = CoroutineScope(Dispatchers.Unconfined)
        val session = GriffinSession(repo, 3, scope)
        scope.launch { session.load() }
        repo.calls[0].reply.complete(view(1, 5))

        // 알림 갱신(옛 쪽수 1)이 도는 동안 [이전 보기]를 누른다 → 갱신이 먼저 끝나 화면이 바뀐다 → [이전 보기]는 실패
        scope.launch { session.load() }
        assertEquals(1, repo.calls[1].pages)
        session.loadMore()
        assertTrue(session.loadingMore)
        repo.calls[1].reply.complete(view(1, 6))
        assertEquals(2, repo.calls[2].pages, "[이전 보기]는 늘린 쪽수로 받는다")
        repo.calls[2].reply.completeExceptionally(ApiException(503, "연결 실패"))
        assertFalse(session.loadingMore)

        scope.launch { session.load() }
        assertEquals(1, repo.calls[3].pages, "실패하면 쪽수를 되돌린다")
        assertEquals(6, repo.calls[3].since, "보던 쪽수의 바뀐 줄만")
        repo.calls[3].reply.complete(view(1, 6))

        // 다시 누르면 받고, 받은 쪽수가 남는다
        session.loadMore()
        repo.calls[4].reply.complete(view(2, 7))
        assertFalse(session.loadingMore)
        scope.launch { session.load() }
        assertEquals(2, repo.calls[5].pages)
        assertEquals(7, repo.calls[5].since)
    }
}
