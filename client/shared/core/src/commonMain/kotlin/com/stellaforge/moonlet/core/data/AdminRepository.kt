package com.stellaforge.moonlet.core.data

import com.stellaforge.moonlet.core.model.Member
import com.stellaforge.moonlet.core.model.MemberUpdateRequest
import com.stellaforge.moonlet.core.model.Permission
import com.stellaforge.moonlet.core.model.Role
import com.stellaforge.moonlet.core.model.RoleCreateRequest
import com.stellaforge.moonlet.core.model.RoleUpdateRequest
import com.stellaforge.moonlet.core.model.UserStatus
import com.stellaforge.moonlet.core.network.MoonletApi

class AdminRepository(private val api: MoonletApi) {
    suspend fun members(): List<Member> = api.members()

    suspend fun invite(email: String, roleKey: String): Member = api.invite(email.trim(), roleKey)

    suspend fun changeRole(member: Member, roleKey: String): Member =
        api.updateMember(member.id, MemberUpdateRequest(roleKey = roleKey))

    suspend fun setEnabled(member: Member, enabled: Boolean): Member =
        api.updateMember(member.id, MemberUpdateRequest(status = if (enabled) UserStatus.ACTIVE else UserStatus.DISABLED))

    suspend fun remove(member: Member) = api.removeMember(member.id)

    suspend fun logoutAll(member: Member) = api.logoutAll(member.id)

    suspend fun permissions(): List<Permission> = api.permissions()

    suspend fun roles(): List<Role> = api.roles()

    suspend fun createRole(key: String, name: String, permissions: Set<String>): Role =
        api.createRole(RoleCreateRequest(key.trim(), name.trim(), permissions.sorted()))

    suspend fun renameRole(role: Role, name: String): Role =
        api.updateRole(role.key, RoleUpdateRequest(name = name.trim()))

    suspend fun setPermissions(role: Role, permissions: Set<String>): Role =
        api.updateRole(role.key, RoleUpdateRequest(permissions = permissions.sorted()))

    suspend fun deleteRole(role: Role) = api.deleteRole(role.key)
}
