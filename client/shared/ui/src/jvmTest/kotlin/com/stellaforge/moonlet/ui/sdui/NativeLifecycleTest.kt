package com.stellaforge.moonlet.ui.sdui

import androidx.compose.runtime.Composable
import androidx.compose.ui.text.input.TextFieldValue
import androidx.lifecycle.ViewModel
import androidx.lifecycle.ViewModelProvider
import androidx.lifecycle.viewModelScope
import androidx.lifecycle.viewmodel.initializer
import androidx.lifecycle.viewmodel.viewModelFactory
import com.stellaforge.moonlet.core.griffin.GriffinRepository
import com.stellaforge.moonlet.core.griffin.GriffinView
import com.stellaforge.moonlet.core.griffin.OpResult
import com.stellaforge.moonlet.core.model.Menu
import com.stellaforge.moonlet.core.network.MoonletApi
import com.stellaforge.moonlet.core.ui.ServerUiRepository
import com.stellaforge.moonlet.ui.AccountStores
import com.stellaforge.moonlet.ui.griffin.GriffinNative
import com.stellaforge.moonlet.ui.griffin.GriffinSession
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNotSame
import kotlin.test.assertSame
import kotlin.test.assertTrue
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.awaitCancellation
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeout
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive

/**
 * 화면 스택의 앱 화면 수명(#582):
 * - 스택에서 빠진 화면(뒤로 · 탭 첫 화면으로 · 그 자리에서 바꿈)은 제 조회를 멈춘다. 이미 누른 보내기는 메뉴 스택 수명이라 응답까지 간다.
 * - 새 세션 → 대화는 바뀐 화면에 알려(목록에 줄 얹기) 넘겨줄 것을 남기고, 대화가 열린 뒤에야 새 세션 화면을 끝낸다.
 * - 계정이 바뀌면 앞 계정의 메뉴 스택을 모두 버린다.
 * 그리핀 메뉴 스택(앱 화면)은 SDUI로 받지 않으니 서버가 없어도 쌓인다.
 */
class NativeLifecycleTest {
    private fun repo() = ServerUiRepository(MoonletApi("http://127.0.0.1:9", tokenProvider = { null }))

    private suspend fun until(check: () -> Boolean) = withTimeout(10_000) {
        while (!withContext(Dispatchers.Main) { check() }) delay(20)
    }

    private fun cmd(type: String, route: String? = null, vararg params: Pair<String, String>) = JsonObject(buildMap {
        put("type", JsonPrimitive(type))
        route?.let { put("route", JsonPrimitive(it)) }
        if (params.isNotEmpty()) put("params", JsonObject(params.associate { (k, v) -> k to JsonPrimitive(v) }))
    })

    /** 받기는 끝나지 않고(취소될 때까지), 보내기는 [gate]가 열리면 끝나는 그리핀 데이터. */
    private class Repo : GriffinRepository {
        val gate = CompletableDeferred<Unit>()
        var viewCancelled = false
        var sent = 0
        override suspend fun view(sid: Int, pages: Int, since: Int?): GriffinView = try {
            awaitCancellation()
        } finally {
            viewCancelled = true
        }

        override suspend fun op(sid: Int, name: String, args: JsonObject): OpResult {
            gate.await()
            if (name == "send") sent++
            return OpResult()
        }
    }

    @Test
    fun poppedScreenStopsLookupsButKeepsAcceptedSend() = runBlocking {
        val vm = withContext(Dispatchers.Main) { menuStack(repo(), Menu.GRIFFIN) }
        withContext(Dispatchers.Main) { vm.open("admin.cc/session", mapOf("s" to "3")) }
        until { vm.stack.size == 2 }
        val data = Repo()
        val (entry, lookup) = withContext(Dispatchers.Main) {
            val entry = vm.current
            val s = GriffinSession(data, 3, entry.scope(vm.viewModelScope), work = vm.viewModelScope)
            val lookup = entry.scope(vm.viewModelScope).launch { s.load() }
            s.text = TextFieldValue("README 읽어 줘")
            s.send()
            entry to lookup
        }
        withContext(Dispatchers.Main) { vm.back() }
        until { lookup.isCancelled && data.viewCancelled }
        assertFalse(entry in vm.stack)
        // 보내기는 화면이 빠져도 서버 응답까지 간다 — 앱에서 끊으면 서버가 받은 일은 그대로인데 결과만 잃는다
        data.gate.complete(Unit)
        until { data.sent == 1 }
        assertEquals(1, vm.stack.size, "늦은 응답이 스택을 옮기지 않는다")
    }

    @Test
    fun tabRootEndsStackedScreensOnly() = runBlocking {
        val vm = withContext(Dispatchers.Main) { menuStack(repo(), Menu.GRIFFIN) }
        withContext(Dispatchers.Main) { vm.open("admin.cc/repo", mapOf("r" to "1")) }
        until { vm.stack.size == 2 }
        withContext(Dispatchers.Main) { vm.open("admin.cc/session", mapOf("s" to "3")) }
        until { vm.stack.size == 3 }
        val jobs = withContext(Dispatchers.Main) { vm.stack.map { e -> e.scope(vm.viewModelScope).launch { awaitCancellation() } } }
        withContext(Dispatchers.Main) { vm.toRoot() }
        until { jobs.drop(1).all { it.isCancelled } }
        assertTrue(jobs.first().isActive, "첫 화면은 남는다")
        assertTrue(withContext(Dispatchers.Main) { vm.viewModelScope.coroutineContext[Job]!!.isActive })
    }

    private class Fake : NativeScreen {
        var replacedBy: Pair<NativeKind?, List<NativeScreen>>? = null

        @Composable
        override fun Content(chrome: NativeChrome) = Unit

        override fun replacedBy(next: NativeKind?, peers: List<NativeScreen>) {
            replacedBy = next to peers
        }
    }

    @Test
    fun swapInPlaceTellsTheNewScreenAndEndsItAfterOpening() = runBlocking {
        val vm = withContext(Dispatchers.Main) { menuStack(repo(), Menu.GRIFFIN) }
        withContext(Dispatchers.Main) { vm.open("admin.cc/repo", mapOf("r" to "1")) }
        until { vm.stack.size == 2 }
        withContext(Dispatchers.Main) { vm.open("admin.cc/new", mapOf("r" to "1")) }
        until { vm.stack.size == 3 }
        val list = Fake()
        val new = Fake()
        val (newEntry, newJob) = withContext(Dispatchers.Main) {
            vm.stack[1].native { list }
            val e = vm.current
            e.native { new }
            e to e.scope(vm.viewModelScope).launch { awaitCancellation() }
        }
        withContext(Dispatchers.Main) { vm.run(listOf(cmd("back"), cmd("navigate", "admin.cc/session", "s" to "5")), origin = newEntry) }
        until { vm.current.route == "admin.cc/session" }
        val (next, peers) = new.replacedBy!!
        assertEquals(GriffinNative.Session(5), next)
        assertEquals(listOf<NativeScreen>(list), peers, "스택에 남은 앱 화면(목록)에 줄을 얹게 넘긴다")
        assertSame(newEntry, vm.current.replaced, "대화는 바꾼 화면을 안다 — 말풍선·초안을 이어 받는다")
        assertSame(new, vm.current.replaced?.native)
        until { newJob.isCancelled }
    }

    private class Probe : ViewModel() {
        var cleared = false
        override fun onCleared() {
            cleared = true
        }
    }

    @Test
    fun accountChangeDropsTheMenuStacks() {
        val stores = AccountStores()
        val factory = viewModelFactory { initializer { Probe() } }
        val first = stores.of(1)
        val probe = ViewModelProvider.create(first, factory)[Probe::class]
        assertSame(first, stores.of(1), "같은 계정이면(화면 회전 등) 그대로")
        assertFalse(probe.cleared)
        val out = stores.of(null)
        assertTrue(probe.cleared, "로그아웃하면 앞 계정의 메뉴 스택을 버린다")
        assertNotSame(first, out)
        val other = stores.of(2)
        assertNotSame(out, other)
        assertNotSame(probe, ViewModelProvider.create(other, factory)[Probe::class], "다른 계정은 새 메뉴 스택")
    }
}
