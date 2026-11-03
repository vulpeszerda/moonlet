package com.stellaforge.moonlet.ui.admin

import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.unit.Density
import com.stellaforge.moonlet.core.model.Member
import com.stellaforge.moonlet.core.model.RoleRef
import com.stellaforge.moonlet.core.model.UserStatus
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import kotlin.test.Test
import kotlin.test.assertEquals

/** 구성원 줄(moonlet #191, 공용 카드로 바꿈): 카드 어디를 눌러도 편집이 열린다. 편집할 수 없는 줄은 눌러도 아무 일 없다. */
@OptIn(ExperimentalComposeUiApi::class)
class MembersClickTest {
    private val kid = Member(3, "kid@example.com", "첫째", role = RoleRef("crew", "Crew"), status = UserStatus.INVITED, isOwner = false, createdAt = "")

    @Test
    fun pressAnywhereOnCardOpensEdit() {
        // 카드는 위에서부터 그려지고 높이는 40dp를 넘는다. 왼쪽(이름)·가운데·오른쪽(역할) 근처를 누른다.
        listOf(Offset(20f, 20f), Offset(180f, 30f), Offset(340f, 20f)).forEach { at ->
            var clicks = 0
            tap(at) { clicks++ }
            assertEquals(1, clicks, "at=$at")
        }
    }

    @Test
    fun notEditableRowIgnoresPress() {
        // onClick이 없으면 아무 것도 부르지 않고, 터지지도 않는다.
        tap(Offset(180f, 30f), onClick = null)
    }

    private fun tap(at: Offset, onClick: (() -> Unit)?) {
        val scene = ImageComposeScene(360, 200, Density(1f)) { MoonletTheme { MemberRow(kid, onClick) } }
        try {
            scene.render(0)
            scene.sendPointerEvent(PointerEventType.Move, at, timeMillis = 0)
            scene.sendPointerEvent(PointerEventType.Press, at, timeMillis = 10)
            scene.render(16_000_000L)
            scene.sendPointerEvent(PointerEventType.Release, at, timeMillis = 60)
            scene.render(32_000_000L)
        } finally {
            scene.close()
        }
    }
}
