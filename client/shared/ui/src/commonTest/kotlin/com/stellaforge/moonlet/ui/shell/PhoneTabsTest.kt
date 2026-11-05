package com.stellaforge.moonlet.ui.shell

import com.stellaforge.moonlet.core.model.Me
import com.stellaforge.moonlet.core.model.Member
import com.stellaforge.moonlet.core.model.Menu
import com.stellaforge.moonlet.core.model.RoleRef
import com.stellaforge.moonlet.core.model.UserStatus
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull

/** 폰 하단 막대(메뉴 3안 UP-63): 맨 왼쪽 홈 + pin 순 메뉴 + 맨 끝 '전체'('홈' 권한이 없으면 '전체'=나), 처음 화면 = 맨 왼쪽 칸. */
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
    fun ownerBarIsHomeThenPinnedMenusThenAll() {
        val owner = me(home, chat, todo, vpn, tf)
        val tabs = phoneTabs(owner)
        assertEquals(listOf("홈", "대화", "할 일", "TF", "전체"), tabs.map { it.label })
        // 맨 왼쪽은 서버 메뉴 '홈'의 이름·아이콘을 그대로 쓰고, 앱을 열면 처음 보인다
        assertEquals(Menu.HOME, tabs.first().key)
        assertEquals(home.iconPath, tabs.first().iconPath)
        assertEquals(Menu.HOME, startKey(owner))
        // 맨 끝 '전체'는 모든 메뉴 목록(서버 화면 home/all)을 연다
        assertEquals(ALL, tabs.last().key)
        // 막대에 없는 메뉴·'나'는 '전체' 칸이 선택된 채 연다
        assertEquals(ALL, activeTab(tabs, Menu.VPN))
        assertEquals(ALL, activeTab(tabs, ME))
        assertEquals("tf", activeTab(tabs, "tf"))
    }

    @Test
    fun ownerBarIsHomeGriffinTfMediaAll() {
        // 집주인 결정(2026-11-06, LEADER-463): 하단 탭은 [홈 · 그리핀 · TF · 미디어 · 전체].
        // 서버 catalog.py의 pin(그리핀=1·TF=2·미디어=3)과 메뉴 order(미디어 9 · TF 105 · 그리핀 126)를 그대로 쓴다 — order가 아니라 pin 순이다.
        val studio = menu("studio", "미디어 스튜디오", 9, pin = 3)
        val tfMenu = menu("tf", "TF", 105, pin = 2, group = "admin")
        val griffin = menu("admin.cc", "그리핀", 126, pin = 1, group = "admin")
        val tabs = phoneTabs(me(home, studio, vpn, tfMenu, griffin))
        assertEquals(listOf(Menu.HOME, "admin.cc", "tf", "studio", ALL), tabs.map { it.key })
    }

    @Test
    fun familyBarHasHomeTwoMenusAndAll() {
        assertEquals(listOf("홈", "대화", "할 일", "전체"), phoneTabs(me(home, chat, todo)).map { it.label })
    }

    @Test
    fun allIsAScreenOpenedWithHomePermission() {
        val all = selectedMenu(me(home, chat), ALL)
        assertEquals(ALL, all?.key)
        assertEquals("전체", all?.title)
        assertNull(selectedMenu(me(chat), ALL))
        assertEquals(chat, selectedMenu(me(home, chat), Menu.MESSAGES))
    }

    @Test
    fun withoutHomeStartsOnFirstPinAndAllOpensMe() {
        assertEquals(Menu.HOME, startKey(me(home, vpn)))
        assertEquals(Menu.MESSAGES, startKey(me(chat, todo)))
        assertEquals(listOf(Menu.MESSAGES, Menu.CHECKLIST, ME), phoneTabs(me(chat, todo)).map { it.key })
        assertEquals(listOf("전체"), phoneTabs(me(vpn)).map { it.label })
    }

    @Test
    fun atMostFiveTabs() {
        val many = (1..6).map { menu("m$it", "메뉴$it", it, pin = 7 - it) }
        assertEquals(listOf("홈", "메뉴6", "메뉴5", "메뉴4", "전체"), phoneTabs(me(home, *many.toTypedArray())).map { it.label })
    }

    @Test
    fun badgesFollowServerKeysAndAllSumsMenusOffTheBar() {
        val tabs = phoneTabs(me(home, chat, todo, vpn, tf), mapOf(Menu.CHECKLIST to 3, "tf" to 120, Menu.VPN to 2))
        assertEquals(listOf(0, 0, 3, 120, 2), tabs.map { it.badge })  // 홈 · 대화 · 할 일 · TF · 전체(=VPN)
        assertEquals(listOf(0, 0, 0, 0, 0), phoneTabs(me(home, chat, todo, vpn, tf)).map { it.badge })
    }

    @Test
    fun oldServerWithoutPinsKeepsHomeAndAll() {
        val old = me(Menu(Menu.HOME, "홈", "main", 0), Menu(Menu.MESSAGES, "메시지", "main", 5))
        assertEquals(listOf("홈", "전체"), phoneTabs(old).map { it.label })
    }

    @Test
    fun tabsCarryOutlinedIconForUnselectedState() {
        // 안 고른 칸은 윤곽 모양(moonlet #180). 서버가 안 주면(옛 서버) null — 막대는 채운 모양을 그대로 쓴다.
        val withOutline = Menu(Menu.HOME, "홈", "main", 0, iconPath = "M1,1z", iconPathOutlined = "M2,2z")
        assertEquals(listOf("M2,2z", null), phoneTabs(me(withOutline)).map { it.iconPathOutlined })
        assertEquals(null, phoneTabs(me(home)).first().iconPathOutlined)
    }
}
