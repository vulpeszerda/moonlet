package com.stellaforge.moonlet.core.model

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

@Serializable
data class ServerConfig(
    @SerialName("dev_auth") val devAuth: Boolean,
    @SerialName("google_auth") val googleAuth: Boolean,
)

@Serializable
data class Menu(
    val key: String,
    val title: String,
    val group: String,
    val order: Int,
    /** 아이콘 이름과 경로 데이터(서버 ui/icons.py). 경로째 오므로 새 아이콘도 앱 배포 없이 그린다. */
    val icon: String? = null,
    @SerialName("icon_path") val iconPath: String? = null,
    /** 하단 막대의 안 고른 칸에 그리는 윤곽 모양(moonlet #180). 없으면 [iconPath]를 쓴다. */
    @SerialName("icon_path_outlined") val iconPathOutlined: String? = null,
    /** 폰 하단 막대 순서. 없으면 막대에 두지 않고 '전체' 화면에서 연다. */
    val pin: Int? = null,
    /** 묶음 제목(서버 catalog.GROUPS). 데스크톱 사이드바가 폰 '전체' 화면과 같은 묶음 머리로 쓴다. ""면 머리 없음(홈). */
    @SerialName("group_title") val groupTitle: String = "",
) {
    companion object {
        const val HOME = "home"
        const val MESSAGES = "messages"
        const val CHECKLIST = "checklist"
        const val VPN = "vpn"
        const val ADMIN_MEMBERS = "admin.members"
        const val ADMIN_ROLES = "admin.roles"
        const val ADMIN_CLAUDE = "admin.claude"
        /** 'AI 사용량'(UP-262) — 'Claude' 로그인은 이 메뉴 스택 안의 앱 화면이다(렌더러 28). */
        const val ADMIN_USAGE = "admin.usage"
        const val GRIFFIN = "admin.cc"
        const val MAX_PINS = 4
    }
}

/** 폰 하단 막대에 둘 메뉴: pin 순, 최대 [Menu.MAX_PINS]개. 맨 끝 '전체' 칸은 앱이 붙인다. */
fun List<Menu>.pinned(): List<Menu> = filter { it.pin != null }.sortedBy { it.pin }.take(Menu.MAX_PINS)

/**
 * GET /api/ui/badges — 메뉴 키 → 사람이 아직 할 것의 수(0은 없음). 어느 메뉴에 붙일지는 서버가 정한다.
 * [quiet]는 사이드바에만 붙이고 폰 하단 막대 '전체' 합에는 더하지 않는 수(LEADER-1000 — 지금 서버는 비워 보낸다).
 * [new]는 숫자 대신 "N" 표시를 켤 메뉴 키(브리핑 새 기사, 집주인 지시 LEADER-1033 · 결정 UP-299 A). 같은 칸에 수가 있으면 수가 먼저.
 */
@Serializable
data class MenuBadges(
    val badges: Map<String, Int> = emptyMap(),
    val quiet: Map<String, Int> = emptyMap(),
    val new: List<String> = emptyList(),
)

@Serializable
data class RoleRef(val key: String, val name: String)

@Serializable
enum class UserStatus {
    @SerialName("invited") INVITED,
    @SerialName("active") ACTIVE,
    @SerialName("disabled") DISABLED,
}

@Serializable
data class Member(
    val id: Int,
    val email: String,
    @SerialName("display_name") val displayName: String? = null,
    @SerialName("picture_url") val pictureUrl: String? = null,
    val role: RoleRef,
    val status: UserStatus,
    @SerialName("is_owner") val isOwner: Boolean,
    @SerialName("created_at") val createdAt: String,
    @SerialName("last_login_at") val lastLoginAt: String? = null,
) {
    val label: String get() = displayName ?: email
}

@Serializable
data class Me(
    val user: Member,
    val permissions: List<String>,
    val menus: List<Menu>,
) {
    fun can(permission: String): Boolean = permission in permissions
}

@Serializable
data class Permission(val key: String, val title: String, val group: String)

@Serializable
data class Role(
    val key: String,
    val name: String,
    @SerialName("is_system") val isSystem: Boolean,
    val editable: Boolean,
    val permissions: List<String>,
    @SerialName("member_count") val memberCount: Int,
)

@Serializable
internal data class LoginResponse(
    @SerialName("access_token") val accessToken: String,
    val me: Me,
)

@Serializable
internal data class GoogleLoginRequest(@SerialName("id_token") val idToken: String)

@Serializable
internal data class DevLoginRequest(val email: String)

@Serializable
internal data class InviteRequest(val email: String, @SerialName("role_key") val roleKey: String)

@Serializable
internal data class MemberUpdateRequest(
    @SerialName("role_key") val roleKey: String? = null,
    val status: UserStatus? = null,
)

@Serializable
internal data class RoleCreateRequest(val key: String, val name: String, val permissions: List<String>)

@Serializable
internal data class RoleUpdateRequest(val name: String? = null, val permissions: List<String>? = null)
