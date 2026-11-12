package com.stellaforge.moonlet.ui.components

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.theme.Space

/*
 * 둥근 아이콘 컴포넌트(LEADER-505 — 그리핀 [+] 시트·대화 화면에만 있던 모양을 공용으로). 색은 테마 토큰만 쓴다.
 * SDUI 목록 줄 앞의 원형 면은 서버 nodes.icon_badge(같은 surface_container_high)가 그린다.
 */

/** 원형 면 위 아이콘. 면은 surface_container_high(라이트 track · 다크 surface_raised) — 흰 카드·타일 위에서도 보인다. */
@Composable
fun IconBadge(icon: ImageVector, modifier: Modifier = Modifier, size: Dp = 48.dp) {
    Box(modifier.size(size).background(MaterialTheme.colorScheme.surfaceContainerHigh, CircleShape), contentAlignment = Alignment.Center) {
        Icon(icon, contentDescription = null, tint = MoonletTheme.colors.text, modifier = Modifier.size(size / 2))
    }
}

/** 큰 둥근 타일: 원형 아이콘 면 + 아래 글(시트 위 '사진'·'파일'처럼 고르는 칸). 카드 면(surface)이라 bg_grouped 위에 뜬다. */
@Composable
fun IconTile(icon: ImageVector, label: String, onClick: () -> Unit, modifier: Modifier = Modifier) {
    val c = MoonletTheme.colors
    Surface(onClick = onClick, modifier = modifier, shape = RoundedCornerShape(20.dp), color = c.surface, contentColor = c.text) {
        Column(Modifier.padding(vertical = Space.LG), horizontalAlignment = Alignment.CenterHorizontally) {
            IconBadge(icon)
            Spacer(Modifier.height(Space.SM))
            Text(label, style = MaterialTheme.typography.bodyLarge)
        }
    }
}

/**
 * 원형 아이콘 버튼(기본 40dp). [floating]이면 떠 있는 면의 옅은 테두리 + 그림자([floatingEdge]·[floatingShadow])로 내용 위에 뜬다('맨 아래로'처럼 목록 위에 뜨는 버튼).
 * 면·글자 색은 부르는 쪽이 테마 토큰으로 준다(기본 surface_raised · text). [icon]이 없으면 그 자리에 로딩 원(보내는 중).
 */
@Composable
fun RoundIconButton(
    icon: ImageVector?,
    description: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    container: Color = MoonletTheme.colors.surfaceRaised,
    content: Color = MoonletTheme.colors.text,
    enabled: Boolean = true,
    floating: Boolean = false,
    size: Dp = 40.dp,
    iconSize: Dp = 22.dp,
) {
    val c = MoonletTheme.colors
    Surface(
        onClick = onClick, enabled = enabled, shape = CircleShape, color = container, contentColor = content,
        modifier = modifier.size(size).then(if (floating) Modifier.floatingShadow(CircleShape, c.isDark) else Modifier),
        // 떠 있으면 입력창 카드와 같은 옅은 선 + 부드러운 그림자(LEADER-542). 예전 진한 회색 선은 본문 글 위에서 탁해 보였다.
        border = if (floating) floatingEdge(c) else null,
    ) {
        Box(contentAlignment = Alignment.Center) {
            if (icon != null) Icon(icon, contentDescription = description, modifier = Modifier.size(iconSize))
            else CircularProgressIndicator(Modifier.size(20.dp), color = content, strokeWidth = 2.dp)
        }
    }
}

/**
 * 배지 단 떠 있는 버튼(LEADER-781): 떠 있는 [RoundIconButton](글자 없이 아이콘만) + 오른쪽 위 모서리에 겹친 [CountBadge].
 * [count]가 0이면 배지를 숨긴다. 누르면 여는 목록은 부르는 쪽이 이 버튼과 같은 Box 안에 [MoonletDropdownMenu]로 붙인다(다크에서 높이만큼 밝은 띄운 면, LEADER-802).
 */
@Composable
fun BadgedIconButton(
    icon: ImageVector,
    description: String,
    count: Int,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    tone: String = "accent",
) {
    Box(modifier) {
        RoundIconButton(icon, description, onClick, floating = true)
        // 배지 가운데가 버튼 원의 오른쪽 위 끝 근처에 오게
        if (count > 0) CountBadge(count, tone, Modifier.align(Alignment.TopEnd).offset(x = 6.dp, y = (-6).dp))
    }
}
