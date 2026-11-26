package com.stellaforge.moonlet.ui.components

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.width
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.unit.Density
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import androidx.compose.ui.unit.dp
import org.jetbrains.skia.Bitmap
import kotlin.test.Test
import kotlin.test.assertTrue

/**
 * 원·도넛 목록 자리(#943): 목록 줄이 모두 원 옆에서 한 줄에 들어가면 원 옆, 하나라도 넘치면 원 아래(원은 가로 가운데).
 * 카드 안 폭 296dp(360dp 폰 주식 홈 '보유 비중')에서 잰다.
 */
@OptIn(ExperimentalComposeUiApi::class)
class RoundChartLayoutTest {
    private val red = Color(0xFFFF0000)

    /** 원 조각(빨강)의 가장 왼쪽·오른쪽 x와 그림 높이. */
    private fun draw(names: List<String>): Triple<Int, Int, Int> {
        val data = ChartData(
            ChartKind.DONUT, names, listOf(ChartSeries(null, red, listOf(162.4, 80.1, 50.3, 20.0).take(names.size))),
            sliceColors = names.map { red },
        )
        val scene = ImageComposeScene(W, 600, Density(1f)) {
            MoonletTheme { Box(Modifier.width(W.dp)) { MoonletChart(data, Color.White, "보유 비중") } }
        }
        val bmp = Bitmap.makeFromImage(scene.render())
        scene.close()
        fun isRed(x: Int, y: Int): Boolean {
            val p = bmp.getColor(x, y)
            return ((p shr 16) and 0xFF) > 230 && ((p shr 8) and 0xFF) < 40 && (p and 0xFF) < 40
        }
        // 목록 이름표(10dp 네모)도 같은 색이라, 세로로 14px 넘게 이어진 빨강(원 조각)만 센다
        var left = Int.MAX_VALUE
        var right = -1
        var bottom = -1
        for (x in 0 until bmp.width) {
            var run = 0
            for (y in 0 until bmp.height) {
                run = if (isRed(x, y)) run + 1 else 0
                if (run > 14) { left = minOf(left, x); right = maxOf(right, x); bottom = maxOf(bottom, y) }
            }
        }
        return Triple(left, right, bottom)
    }

    @Test
    fun shortNamesStayBesideThePie() {
        val (left, right, _) = draw(listOf("삼성", "하닉", "현차", "기아"))
        assertTrue(left <= 2, "원이 왼쪽에 있어야 한다: left=$left")
        assertTrue(right <= 134, "원 옆에 목록이 있다: right=$right")
    }

    @Test
    fun oneLongNameMovesTheListBelowAndCentersThePie() {
        val (left, right, _) = draw(listOf("삼성바이오로직스", "하닉", "현차", "기아"))
        val center = (left + right) / 2
        assertTrue(center in W / 2 - 3..W / 2 + 3, "원이 가로 가운데여야 한다: left=$left right=$right")
    }

    @Test
    fun theRealStockLongNamesGoBelow() {
        // 스냅샷 장면 stock-long의 이름(server/tests/stock_fixtures.py LONG)
        val (left, right, _) = draw(listOf("삼성바이오로직스", "가나전자", "에스케이하이닉스", "사아중공업"))
        assertTrue((left + right) / 2 in W / 2 - 3..W / 2 + 3, "원이 가로 가운데여야 한다: left=$left right=$right")
    }

    private companion object { const val W = 296 }
}
