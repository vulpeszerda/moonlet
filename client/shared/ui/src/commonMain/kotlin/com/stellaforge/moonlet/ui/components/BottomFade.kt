package com.stellaforge.moonlet.ui.components

import androidx.compose.foundation.layout.BoxScope
import androidx.compose.foundation.layout.Spacer
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.ui.common.safeBottom
import com.stellaforge.moonlet.ui.sdui.composerBottom

/** 떠 있는 묶음 위 끝(stackTop)보다 이만큼 위에서 옅어지기 시작한다. 목록 아래 여백도 stackTop + 이만큼 — 마지막 줄은 옅어지지 않는다. */
internal val BottomFadeAbove = 28.dp

/** 투명 → 바탕색 띠 높이. stackTop + 12dp에서 바탕색이 다 찬다(LEADER-690 대기 말풍선 fade와 같은 숫자). */
internal val BottomFadeBand = 40.dp

/** 떠 있는 버튼(Extended FAB)·거르기 칸([com.stellaforge.moonlet.ui.sdui.ScreenSearch]) 높이. */
internal val FloatingHeight = 56.dp

/**
 * 아래 떠 있는 요소(탭 바·FAB·거르기 칸·입력창) 뒤 fade(LEADER-862, UX-216): 본문이 떠 있는 묶음 뒤로 바탕색에 옅어지며 들어간다.
 * 한 화면(칸)에 한 겹 — 본문 목록 바로 다음, 떠 있는 요소들보다 앞에 둔다. 그림만 그려 누름을 가로채지 않는다.
 * [floatingTop] = 탭 바 밖의 떠 있는 요소 중 가장 높은 것의 위 끝(화면 아래에서, 없으면 0). 입력창은 같은 측정 단계의 입력창 칸 높이
 * (대기 말풍선·dock 포함)를 준다 — 한 프레임 늦지 않게(issue #643).
 * 탭 바 몫은 [barInset]으로 센다: 스크롤로 숨는 만큼 내려가고, 다 숨어 내비게이션 바만 남으면 다른 요소가 없을 때 fade도 사라진다.
 */
@Composable
internal fun BoxScope.BottomFade(color: Color, barInset: Dp, floatingTop: Dp = 0.dp) {
    val tabTop = composerBottom(barInset)
    val (stackTop, alpha) = bottomStack(tabTop, safeBottom, floatingTop)
    if (alpha <= 0f) return
    Spacer(Modifier.matchParentSize().testTag("bottom-fade").drawBehind { drawBottomFade(stackTop.toPx(), color, alpha) })
}

/** 떠 있는 묶음 위 끝과 fade 짙기. 탭 바만 있으면 탭 바가 내비게이션 바 위로 [BottomFadeBand]만큼 올라와야 다 짙어진다. */
internal fun bottomStack(tabTop: Dp, navBottom: Dp, floatingTop: Dp): Pair<Dp, Float> =
    if (floatingTop > 0.dp) maxOf(tabTop, floatingTop) to 1f
    else tabTop to ((tabTop - navBottom) / BottomFadeBand).coerceIn(0f, 1f)

/** 아래에서 [stackTopPx] 위 [BottomFadeAbove]부터 [BottomFadeBand] 동안 투명 → [color], 그 아래 끝까지 [color]. */
internal fun DrawScope.drawBottomFade(stackTopPx: Float, color: Color, alpha: Float) {
    val start = size.height - stackTopPx - BottomFadeAbove.toPx()
    val top = start.coerceAtLeast(0f)
    drawRect(
        Brush.verticalGradient(listOf(color.copy(alpha = 0f), color), startY = start, endY = start + BottomFadeBand.toPx()),
        topLeft = Offset(0f, top), size = Size(size.width, size.height - top), alpha = alpha,
    )
}
