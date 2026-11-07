package com.stellaforge.moonlet.ui.update

import androidx.compose.material3.Surface
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.geometry.Rect
import androidx.compose.ui.layout.LayoutCoordinates
import androidx.compose.ui.layout.boundsInRoot
import androidx.compose.ui.unit.Density
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.core.update.AppRelease
import com.stellaforge.moonlet.core.update.UpdateState
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import kotlin.test.Test
import kotlin.test.assertNotNull
import kotlin.test.assertTrue

/** 새 버전 안내 배너: 설명 글은 [업데이트] 버튼 왼쪽에서만 줄바꿈되고 버튼과 12dp 넘게 떨어진다(LEADER-577). */
class UpdateBannerTest {
    private val release = AppRelease(
        versionCode = 157, versionName = "0.1.57", sha256 = "", size = 0, mandatory = false, downloadPath = "",
        notes = "그리핀 세션 목록에서 왼쪽 아래 거르기와 새 세션 추가 버튼을 더 편하게 바꿨어요.",
    )

    @Test
    fun textKeepsGapFromButtonOnPhoneAndDesktop() {
        for (widthDp in listOf(320, 360, 1200)) {
            val bounds = layout(widthDp)
            val text = assertNotNull(bounds[BannerTextTag], "글 영역")
            val button = assertNotNull(bounds[BannerActionTag], "버튼")
            val gapDp = (button.left - text.right) / 2f
            assertTrue(gapDp >= 12f, "너비 ${widthDp}dp: 글과 버튼 사이 ${gapDp}dp")
        }
    }

    private fun layout(widthDp: Int): Map<String, Rect> {
        val bounds = mutableMapOf<String, Rect>()
        val scene = ImageComposeScene(widthDp * 2, 400, Density(2f)) {
            MoonletTheme(ThemeMode.LIGHT, 1f) {
                Surface {
                    UpdateBannerContent(UpdateState.Available(release), onAction = {}, onPlaced = { tag, c: LayoutCoordinates ->
                        bounds[tag] = c.boundsInRoot()
                    })
                }
            }
        }
        try {
            scene.render(0)
        } finally {
            scene.close()
        }
        return bounds
    }
}
