package com.stellaforge.moonlet.ui.sdui

import androidx.compose.runtime.Composable
import androidx.compose.runtime.key
import com.stellaforge.moonlet.ui.components.SwipeRow
import kotlinx.serialization.json.JsonObject

/**
 * list_item `swipe`(렌더러 13, DV-484): 줄을 왼쪽으로 끝까지 밀면 명령을 실행한다. 민 자리 뒤에는 아이콘·글이 보인다.
 * 모양·우클릭 메뉴는 공용 부품 [SwipeRow](그리핀 네이티브 목록과 같다, DV-877). 되돌리기는 명령 결과(서버 toast의 [되돌리기])가 맡는다.
 */
@Composable
internal fun SwipeAction(swipe: JsonObject?, scope: RenderScope, content: @Composable () -> Unit) {
    if (swipe == null || swipe.commands("action").isEmpty()) return content()
    // 줄마다 따로 기억한다: 밀어 보관한 줄이 빠지면 아래 줄이 그 자리에 오는데, 민 상태를 물려받지 않게.
    key(swipe.toString()) {
        val press = rememberPress(scope)
        val commands = swipe.commands("action")
        SwipeRow(swipe.str("label").orEmpty(), swipe.obj("icon")?.let { { UiNode(it, scope) } }, { press.click(commands) }, content)
    }
}
