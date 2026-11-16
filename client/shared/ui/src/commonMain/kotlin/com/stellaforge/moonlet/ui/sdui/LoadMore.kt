package com.stellaforge.moonlet.ui.sdui

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.runtime.snapshotFlow
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.core.ui.UiScreen
import com.stellaforge.moonlet.ui.theme.Space
import kotlinx.serialization.json.JsonObject

/**
 * 본문 줄의 LazyColumn key(렌더러 21, AR-41): 서버 key, 없거나 겹치면 `#<번호>`(서버 key는 #으로 시작하지 않는다).
 * key로 그리면 위에 줄이 끼어도 보던 줄이 제자리에 있고, 줄마다의 상태(펼침 등)가 다른 줄로 옮겨 가지 않는다.
 */
internal fun bodyKeys(body: List<JsonObject>): List<String> {
    val seen = HashSet<String>()
    return body.mapIndexed { i, node -> node.str("key")?.takeIf { !it.startsWith("#") && seen.add(it) } ?: "#$i" }
}

/** 이어 받기를 부르는 자리(화면이 앵커를 잡은 뒤 RenderScope.loadMore로 넘긴다). 없으면 load_more는 fallback을 그린다. */
internal val LocalLoadMore = staticCompositionLocalOf<((JsonObject) -> Unit)?> { null }

/** 보던 줄: 그 줄의 key · 목록 위에서의 자리(px). */
private class Anchor(val key: String, val offset: Int)

/** [params]가 [screen] params에 다 담겼나 — 이어 받은 응답이 왔나. */
private fun arrived(params: Map<String, String>, screen: UiScreen) = params.all { (k, v) -> screen.params[k] == v }

/**
 * 화면의 load_more 줄(본문 줄만 본다)을 지켜본다:
 *  - 그 줄이 한 번 화면 밖에 있다가 보이면 이어 받는다 — 처음 열 때 한꺼번에 그려진 것으로는 부르지 않는다(대화는 맨 아래부터 열린다).
 *  - 받는 동안 load_more 아래 보이는 줄을 모두 앵커로 계속 적어 두고(그사이 사람이 더 올려도 마지막 자리), 새 params가 담긴 화면이 오면
 *    그중 새 화면에 남은 첫 줄을 같은 자리로 되돌린다(위에 옛 대화가 붙어도 보던 줄이 튀지 않게 — 집주인 지적 LEADER-612).
 *    load_more 바로 아래 줄은 페이지 경계라 옛 대화가 붙으면 key가 사라지거나 바뀐다(첫 시각 구분선 time:, 도구 묶음 tools:<첫 번호>) —
 *    그 줄 하나만 적으면 되돌리지 못해 화면이 맨 위에 남았다(집주인 지적 LEADER-628).
 *    한 화면에 다 들어가던 짧은 대화는 아래에 더 내릴 것이 없어 맨 아래에서 멈춘다 — 보던 줄은 모두 그대로 보인다.
 * 돌려준 함수는 [LocalLoadMore]로 load_more 노드 버튼에도 준다.
 * [items]는 LazyColumn 항목 key 차례다 — 전폭 목록을 줄마다 펴면 본문 번호와 항목 번호가 다르다(#600).
 */
@Composable
internal fun rememberLoadMore(
    screen: UiScreen, body: List<JsonObject>, keys: List<String>, items: List<String>, listState: LazyListState, scope: RenderScope,
): ((JsonObject) -> Unit)? {
    val load = scope.loadMore ?: return null
    val latest by rememberUpdatedState(screen)
    val more = body.indexOfFirst { it.type == "load_more" }.takeIf { it >= 0 }
    val moreKey = more?.let { keys[it] }
    val node = more?.let { body[it] }
    // load_more 줄의 항목 번호(없으면 -1)
    val moreAt by rememberUpdatedState(moreKey?.let { items.indexOf(it) } ?: -1)
    // 기다리는 응답이 담을 params(없으면 기다리지 않음)와 그동안 적은 앵커
    var pending by remember(listState) { mutableStateOf<Map<String, String>?>(null) }
    val anchor = remember(listState) { arrayOfNulls<List<Anchor>>(1) }
    val trigger: (JsonObject) -> Unit = remember(listState, load) {
        { node ->
            pending = latest.params + node.obj("params")?.mapNotNull { (k, v) -> v.text?.let { k to it } }?.toMap().orEmpty()
            load(node)
        }
    }
    LaunchedEffect(listState) {
        snapshotFlow {
            val want = pending
            // 응답이 온 뒤의 배치(위에 줄이 붙어 밀린 자리)는 적지 않는다 — 화면 상태가 배치보다 먼저 바뀐다
            if (want == null || arrived(want, latest)) return@snapshotFlow null
            val at = moreAt
            listState.layoutInfo.visibleItemsInfo
                .filter { it.index > at && (it.key as? String)?.startsWith("#") == false }
                .map { Anchor(it.key as String, it.offset) }
                .takeIf { it.isNotEmpty() }
        }.collect { if (it != null) anchor[0] = it }
    }
    if (moreKey != null && node != null) LaunchedEffect(listState, moreKey, node) {
        var hidden = false
        snapshotFlow {
            val shown = listState.layoutInfo.visibleItemsInfo
            if (shown.isEmpty()) null else shown.any { it.key == moreKey }
        }.collect { visible ->
            when (visible) {
                null -> {}
                false -> hidden = true
                true -> if (hidden && scope.moreLoading() == null) {
                    hidden = false
                    trigger(node)
                }
            }
        }
    }
    // 새 params가 담긴 화면이 왔으면 앵커 줄을 부르기 전 자리로 되돌린다
    LaunchedEffect(screen) {
        val want = pending ?: return@LaunchedEffect
        if (!arrived(want, screen)) return@LaunchedEffect
        pending = null
        val seen = anchor[0] ?: return@LaunchedEffect
        anchor[0] = null
        val a = seen.firstOrNull { it.key in items } ?: return@LaunchedEffect
        val index = items.indexOf(a.key)
        // 음수 어긋남 = 그 줄이 화면 위에서 그만큼 아래(Compose LazyList는 음수를 받는다)
        listState.scrollToItem(index, -a.offset)
    }
    return trigger
}

/**
 * 노드 load_more(렌더러 21) `{key, params, label, fallback}`: 그 줄이 보이면 화면이 같은 화면 안에서 이어 받는다([rememberLoadMore]).
 * 줄 자체는 [label] 글 버튼(누르면 바로 이어 받음 — 한 화면에 다 들어와 스크롤할 수 없을 때), 받는 동안은 작은 스피너.
 * 이어 받을 수 없는 자리(시험·스냅샷·시트)는 fallback을 그린다.
 */
@Composable
internal fun UiLoadMore(node: JsonObject, scope: RenderScope, modifier: Modifier) {
    val load = LocalLoadMore.current
    if (load == null) {
        node.obj("fallback")?.let { UiNode(it, scope, modifier) }
        return
    }
    Box(modifier.fillMaxWidth().padding(vertical = Space.XS).testTag("load-more"), contentAlignment = Alignment.Center) {
        if (scope.moreLoading() == node.str("key")) CircularProgressIndicator(Modifier.size(20.dp), strokeWidth = 2.dp)
        else TextButton(onClick = { load(node) }) { Text(node.str("label") ?: node.obj("fallback")?.str("label") ?: "더 보기") }
    }
}
