package com.stellaforge.moonlet.ui.sdui

import androidx.compose.foundation.layout.width
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.Modifier
import androidx.compose.ui.layout.onGloballyPositioned
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonObject
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/**
 * SDUI `list_item`의 `max_lines`(DV-17232): 우리 집 부동산 '바뀐 정책' 줄은 기사 제목 한 줄(서버 home_re.py `_policy_row`가 max_lines=1).
 * 앱이 이 값을 읽지 않아 긴 제목이 두 줄로 그려졌다. 값이 없으면 지금처럼 두 줄까지(LIST_HEADLINE_LINES).
 */
@OptIn(ExperimentalComposeUiApi::class)
class ListItemMaxLinesTest {
    private val json = Json { ignoreUnknownKeys = true }

    // 묶음 화면 검증(DV-17224)에서 두 줄로 그려진 실제 제목
    private val long = "1주택 종부세 기본공제 12억→13억 상향 개정안 국회 본회의 통과, 내년 고지분부터 적용"

    private fun item(maxLines: Int?): JsonObject = json.parseToJsonElement(
        """{"type":"list_item","headline":"$long","supporting":"12/18 · 우리 집 −86만원"${maxLines?.let { ""","max_lines":$it""" } ?: ""}}""",
    ).jsonObject

    /** 360dp 폭 폰에서 그 줄의 높이(dp). */
    private fun height(node: JsonObject): Int {
        var h = 0
        val scope = RenderScope(baseUrl = "", form = mutableStateMapOf<String, JsonElement>(), onCommands = {}, onEdit = { _, _ -> })
        val scene = ImageComposeScene(360 * DENSITY, 400 * DENSITY, Density(DENSITY.toFloat())) {
            MoonletTheme(ThemeMode.LIGHT, 1f) {
                UiNode(node, scope, Modifier.width(360.dp).onGloballyPositioned { h = it.size.height / DENSITY })
            }
        }
        try {
            scene.render()
        } finally {
            scene.close()
        }
        return h
    }

    @Test
    fun maxLinesOneKeepsHeadlineOnOneLine() {
        val one = height(item(1))
        val default = height(item(null))
        val two = height(item(2))
        assertEquals(default, two, "max_lines 없으면 두 줄까지 — 2와 같다")
        // 본문 글(bodyLarge) 한 줄 ≈ 24dp: 한 줄로 자르면 그만큼 낮아진다
        assertTrue(default - one in 18..30, "max_lines=1이면 제목 한 줄만큼 낮다: 없음 ${default}dp · 1 ${one}dp")
    }

    private companion object {
        const val DENSITY = 2
    }
}
