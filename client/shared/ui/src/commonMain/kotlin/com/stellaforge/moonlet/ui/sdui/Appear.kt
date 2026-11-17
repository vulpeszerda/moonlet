package com.stellaforge.moonlet.ui.sdui

import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.AnimatedVisibilityScope
import androidx.compose.animation.EnterExitState
import androidx.compose.animation.core.Spring
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.spring
import androidx.compose.animation.core.tween
import androidx.compose.animation.expandVertically
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.scaleIn
import androidx.compose.animation.scaleOut
import androidx.compose.animation.shrinkVertically
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.padding
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color

/*
 * 갑자기 생기고 사라지던 것들의 전환(issue #603): 떠 있는 둥근 버튼([+ 새 세션]·"맨 아래로")과 입력창 위 대기 말풍선 묶음.
 * 네이티브 그리핀과 SDUI 화면이 같이 쓴다. 안드로이드는 개발자 옵션의 애니메이션 배율을 Compose가 스스로 따른다(0이면 바로 바뀜).
 */

/**
 * 떠 있는 둥근 버튼이 생기고 사라지는 움직임 — SDUI [+ 새 세션](DV-576)과 같은 값: 흐려지며 0.8배로 작아졌다가 돌아온다.
 * 흐려지는 동안 버튼을 한 장으로 그려 그 테두리 밖 그림자가 네모로 잘린다 — [content]가 받은 Modifier가 그림자 몫([FAB_SHADOW])만큼
 * 판을 넓히니, 부르는 쪽은 [modifier]에 그만큼 offset을 주어 버튼을 제자리에 둔다. 누를 것은 [whenShown]으로 감싼다.
 */
@Composable
internal fun FloatingIn(visible: Boolean, modifier: Modifier, content: @Composable AnimatedVisibilityScope.(Modifier) -> Unit) =
    AnimatedVisibility(
        visible, modifier,
        enter = fadeIn(tween(SEARCH_ANIM_MS)) + scaleIn(tween(SEARCH_ANIM_MS), initialScale = 0.8f),
        exit = fadeOut(tween(SEARCH_ANIM_MS)) + scaleOut(tween(SEARCH_ANIM_MS), targetScale = 0.8f),
    ) { content(Modifier.padding(FAB_SHADOW)) }

/** 사라지는 중(목표가 숨김)이면 눌러도 아무 일이 없게 [f]를 감싼다(issue #603). */
internal fun AnimatedVisibilityScope.whenShown(f: () -> Unit): () -> Unit =
    { if (transition.targetState == EnterExitState.Visible) f() }

/**
 * 입력창 위 대기 말풍선 묶음([value]가 있을 때): 첫 말풍선이 생기면 아래에서 펼쳐지고, 마지막이 빠지면 아래로 접힌다(issue #603).
 * 접히는 동안은 마지막으로 받은 내용을 그린다. 처음 그릴 때는 움직이지 않는다.
 */
@Composable
internal fun <T : Any> ColumnScope.QueueIn(value: T?, content: @Composable (T) -> Unit) {
    val held = remember { arrayOfNulls<Any>(1) }
    if (value != null) held[0] = value
    AnimatedVisibility(
        value != null,
        enter = fadeIn() + expandVertically(expandFrom = Alignment.Bottom),
        exit = fadeOut() + shrinkVertically(shrinkTowards = Alignment.Bottom),
    ) {
        @Suppress("UNCHECKED_CAST")
        (value ?: held[0] as T?)?.let { content(it) }
    }
}

/**
 * 대기 말풍선이 있으면 입력창 칸 위 끝부터 바닥까지를 바탕색으로 덮는다(LEADER-690) — 위 끝은 [QueueFade] 높이에 걸쳐 옅게 잇는다.
 * 묶음([QueueIn])과 같은 빠르기로 짙어지고 옅어진다(issue #603 — 전엔 첫 말풍선과 함께 한 번에 생기고 없어졌다).
 */
@Composable
internal fun Modifier.queueShade(shown: Boolean, bg: Color): Modifier {
    // fadeIn()·fadeOut() 기본 빠르기와 같다
    val a by animateFloatAsState(if (shown) 1f else 0f, spring(stiffness = Spring.StiffnessMediumLow))
    return drawBehind {
        if (a > 0f) drawRect(Brush.verticalGradient(listOf(bg.copy(alpha = 0f), bg), startY = 0f, endY = QueueFade.toPx()), alpha = a)
    }
}
