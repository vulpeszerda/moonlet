package com.stellaforge.moonlet.ui.components

import androidx.compose.foundation.BorderStroke
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.dropShadow
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Shape
import androidx.compose.ui.graphics.shadow.Shadow
import androidx.compose.ui.unit.DpOffset
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.ui.theme.MoonletColors

/*
 * 대화 위에 떠 있는 면(그리핀 카드 입력창·"맨 아래로" 버튼·tf 스레드 입력창)이 함께 쓰는 테두리·그림자.
 * 입력창(LEADER-532)에서 정한 값을 떠 있는 요소 모두가 쓴다 — 하나만 진한 회색 선으로 남아 톤이 갈라지지 않게(LEADER-542).
 */

/**
 * 떠 있는 면의 테두리 — 글자색의 아주 옅은 선(Claude 앱 입력창). 예전 진한 회색 1px 선(line_strong)에 그림자가 겹쳐 탁하고 이중으로 보였다.
 * 다크는 그림자가 안 보이니 선을 조금 더 남기고, 바탕(bg)보다 밝은 면(surface_raised)으로 구분한다.
 */
fun floatingEdge(c: MoonletColors): BorderStroke = BorderStroke(1.dp, c.text.copy(alpha = if (c.isDark) 0.10f else 0.06f))

/**
 * 떠 있는 면의 그림자 — 넓게 퍼지는 옅은 그림자 + 가장자리를 잡는 짧은 그림자. Material 높이 그림자(shadowElevation)는 아래쪽만 진해 선과 겹쳐 보였다.
 * 다크에서는 검은 그림자가 바탕에 묻히므로 짙게 깔아 면 뒤 대화 글만 눌러 준다.
 */
fun Modifier.floatingShadow(shape: Shape, dark: Boolean): Modifier =
    dropShadow(shape, Shadow(radius = 24.dp, color = Color.Black, offset = DpOffset(0.dp, 6.dp), alpha = if (dark) 0.45f else 0.08f))
        .dropShadow(shape, Shadow(radius = 3.dp, color = Color.Black, offset = DpOffset(0.dp, 1.dp), alpha = if (dark) 0.30f else 0.05f))
