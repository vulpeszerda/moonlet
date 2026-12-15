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
 * - [NovaGlyph]: Amazon Nova 로고 그대로(LEADER-919 — 같은 모양·같은 색). LobeHub `@lobehub/icons-static-svg` `icons/nova-color.svg`의
 *   패스·그라데이션을 옮겼다. **테마 색으로 물들이지 않는다** — 라이트·다크 같은 색. 빛·반짝임 효과 없음(UP-271 E0).
 * - [NovaButton]: 앱 바 아이콘 버튼(문양 24dp, 누름 48dp). 누르면 늘 그 메뉴의 노바 새 대화. 노출은 메뉴가 자기 화면에 이 버튼을 직접 넣는 것으로 정한다(공통 토글 없음).
 */

/** 로고 그라데이션(원본 그대로): 오른아래 주황 → 가운데 분홍 → 왼위 보라. 노바 전용 색 토큰은 이 하나다. */
val NovaGradientStops: Array<Pair<Float, Color>> = arrayOf(
    0f to Color(0xFFFF6200),
    0.399f to Color(0xFFE433FF),
    0.96f to Color(0xFF6842FF),
)

private const val NOVA_PATH =
    "M12.993 17.295l1.115 1.122c0.051 0.051 0.067 0.127 0.04 0.194l-1.744 4.449A0.902 0.902 0 0 1 11.564 23.636c-0.371 0-0.705-0.229-0.84-0.576" +
        "l-2.51-6.403-4.06 4.085a0.179 0.179 0 0 1-0.254 0l-1.024-1.029a0.182 0.182 0 0 1 0-0.256l5.011-5.042a0.945 0.945 0 0 1 0.607-0.289 " +
        "0.909 0.909 0 0 1 0.896 0.574l2.176 5.549 1.132-2.892a0.18 0.18 0 0 1 0.297-0.062z" +
        "m5.981-14.037l-4.061 4.085-2.509-6.403a0.902 0.902 0 0 0-1.04-0.555c-0.301 0.067-0.541 0.296-0.653 0.586l-1.731 4.416" +
        "a0.182 0.182 0 0 0 0.04 0.194l1.115 1.122c0.092 0.092 0.247 0.06 0.296-0.062L11.564 3.749l2.175 5.548a0.902 0.902 0 0 0 1.48 0.31" +
        "l5.034-5.066a0.182 0.182 0 0 0 0-0.256L19.229 3.256a0.179 0.179 0 0 0-0.254 0z" +
        "M6.239 13.139l-2.875-1.14 5.514-2.189c0.356-0.142 0.593-0.498 0.571-0.902a0.945 0.945 0 0 0-0.288-0.611l-5.008-5.04" +
        "a0.179 0.179 0 0 0-0.254 0L2.876 4.287a0.182 0.182 0 0 0 0 0.257l4.06 4.085-6.364 2.525a0.909 0.909 0 0 0 0 1.691l4.421 1.754" +
        "a0.175 0.175 0 0 0 0.194-0.04l1.115-1.121a0.182 0.182 0 0 0-0.062-0.298z" +
        "m16.315-1.986l-4.422-1.754a0.175 0.175 0 0 0-0.192 0.04l-1.115 1.122a0.182 0.182 0 0 0 0.061 0.298L19.761 12l-5.514 2.189" +
        "a0.913 0.913 0 0 0-0.571 0.902c0.013 0.231 0.125 0.447 0.287 0.611l5.011 5.041a0.179 0.179 0 0 0 0.254 0l1.023-1.03" +
        "a0.182 0.182 0 0 0 0-0.256l-4.06-4.085 6.364-2.525a0.909 0.909 0 0 0 0-1.691z"

/** 노바 문양(24×24 뷰포트, 원본 패스). 그릴 때는 [NovaMark](물들이지 않음)로. */
val NovaGlyph: ImageVector = ImageVector.Builder("NovaGlyph", 24.dp, 24.dp, 24f, 24f)
    .addPath(
        pathData = addPathNodes(NOVA_PATH),
        // 원본 linearGradient(userSpaceOnUse) 좌표 그대로 — 벡터 그림의 브러시는 뷰포트 좌표다
        fill = Brush.linearGradient(*NovaGradientStops, start = Offset(24.4822f, 24.824f), end = Offset(-1.5171f, -1.0189f)),
    )
    .build()

/** 문양 하나(기본 24dp). 테마 색으로 tint하지 않는 Image라 라이트·다크 같은 색이다. */
@Composable
fun NovaMark(modifier: Modifier = Modifier, size: Dp = 24.dp) {
    Image(NovaGlyph, contentDescription = null, modifier = modifier.size(size).testTag("nova-glyph"))
}

/** 서버 화면 데이터의 문양 이름(`glyph`) → 앱 바 제목 앞 문양. 모르는 이름은 null(그리지 않는다). */
fun glyphNamed(name: String?): ImageVector? = if (name == "nova") NovaGlyph else null

/** 노바 새 대화를 여는 route(공통 새 대화 화면 `chat/new` — 소속 nova · 대상 = 메뉴 키). 그리핀 경로(admin.cc/new)를 빌리지 않는다(LEADER-936). */
const val NOVA_NEW_ROUTE = "chat/new"

/** 새 대화 params에 싣는 '보던 화면' 글의 키 — 첫 메시지와 함께 서버로 간다(파일·서재 노바, UX-397). 화면 데이터를 받는 GET에는 싣지 않는다. */
const val NOVA_CONTEXT_PARAM = "ctx"

/**
 * 새 대화 params에 싣는 "앱이 대신 보낼 첫 말"의 키(파일 노바 주간 정리안, LEADER-1362 3번). 있으면 새 대화 화면이 열리자마자 그 말을 한 번 보내고,
 * 엔진은 그 말을 집주인 확인 말(owner_said)로 치지 않는다(StartRequest.auto). 화면 데이터를 받는 GET에는 싣지 않는다.
 */
const val NOVA_AUTO_PARAM = "auto"

/** 새 대화 입력창에 미리 채울 첫 질문(서버 nova.new가 composer.value로 돌려준다 — 보내기는 사람이 누른다, LEADER-1360). */
const val NOVA_PROMPT_PARAM = "p"

/** 노바 새 대화의 params. [context]가 있으면 '보던 화면' 글을 함께. */
fun novaParams(menu: String, context: String? = null): Map<String, String> =
    mapOf("scope" to "nova", "target" to menu) + (context?.takeIf { it.isNotBlank() }?.let { mapOf(NOVA_CONTEXT_PARAM to it) } ?: emptyMap())

/**
 * 앱 바 [노바] 버튼(문양 24dp · 누름 48dp, 다른 앱 바 아이콘과 같은 IconButton 상태 표현). 누르면 늘 [menu]의 노바 새 대화를 [onOpen]으로 연다
 * — 대화는 첫 메시지를 보낼 때 생긴다. 메뉴 화면이 자기 앱 바 [⋮] 바로 왼쪽에 직접 넣는다(예: 그리핀 홈 `NovaButton("admin.cc", onOpen)`).
 * [context]는 누른 때 부른다 — 앱 화면(파일·서재)이 보던 것을 글로 넘긴다(서버가 모르는 화면, UX-397).
 */
@Composable
fun NovaButton(menu: String, onOpen: (String, Map<String, String>) -> Unit, modifier: Modifier = Modifier, context: (() -> String?)? = null) {
    IconButton(onClick = { onOpen(NOVA_NEW_ROUTE, novaParams(menu, context?.invoke())) }, modifier = modifier.testTag("nova-button")) {
        Image(NovaGlyph, contentDescription = "노바에게 묻기", modifier = Modifier.size(24.dp))
    }
}
