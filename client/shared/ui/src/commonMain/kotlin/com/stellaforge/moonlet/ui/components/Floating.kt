package com.stellaforge.moonlet.ui.components

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.PlainTooltip
import androidx.compose.material3.Snackbar
import androidx.compose.material3.SnackbarData
import androidx.compose.material3.SnackbarDefaults
import androidx.compose.material3.Text
import androidx.compose.material3.TooltipDefaults
import androidx.compose.material3.TooltipScope
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.drawWithContent
import androidx.compose.ui.draw.dropShadow
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Shape
import androidx.compose.ui.graphics.drawOutline
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.drawscope.translate
import androidx.compose.ui.graphics.shadow.Shadow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.DpOffset
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.ui.theme.MoonletColors
import com.stellaforge.moonlet.ui.theme.MoonletTheme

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

/*
 * 띄운 면(드롭다운·스낵바·툴팁) — 뒤를 어둡게 덮는 막(scrim) 없이 본문 위에 뜬다(UX-174, LEADER-801).
 * Moonlet 테마는 surfaceTint가 투명이라 M3 높이가 색으로 안 보이고, 다크에서는 그림자도 안 보인다.
 * 그래서 다크만 위 떠 있는 면과 같은 모양(surface_raised + floatingEdge)으로 띄운다. 라이트는 Material 기본 그대로.
 */

/** 앱의 드롭다운 메뉴 — Material [DropdownMenu]를 바로 쓰지 말고 이것으로. */
@Composable
fun MoonletDropdownMenu(expanded: Boolean, onDismissRequest: () -> Unit, modifier: Modifier = Modifier, content: @Composable ColumnScope.() -> Unit) {
    val c = MoonletTheme.colors
    if (c.isDark) DropdownMenu(expanded, onDismissRequest, modifier, containerColor = c.surfaceRaised, border = floatingEdge(c), content = content)
    else DropdownMenu(expanded, onDismissRequest, modifier, content = content)
}

/** 앱의 스낵바(SnackbarHost의 snackbar). 바탕은 Material 기본(다크 inverseSurface = surface_raised), 다크만 둘레 [floatingEdge]. */
@Composable
fun MoonletSnackbar(data: SnackbarData) {
    val c = MoonletTheme.colors
    // Material Snackbar(data)는 바깥에 12dp를 두고 그 안에 면을 그린다 — 테두리도 그 면 둘레에
    Snackbar(data, if (c.isDark) Modifier.edgeInside(floatingEdge(c), SnackbarDefaults.shape, 12.dp) else Modifier)
}

/** 앱의 툴팁(TooltipBox의 tooltip). 바탕은 Material 기본, 다크만 둘레 [floatingEdge]. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun TooltipScope.MoonletTooltip(text: String) {
    val c = MoonletTheme.colors
    val shape = TooltipDefaults.plainTooltipContainerShape
    PlainTooltip(if (c.isDark) Modifier.border(floatingEdge(c), shape) else Modifier, shape = shape) { Text(text) }
}

/** 바깥 [inset]만큼 안쪽 면 둘레에 [edge] 선을 그린다(면 위에). */
private fun Modifier.edgeInside(edge: BorderStroke, shape: Shape, inset: Dp): Modifier = drawWithContent {
    drawContent()
    val w = edge.width.toPx()
    val d = inset.toPx() + w / 2
    val outline = shape.createOutline(Size(size.width - 2 * d, size.height - 2 * d), layoutDirection, this)
    translate(d, d) { drawOutline(outline, edge.brush, style = Stroke(w)) }
}
