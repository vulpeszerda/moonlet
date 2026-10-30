package com.stellaforge.moonlet.ui.shell

import com.stellaforge.moonlet.core.model.Me
import com.stellaforge.moonlet.core.model.Member
import com.stellaforge.moonlet.core.model.Menu
import com.stellaforge.moonlet.core.model.RoleRef
import com.stellaforge.moonlet.core.model.UserStatus
import kotlin.test.Test
import kotlin.test.assertEquals

/** 폰 하단 막대(메뉴 3안): pin 순 메뉴 + 맨 끝 홈('홈' 권한이 없으면 '전체'=나), 처음 화면 = 첫 막대 메뉴. */
class PhoneTabsTest {
    private fun me(vararg menus: Menu) = Me(
        user = Member(1, "a@example.com", "엄마", role = RoleRef("crew", "Crew"), status = UserStatus.ACTIVE, isOwner = false, createdAt = ""),
        permissions = emptyList(),
        menus = menus.toList(),
    )

    private fun menu(key: String, title: String, order: Int, pin: Int? = null, group: String = "main") =
        Menu(key, title, group, order, icon = "star", iconPath = "M0,0z", pin = pin)

    private val home = menu(Menu.HOME, "홈", 0)
    private val chat = menu(Menu.MESSAGES, "대화", 5, pin = 1)
    private val todo = menu(Menu.CHECKLIST, "할 일", 6, pin = 2)
    private val vpn = menu(Menu.VPN, "VPN", 8)
    private val tf = menu("tf", "TF", 105, pin = 3, group = "admin")

    @Test
    fun ownerBarIsPinnedMenusThenAll() {
        val owner = me(home, chat, todo, vpn, tf)
        val tabs = phoneTabs(owner)
        // 끝 칸은 서버 메뉴 '홈'의 이름·아이콘을 그대로 쓴다(넓은 화면 사이드바와 같은 이름)
        assertEquals(listOf("대화", "할 일", "TF", "홈"), tabs.map { it.label })
        assertEquals(Menu.HOME, tabs.last().key)
        assertEquals(home.iconPath, tabs.last().iconPath)
        assertEquals(Menu.MESSAGES, startKey(owner))
        // 막대에 없는 메뉴·'나'는 '전체' 칸이 선택된 채 연다
        assertEquals(Menu.HOME, activeTab(tabs, Menu.VPN))
        assertEquals(Menu.HOME, activeTab(tabs, ME))
        assertEquals("tf", activeTab(tabs, "tf"))
    }

    @Test
    fun familyBarHasTwoMenusAndAll() {
        assertEquals(listOf("대화", "할 일", "홈"), phoneTabs(me(home, chat, todo)).map { it.label })
    }

    @Test
    fun withoutPinsStartsOnAllAndWithoutHomeAllOpensMe() {
        assertEquals(Menu.HOME, startKey(me(home, vpn)))
        assertEquals(listOf(ME), phoneTabs(me(vpn)).map { it.key })
        assertEquals(listOf("전체"), phoneTabs(me(vpn)).map { it.label })
    }

    @Test
    fun atMostFourPinnedMenus() {
        val many = (1..6).map { menu("m$it", "메뉴$it", it, pin = 7 - it) }
        assertEquals(listOf("메뉴6", "메뉴5", "메뉴4", "메뉴3", "홈"),phoneTabs(me(home, *many.toTypedArray())).map { it.label })
    }

    @Test
    fun badgesFollowServerKeysAndAllSumsMenusOffTheBar() {
        val tabs = phoneTabs(me(home, chat, todo, vpn, tf), mapOf(Menu.CHECKLIST to 3, "tf" to 120, Menu.VPN to 2))
        assertEquals(listOf(0, 3, 120, 2), tabs.map { it.badge })  // 대화 · 할 일 · TF · 전체(=VPN)
        assertEquals(listOf(0, 0, 0, 0), phoneTabs(me(home, chat, todo, vpn, tf)).map { it.badge })
    }

    @Test
    fun oldServerWithoutPinsKeepsJustAll() {
        val old = me(Menu(Menu.HOME, "홈", "main", 0), Menu(Menu.MESSAGES, "메시지", "main", 5))
        assertEquals(listOf("홈"), phoneTabs(old).map { it.label })
    }
}
