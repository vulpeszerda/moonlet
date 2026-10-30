package com.stellaforge.moonlet.ui.sdui

import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.graphics.Shape
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.ui.theme.IconSize
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.theme.Radius
import com.stellaforge.moonlet.ui.theme.Space

/** 서버 응답 전에 보이는 회색 뼈대. 블록 기호는 core/ui/Skeleton.kt. 누를 수 없고, 천천히 숨쉬듯 흐려졌다 돌아온다. */
@Composable
internal fun SkeletonBody(blocks: List<String>) {
    val alpha by rememberInfiniteTransition().animateFloat(1f, 0.55f, infiniteRepeatable(tween(900), RepeatMode.Reverse))
    Column(Modifier.fillMaxSize().alpha(alpha), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        blocks.forEach { SkeletonBlock(it) }
    }
}

@Composable
private fun SkeletonBlock(block: String) {
    val track = MoonletTheme.colors.track
    val rounded = RoundedCornerShape(Radius.MD)
    when (block) {
        "s" -> Bar(Modifier.width(96.dp), 14.dp)
        "T" -> Bar(Modifier.fillMaxWidth(0.6f), 22.dp)
        "l", "L" -> Row(
            Modifier.fillMaxWidth().height(if (block == "L") 72.dp else 56.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Blob(Modifier.size(IconSize.XL), CircleShape)
            Column(Modifier.padding(start = Space.LG).weight(1f), verticalArrangement = Arrangement.spacedBy(Space.SM)) {
                Bar(Modifier.fillMaxWidth(0.6f), 16.dp)
                Bar(Modifier.fillMaxWidth(0.4f), 12.dp)
            }
        }
        "b" -> Blob(Modifier.size(120.dp, 40.dp), CircleShape)
        "f" -> Blob(Modifier.fillMaxWidth().height(56.dp), rounded)
        "h" -> Row(horizontalArrangement = Arrangement.spacedBy(Space.SM)) { repeat(3) { Blob(Modifier.size(64.dp, 32.dp), CircleShape) } }
        "i" -> Blob(Modifier.fillMaxWidth().height(160.dp), rounded)
        "e" -> Blob(Modifier.fillMaxWidth().height(120.dp), rounded)
        else -> when {
            block.startsWith("c") -> Column(
                Modifier.fillMaxWidth()
                    .background(MoonletTheme.colors.surfaceRaised, RoundedCornerShape(Radius.LG))
                    // 밝은 테마에서는 카드 색이 바탕과 같아 테두리로 자리를 보인다.
                    .border(1.dp, track, RoundedCornerShape(Radius.LG))
                    .padding(Space.LG),
                verticalArrangement = Arrangement.spacedBy(Space.MD),
            ) {
                // 카드 안 줄 수만큼 길이가 다른 줄을 그어 카드마다 생김새가 보이게 한다.
                repeat(block.count(1)) { i -> Bar(Modifier.fillMaxWidth(if (i == 0) 0.5f else 0.85f - 0.1f * (i % 3)), if (i == 0) 18.dp else 14.dp) }
            }
            block.startsWith("g") -> Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(Space.SM)) {
                repeat(block.count(2)) { Blob(Modifier.weight(1f).height(56.dp), rounded) }
            }
            else -> Bar(Modifier.fillMaxWidth(0.7f), 16.dp)
        }
    }
}

/** "c3"·"g4"의 숫자. */
private fun String.count(min: Int): Int = (drop(1).toIntOrNull() ?: min).coerceAtLeast(min)

@Composable
private fun Bar(modifier: Modifier, height: Dp) = Blob(modifier.height(height), CircleShape)

@Composable
private fun Blob(modifier: Modifier, shape: Shape) = Box(modifier.background(MoonletTheme.colors.track, shape))
