package com.stellaforge.moonlet.ui.components

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.RowScope
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.FilledTonalButton
import androidx.compose.material3.Icon
import androidx.compose.material3.LocalContentColor
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.theme.Space
import com.stellaforge.moonlet.ui.theme.moonletButtonColors
import kotlin.time.Duration.Companion.milliseconds
import kotlin.time.TimeMark
import kotlin.time.TimeSource

/** 버튼 변형. DANGER는 테두리 버튼이다 — 위험 동작을 채운 버튼으로 쓰지 않는다(배치 규칙). */
enum class ButtonVariant { FILLED, TONAL, OUTLINED, TEXT, DANGER;
    companion object {
        fun of(name: String?): ButtonVariant = entries.firstOrNull { it.name.equals(name, ignoreCase = true) } ?: FILLED
    }
}

/** 막 누른 직후 다시 누르면 무시하는 시간(따닥 막기, LEADER-502). */
private val ClickCooldown = 500.milliseconds

/**
 * 버튼(디자인 시스템 '버튼', SDUI `button`). 조건이 안 맞으면 숨기지 말고 [enabled] = false로 흐리게.
 * [loading]이면 아이콘 자리(없으면 글자 앞)에 작은 로딩 원이 돌고 눌러도 무시한다. 막 누른 직후 다시 누른 것도 무시한다(LEADER-502).
 * [padding]은 좁은 칸에 버튼 여럿을 한 줄로 놓을 때만(답하기 입력창 허락 버튼 셋, issue #621). null = 변형마다 기본 안쪽 여백.
 */
@Composable
fun MoonletButton(
    label: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    variant: ButtonVariant = ButtonVariant.FILLED,
    icon: ImageVector? = null,
    enabled: Boolean = true,
    loading: Boolean = false,
    padding: PaddingValues? = null,
) {
    val content: @Composable RowScope.() -> Unit = {
        if (loading) {
            CircularProgressIndicator(Modifier.size(18.dp), color = LocalContentColor.current, strokeWidth = 2.dp)
            Spacer(Modifier.width(Space.SM))
        } else if (icon != null) {
            Icon(icon, contentDescription = null, modifier = Modifier.size(18.dp))
            Spacer(Modifier.width(Space.SM))
        }
        Text(label)
    }
    val last = remember { arrayOfNulls<TimeMark>(1) }
    val currentOnClick by rememberUpdatedState(onClick)
    val guarded: () -> Unit = remember(loading) {
        {
            if (!loading && last[0]?.let { it.elapsedNow() < ClickCooldown } != true) {
                last[0] = TimeSource.Monotonic.markNow()
                currentOnClick()
            }
        }
    }
    MoonletButtonFrame(guarded, modifier, variant, enabled, padding, content)
}

@Composable
private fun MoonletButtonFrame(
    onClick: () -> Unit,
    modifier: Modifier,
    variant: ButtonVariant,
    enabled: Boolean,
    padding: PaddingValues?,
    content: @Composable RowScope.() -> Unit,
) {
    val c = MoonletTheme.colors
    val pad = padding ?: ButtonDefaults.ContentPadding
    when (variant) {
        ButtonVariant.FILLED -> Button(onClick, modifier, enabled, colors = moonletButtonColors(), contentPadding = pad, content = content)
        ButtonVariant.TONAL -> FilledTonalButton(
            onClick, modifier, enabled,
            colors = ButtonDefaults.filledTonalButtonColors(containerColor = c.accentSoft, contentColor = c.onAccentSoft),
            contentPadding = pad,
            content = content,
        )
        ButtonVariant.OUTLINED -> OutlinedButton(
            onClick, modifier, enabled,
            colors = ButtonDefaults.outlinedButtonColors(contentColor = c.accent),
            border = BorderStroke(1.dp, c.lineStrong),
            contentPadding = pad,
            content = content,
        )
        ButtonVariant.TEXT -> TextButton(onClick, modifier, enabled, colors = ButtonDefaults.textButtonColors(contentColor = c.accent),
            contentPadding = padding ?: ButtonDefaults.TextButtonContentPadding, content = content)
        ButtonVariant.DANGER -> OutlinedButton(
            onClick, modifier, enabled,
            colors = ButtonDefaults.outlinedButtonColors(contentColor = c.danger),
            border = BorderStroke(1.dp, if (enabled) c.danger else c.line),
            contentPadding = pad,
            content = content,
        )
    }
}
