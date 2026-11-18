package com.stellaforge.moonlet.ui.components

import androidx.compose.foundation.Image
import androidx.compose.foundation.layout.size
import androidx.compose.material3.IconButton
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.graphics.vector.addPathNodes
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp

/**
 * 노바(Nova — Moonlet 메뉴마다 붙는 AI 도우미, 집주인 지시 LEADER-889 · 설계 UX-232) 공통 부품. docs/design-system.md "노바".
 *
 * - [NovaGlyph]: Moonlet이 직접 그린 노바 문양(가운데 별 + 긴 빛줄기 넷 + 짧은 빛줄기 넷, 신성이 터지는 모양).
 *   남의 상표 로고(Amazon Nova)를 그대로 옮기지 않는다 — 색만 UX 토큰 그라데이션(#7B3FF6 → #D63CF2 → #F4506C, 왼위→오른아래).
 *   **테마 색으로 물들이지 않는다** — 라이트·다크 같은 색. 빛·반짝임 효과 없음(UP-271 E0).
 * - [NovaButton]: 앱 바 아이콘 버튼(문양 24dp, 누름 48dp). 누르면 늘 그 메뉴의 노바 새 대화. 노출은 메뉴가 자기 화면에 이 버튼을 직접 넣는 것으로 정한다(공통 토글 없음).
 */

/** 노바 그라데이션(UX 토큰): 왼위 보라 → 가운데 분홍 → 오른아래 산호. 노바 전용 색 토큰은 이 하나다. */
val NovaGradientStops: Array<Pair<Float, Color>> = arrayOf(
    0f to Color(0xFF7B3FF6),
    0.55f to Color(0xFFD63CF2),
    1f to Color(0xFFF4506C),
)

/**
 * 문양 조각들(24×24 뷰포트). 겹치는 곳에 구멍이 나지 않게 조각마다 따로 칠한다.
 * 가운데 원(반지름 3) · 위아래좌우 긴 빛줄기 넷 · 대각선 짧은 빛줄기 넷.
 */
private val NOVA_PARTS = listOf(
    "M12 8.6a3.4 3.4 0 1 1 0 6.8a3.4 3.4 0 1 1 0-6.8z",
    "M12 1L14 9.2L10 9.2z",
    "M12 23L10 14.8L14 14.8z",
    "M23 12L14.8 14L14.8 10z",
    "M1 12L9.2 10L9.2 14z",
    "M18 6L14.97 11.01L12.99 9.03z",
    "M18 18L12.99 14.97L14.97 12.99z",
    "M6 18L9.03 12.99L11.01 14.97z",
    "M6 6L11.01 9.03L9.03 11.01z",
)

/** 노바 문양(24×24 뷰포트). 그릴 때는 [NovaMark](물들이지 않음)로. */
val NovaGlyph: ImageVector = ImageVector.Builder("NovaGlyph", 24.dp, 24.dp, 24f, 24f).apply {
    // 벡터 그림의 브러시는 뷰포트 좌표다 — 조각마다 같은 그라데이션(왼위 → 오른아래)
    val fill = Brush.linearGradient(*NovaGradientStops, start = Offset(5f, 5f), end = Offset(19f, 19f))
    NOVA_PARTS.forEach { addPath(pathData = addPathNodes(it), fill = fill) }
}.build()

/** 문양 하나(기본 24dp). 테마 색으로 tint하지 않는 Image라 라이트·다크 같은 색이다. */
@Composable
fun NovaMark(modifier: Modifier = Modifier, size: Dp = 24.dp) {
    Image(NovaGlyph, contentDescription = null, modifier = modifier.size(size).testTag("nova-glyph"))
}

/** 서버 화면 데이터의 문양 이름(`glyph`) → 앱 바 제목 앞 문양. 모르는 이름은 null(그리지 않는다). */
fun glyphNamed(name: String?): ImageVector? = if (name == "nova") NovaGlyph else null

/** 노바 새 대화를 여는 route(그리핀 새 대화 화면을 그대로 쓴다 — 소속 nova · 대상 = 메뉴 키). */
const val NOVA_NEW_ROUTE = "admin.cc/new"

/** 노바 새 대화의 params. */
fun novaParams(menu: String): Map<String, String> = mapOf("scope" to "nova", "target" to menu)

/**
 * 앱 바 [노바] 버튼(문양 24dp · 누름 48dp, 다른 앱 바 아이콘과 같은 IconButton 상태 표현). 누르면 늘 [menu]의 노바 새 대화를 [onOpen]으로 연다
 * — 대화는 첫 메시지를 보낼 때 생긴다. 메뉴 화면이 자기 앱 바 [⋮] 바로 왼쪽에 직접 넣는다(예: 그리핀 홈 `NovaButton("admin.cc", onOpen)`).
 */
@Composable
fun NovaButton(menu: String, onOpen: (String, Map<String, String>) -> Unit, modifier: Modifier = Modifier) {
    IconButton(onClick = { onOpen(NOVA_NEW_ROUTE, novaParams(menu)) }, modifier = modifier.testTag("nova-button")) {
        Image(NovaGlyph, contentDescription = "노바에게 묻기", modifier = Modifier.size(24.dp))
    }
}
