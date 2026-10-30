package com.stellaforge.moonlet.ui.sdui

import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.unit.Density
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonObject
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull

/** video 노드(렌더러 4, 설계 AR-20): 데스크톱은 재생기를 두지 않고 fallback(포스터 → 브라우저)을 그린다(집주인 답 UP-111 A). */
class VideoNodeTest {
    // 서버가 내려 주는 모양(server nodes.video). fallback 안의 "probe"는 이 앱이 모르는 노드라, fallback을 그렸으면 onUnknown에 남는다.
    private val node: JsonObject = Json.parseToJsonElement(
        """
        {"type": "video", "url": "/api/studio/file?v=original", "poster": "/api/studio/file?v=preview", "aspect": 0.5769,
         "loop": true, "muted": true, "width": "fill", "radius": "md",
         "fallback": {"type": "box", "align": "center", "width": "fill",
                      "click": {"type": "open_url", "url": "/api/studio/file?v=original"},
                      "children": [{"type": "probe"}]}}
        """,
    ).jsonObject

    @Test
    fun desktopDrawsFallbackAndKnowsVideo() {
        assertNull(platformVideoPlayer)
        val unknown = mutableListOf<String>()
        val scope = RenderScope(baseUrl = "https://m.example", form = mutableStateMapOf(), onCommands = {}, onEdit = { _, _ -> },
                                onUnknown = { unknown += it })
        val scene = ImageComposeScene(360, 640, Density(1f)) { MoonletTheme { UiNode(node, scope) } }
        try {
            scene.render(0)
            scene.render(16_000_000L)
        } finally {
            scene.close()
        }
        // video는 아는 노드(모르는 노드 기록에 안 남음), 그 대신 fallback 안을 그렸다
        assertEquals(listOf("probe"), unknown)
    }
}
