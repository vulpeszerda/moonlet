package com.stellaforge.moonlet.ui.components

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.Modifier
import androidx.compose.ui.layout.boundsInRoot
import androidx.compose.ui.layout.onGloballyPositioned
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.ui.theme.MoonletIcons
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/**
 * 휴대폰 360dp 폭의 전폭 목록 줄(그리핀 세션 줄 모양 — 앞 상태 아이콘 20dp · 제목·부제 · 뒤 [⋮] 아이콘 버튼)에서
 * 제목이 쓸 수 있는 폭을 잰다(LEADER-584·585). 카드·화면 여백이 다시 겹쳐 폭이 줄면 여기서 걸린다.
 */
@OptIn(ExperimentalComposeUiApi::class)
class ListRowWidthTest {
    private class Measured(val titleLeft: Float, val titleWidth: Float, val rowHeight: Int, val buttonWidth: Float, val buttonRightGap: Float)

    private fun measure(title: String, icon: Int = 20): Measured {
        var leadingCenter = 0f
        var buttonLeft = 0f
        var buttonRight = 0f
        var rowHeight = 0
        val scene = ImageComposeScene(PHONE, 400, Density(1f)) {
            MoonletTheme {
                Box(Modifier.width(PHONE.dp)) {
                    ListGroup(listOf {
                        Box(Modifier.onGloballyPositioned { rowHeight = it.size.height }) {
                            ListRow(
                                title, supporting = "worktree · 방금",
                                leading = { Box(Modifier.size(icon.dp).onGloballyPositioned { leadingCenter = it.boundsInRoot().center.x }) },
                                trailing = {
                                    IconButton(onClick = {}, Modifier.onGloballyPositioned { buttonLeft = it.boundsInRoot().left; buttonRight = it.boundsInRoot().right }) {
                                        Icon(MoonletIcons.Search, contentDescription = "세션 메뉴")
                                    }
                                },
                                trailingTouch = true,
                                onClick = {},
                            )
                        }
                    })
                }
            }
        }
        try {
            scene.render(0)
        } finally {
            scene.close()
        }
        // 아이콘은 24dp 앞 칸 가운데에 선다 — 제목은 그 칸 끝 + 간격 12(Inset.LEADING_GAP)에서 시작한다
        val titleLeft = leadingCenter + 12f + 12f
        val titleRight = buttonLeft - 8f   // Inset.TRAILING_GAP
        return Measured(titleLeft, titleRight - titleLeft, rowHeight, buttonRight - buttonLeft, PHONE - buttonRight)
    }

    @Test
    fun titleGetsMostOfAPhoneRow() {
        val m = measure("짧은 제목")
        // 전: 화면 여백 20 · 줄 여백 16 · 아이콘 20 · 간격 16 | 간격 16 · [⋮] 48 · 줄 여백 16 · 화면 여백 20 → 188dp
        // 후: 줄 여백 16 · 아이콘 칸 24 · 간격 12 | 간격 8 · [⋮] 48 · 4 → 248dp
        assertEquals(248f, m.titleWidth, "360dp 폭에서 제목 폭")
        assertTrue(m.titleWidth >= 0.65f * PHONE, "제목 폭이 화면의 65% 이상(전 188dp ≈ 52%)")
        assertEquals(48f, m.buttonWidth, "[⋮] 누르는 영역은 48dp")
        assertEquals(4f, m.buttonRightGap, "[⋮]는 오른쪽 끝에 붙고, 아이콘은 다른 줄의 '>'처럼 끝에서 16dp 선에 선다")
    }

    @Test
    fun titlesStartOnOneLineWhateverTheIconSize() {
        assertEquals(measure("제목", icon = 20).titleLeft, measure("제목", icon = 24).titleLeft, "상태 아이콘(20dp)과 시계·보관함 아이콘(24dp) 줄의 제목 시작")
    }

    @Test
    fun exampleTitleFitsOneLineLongTitleStopsAtTwo() {
        val one = measure("짧은 제목").rowHeight
        assertEquals(one, measure("체크리스트 정렬이 이상해, 고쳐 줘").rowHeight, "집주인 예시 제목은 한 줄")
        val two = measure("체크리스트 정렬이 이상해, 고쳐 줘 그리고 보관함 정렬도 같이 맞춰 줘").rowHeight
        val long = measure("아주 긴 제목 ".repeat(20)).rowHeight
        assertTrue(two > one, "긴 제목은 두 줄로 꺾인다")
        assertEquals(two, long, "두 줄 뒤는 말줄임 — 세 줄 이상으로 늘지 않는다")
    }

    private companion object {
        const val PHONE = 360
    }
}
