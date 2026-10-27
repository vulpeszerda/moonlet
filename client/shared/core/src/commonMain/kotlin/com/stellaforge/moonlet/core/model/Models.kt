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
) {
    val isAdmin: Boolean get() = group == GROUP_ADMIN

    companion object {
        const val GROUP_ADMIN = "admin"
        const val HOME = "home"
        const val MESSAGES = "messages"
        const val VPN = "vpn"
        const val ADMIN_MEMBERS = "admin.members"
        const val ADMIN_ROLES = "admin.roles"
        const val ADMIN_CLAUDE = "admin.claude"
    }
}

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
data class FeatureContent(val key: String, val title: String, val body: String)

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
