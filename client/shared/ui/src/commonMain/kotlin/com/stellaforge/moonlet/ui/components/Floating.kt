package com.stellaforge.moonlet.ui.components

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.MenuDefaults
import androidx.compose.material3.surfaceColorAtElevation
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.dropShadow
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Shape
import androidx.compose.ui.graphics.shadow.Shadow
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

/**
 * 잠깐 열리는 띄운 면의 높이(LEADER-802) — 다크에서 테마 surfaceTint(text)가 이 높이만큼 섞여 M2 흰 막처럼 밝아진다.
 * 메뉴 level2(3dp), 스낵바·툴팁 level3(6dp). 다크에서만 쓴다 — 라이트 tint(Transparent)도 공식에선 검정 0%라 높이를 주면 흰 면이 회색이 된다.
 * 시트 면은 0dp(= surface, LEADER-857): 1dp면 안 카드 3dp와 ΔL* 2.8뿐이라 구분이 안 됐다. 카드를 올리면 3dp 위 accent·danger·text_muted가 4.5 아래(8dp 4.04)라 면을 내렸다.
 * 다크 밝기 순서: 바탕 bg → 카드 surface = 시트 면 [SHEET] → surface_raised → 시트 안 카드·큰 타일 [SHEET_CARD]·메뉴 [MENU] → 스낵바·툴팁 [OVERLAY]. 시트 안 원형 아이콘 면은 line_strong.
 */
object Elevation {
    val SHEET = 0.dp
    val SHEET_CARD = 3.dp
    val MENU = 3.dp
    val OVERLAY = 6.dp
}

/**
 * 공용 드롭다운 메뉴(LEADER-802). 다크: 바탕 surface + [Elevation.MENU] → tint가 섞여 뒤 카드·입력창보다 밝고, [floatingEdge] 테두리.
 * 라이트: Material 기본 그대로(바탕 MenuDefaults.containerColor, 높이 0, 테두리 없음, 그림자) — surface로 바꾸면 #F6F8FA → 흰색으로 바뀐다.
 */
@Composable
fun MoonletDropdownMenu(expanded: Boolean, onDismissRequest: () -> Unit, modifier: Modifier = Modifier, content: @Composable ColumnScope.() -> Unit) {
    val c = MoonletTheme.colors
    if (expanded) com.stellaforge.moonlet.ui.common.CoversWeb()
    DropdownMenu(
        expanded, onDismissRequest, modifier,
        containerColor = if (c.isDark) MaterialTheme.colorScheme.surface else MenuDefaults.containerColor,
        tonalElevation = if (c.isDark) Elevation.MENU else MenuDefaults.TonalElevation,
        border = if (c.isDark) floatingEdge(c) else null,
        content = content,
    )
}

/**
 * 스낵바·툴팁의 다크 바탕(LEADER-802). 둘은 M3에서 tint가 안 먹는 반전 색(inverseSurface)이라, 같은 공식으로 [Elevation.OVERLAY] 높이의 색을 구해 직접 칠한다.
 * 라이트는 null — 부르는 쪽이 지금 값(Material 기본)을 그대로 쓴다.
 */
@Composable
fun overlaySurfaceColor(): Color? =
    if (MoonletTheme.colors.isDark) MaterialTheme.colorScheme.surfaceColorAtElevation(Elevation.OVERLAY) else null
