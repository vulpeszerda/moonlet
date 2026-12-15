package com.stellaforge.moonlet.ui.shell

import com.stellaforge.moonlet.core.model.Me
import com.stellaforge.moonlet.core.model.Member
import com.stellaforge.moonlet.core.model.Menu
import com.stellaforge.moonlet.core.model.RoleRef
import com.stellaforge.moonlet.core.model.UserStatus
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNull
import kotlin.test.assertTrue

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

    // 서버 catalog.py의 pin(그리핀=1·TF=2·브리핑=3·미디어=4)과 메뉴 order(TF 10 · 그리핀 11 · 미디어 20 · 브리핑 22)
    private val tfMenu = menu("tf", "TF", 10, pin = 2, group = "work")
    private val griffin = menu("admin.cc", "그리핀", 11, pin = 1, group = "work")
    private val studio = menu("studio", "미디어 스튜디오", 20, pin = 4, group = "media")
    private val news = menu("news", "브리핑", 22, pin = 3, group = "media")

    @Test
    fun ownerBarIsHomeGriffinTfBriefingAll() {
        // 집주인 지시(2026-11-24, LEADER-1033 "이 메뉴를 미디어 스튜디오 대신 탭에서 보이게해", UX-298): 하단 탭은
        // [홈 · 그리핀 · TF · 브리핑 · 전체] — 옛 결정 LEADER-463의 미디어 자리에 브리핑. 미디어는 '전체'에서 연다.
        // order가 아니라 pin 순이다. 전체 메뉴 순서를 바꿔도 하단 탭은 그대로.
        val tabs = phoneTabs(me(home, tfMenu, griffin, studio, news, vpn))
        assertEquals(listOf(Menu.HOME, "admin.cc", "tf", "news", ALL), tabs.map { it.key })
        assertEquals(ALL, activeTab(tabs, "studio"))
    }

    @Test
    fun crewWithoutBriefingKeepsMediaOnTheBar() {
        // 브리핑 권한이 없는 가족(Crew)은 지금처럼 [홈 · 미디어 스튜디오 · 전체](LEADER-1033 — studio pin=4가 그 사람의 첫 pin)
        assertEquals(listOf(Menu.HOME, "studio", ALL), phoneTabs(me(home, studio, vpn)).map { it.key })
    }

    @Test
    fun newMarkOnItsTabOnlyAndNotSummedIntoAll() {
        // 브리핑 새 기사 "N"(결정 UP-299 A): 그 칸에만, '전체' 합에는 안 더한다. 같은 칸에 수가 있으면 수가 먼저(TabBadge).
        val owner = me(home, tfMenu, griffin, studio, news, vpn)
        val tabs = phoneTabs(owner, mapOf(Menu.VPN to 2), marks = setOf("news", "studio"))
        assertEquals(listOf(false, false, false, true, false), tabs.map { it.mark })  // 미디어는 막대에 없어 '전체'에도 안 붙는다
        assertEquals(listOf(0, 0, 0, 0, 2), tabs.map { it.badge })
        assertEquals(listOf(false, false, false, false, false), phoneTabs(owner).map { it.mark })
    }

    @Test
    fun sidebarHeadsEachGroupOnceInServerOrder() {
        // 데스크톱 사이드바는 폰 '전체'와 같은 묶음(집주인 지시 LEADER-650): 서버 순서 그대로, 묶음이 바뀌는 곳에 제목, 홈은 제목 없음
        fun m(key: String, group: String, title: String) = Menu(key, key, group, 0, groupTitle = title)
        val menus = listOf(m("home", "home", ""), m("tf", "work", "작업"), m("admin.cc", "work", "작업"),
                           m("studio", "media", "미디어"), m("admin.usage", "admin", "관리"))
        assertEquals(listOf(null, "작업", null, "미디어", "관리"), menus.indices.map { sidebarHeader(menus, it) })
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
    fun unknownMenuKeyAsksForFreshMenusInsteadOfGoingHome() {
        // LEADER-1355: 앱이 떠 있는 동안 서버에 '요리'(cooking)가 생겼다. 앱이 든 목록에는 없어, 전에는 '전체'에서 눌러도 홈으로 튕겼다.
        // 이제 모르는 키는 목록을 다시 받을 신호다 — 아는 키·'전체'·'나'는 다시 받지 않는다.
        val old = me(home, chat, vpn)
        assertTrue(needsMenuRefresh(old, "cooking"))
        assertTrue(needsMenuRefresh(old, "people"))
        assertFalse(needsMenuRefresh(old, Menu.VPN))
        assertFalse(needsMenuRefresh(old, ALL))
        assertFalse(needsMenuRefresh(old, ME))
        // 다시 받은 목록에 있으면 그 메뉴가 열린다
        val fresh = me(home, chat, vpn, menu("cooking", "요리", 30), menu("people", "생일·기념일", 31))
        assertFalse(needsMenuRefresh(fresh, "cooking"))
        assertEquals("요리", selectedMenu(fresh, "cooking")?.title)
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
    fun quietCountsStayOffThePhoneAllTab() {
        // LEADER-1000·UX-278: 브리핑 새 소식 수(quiet)는 사이드바에만 — '전체' 칸 합에 더하지 않는다. 칸 자기 수로는 쓴다(접힌 사이드바).
        val quiet = mapOf("news" to 12, "tf" to 9)
        val tabs = phoneTabs(me(home, chat, todo, vpn, tf), mapOf(Menu.VPN to 2), quiet)
        assertEquals(listOf(0, 0, 0, 9, 2), tabs.map { it.badge })  // TF는 badges가 없어 quiet 9 · 전체 = VPN 2만(브리핑 12 안 더함)
        assertEquals(12, sidebarCount("news", emptyMap(), quiet))
        assertEquals(5, sidebarCount("tf", mapOf("tf" to 5), quiet))  // badges가 먼저
        assertEquals(0, sidebarCount(Menu.VPN, emptyMap(), quiet))
        assertEquals(listOf("human", "human", "accent", "accent"), listOf("tf", Menu.GRIFFIN, "news", Menu.CHECKLIST).map(::countTone))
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
