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

    @Test
    fun myRowOpensButOtherOwnerRowDoesNot() {
        // #822: 내 줄은 눌러 '내 대화상자'를 연다(집주인인 나 포함). 남인 집주인 줄은 그대로 안 눌린다.
        val me = kid.copy(id = 1, status = UserStatus.ACTIVE)
        val owner = kid.copy(id = 2, displayName = "아빠", isOwner = true, status = UserStatus.ACTIVE)
        assertEquals(listOf(1), tapListDown(listOf(me), meId = 1))
        assertEquals(listOf(1), tapListDown(listOf(me.copy(isOwner = true)), meId = 1))
        assertEquals(emptyList(), tapListDown(listOf(owner), meId = 1))
    }

    @Test
    fun logoutAllRowFollowsServerRule() {
        // 서버 admin.logout_member_everywhere와 같은 규칙: 집주인은 집주인만, Captain은 Captain만, 나는 늘.
        val crew = kid.copy(id = 1, status = UserStatus.ACTIVE)
        val captain = kid.copy(id = 2, role = RoleRef("captain", "Captain"))
        val owner = kid.copy(id = 3, isOwner = true, role = RoleRef("captain", "Captain"))
        assertEquals(true, canLogoutAll(crew, crew))
        assertEquals(true, canLogoutAll(kid, crew))
        assertEquals(false, canLogoutAll(captain, crew))
        assertEquals(false, canLogoutAll(owner, crew))
        assertEquals(true, canLogoutAll(captain, owner))
        assertEquals(true, canLogoutAll(kid.copy(status = UserStatus.DISABLED), crew))
    }

    /** 목록 화면 가운데를 위에서 아래로 차례로 눌러 onEdit으로 열린 구성원 id를 모은다(같은 id는 한 번). */
    private fun tapListDown(members: List<Member>, meId: Int): List<Int> {
        val opened = linkedSetOf<Int>()
        val scene = ImageComposeScene(360, 400, Density(1f)) {
            MoonletTheme { MembersContent(members, meId, loading = false, error = null, onInvite = {}, onEdit = { opened += it.id }) }
        }
        try {
            var t = 0L
            scene.render(0)
            for (y in 10..390 step 20) {
                val at = Offset(150f, y.toFloat())
                scene.sendPointerEvent(PointerEventType.Move, at, timeMillis = t)
                scene.sendPointerEvent(PointerEventType.Press, at, timeMillis = t + 10)
                scene.render((t + 16) * 1_000_000L)
                scene.sendPointerEvent(PointerEventType.Release, at, timeMillis = t + 60)
                scene.render((t + 80) * 1_000_000L)
                t += 1_000
            }
        } finally {
            scene.close()
        }
        return opened.toList()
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
