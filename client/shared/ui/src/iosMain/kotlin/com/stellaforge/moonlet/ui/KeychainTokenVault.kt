@file:OptIn(ExperimentalForeignApi::class, BetaInteropApi::class)
@file:Suppress("CAST_NEVER_SUCCEEDS") // Kotlin String → NSString은 K/N에서 그대로 이어진다

package com.stellaforge.moonlet.ui

import com.stellaforge.moonlet.core.auth.SessionStore
import kotlinx.cinterop.BetaInteropApi
import kotlinx.cinterop.CPointer
import kotlinx.cinterop.ExperimentalForeignApi
import kotlinx.cinterop.alloc
import kotlinx.cinterop.memScoped
import kotlinx.cinterop.ptr
import kotlinx.cinterop.value
import platform.CoreFoundation.CFDictionaryAddValue
import platform.CoreFoundation.CFDictionaryCreateMutable
import platform.CoreFoundation.CFMutableDictionaryRef
import platform.CoreFoundation.CFRelease
import platform.CoreFoundation.CFTypeRef
import platform.CoreFoundation.CFTypeRefVar
import platform.CoreFoundation.kCFBooleanTrue
import platform.CoreFoundation.kCFTypeDictionaryKeyCallBacks
import platform.CoreFoundation.kCFTypeDictionaryValueCallBacks
import platform.Foundation.CFBridgingRelease
import platform.Foundation.CFBridgingRetain
import platform.Foundation.NSData
import platform.Foundation.NSString
import platform.Foundation.NSUTF8StringEncoding
import platform.Foundation.create
import platform.Foundation.dataUsingEncoding
import platform.Security.SecItemAdd
import platform.Security.SecItemCopyMatching
import platform.Security.SecItemDelete
import platform.Security.errSecItemNotFound
import platform.Security.errSecSuccess
import platform.Security.kSecAttrAccessible
import platform.Security.kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly
import platform.Security.kSecAttrAccount
import platform.Security.kSecAttrService
import platform.Security.kSecClass
import platform.Security.kSecClassGenericPassword
import platform.Security.kSecMatchLimit
import platform.Security.kSecMatchLimitOne
import platform.Security.kSecReturnData
import platform.Security.kSecValueData

/**
 * iOS: 세션 토큰을 Keychain에 둔다(#828). `ThisDeviceOnly`라 iCloud 백업·기기 이전으로 새 기기에 따라가지 않는다.
 * 실패하면 예외를 던진다 — [com.stellaforge.moonlet.core.auth.SecureSessionStore]가 옛 방식(NSUserDefaults)으로 돌아간다.
 */
internal class KeychainTokenVault : SessionStore {
    override fun readToken(): String? = memScoped {
        val query = query(kSecReturnData to kCFBooleanTrue, kSecMatchLimit to kSecMatchLimitOne)
        val result = alloc<CFTypeRefVar>()
        val status = SecItemCopyMatching(query, result.ptr)
        CFRelease(query)
        when (status) {
            errSecItemNotFound -> null
            errSecSuccess -> (CFBridgingRelease(result.value) as? NSData)
                ?.let { NSString.create(data = it, encoding = NSUTF8StringEncoding)?.toString() }
            else -> error("Keychain 읽기 실패($status)")
        }
    }

    override fun writeToken(token: String?) {
        val base = query()
        val deleted = SecItemDelete(base)
        CFRelease(base)
        check(deleted == errSecSuccess || deleted == errSecItemNotFound) { "Keychain 지우기 실패($deleted)" }
        if (token == null) return

        val data = (token as NSString).dataUsingEncoding(NSUTF8StringEncoding) ?: error("토큰 인코딩 실패")
        val dataRef = CFBridgingRetain(data)
        val add = query(kSecValueData to dataRef, kSecAttrAccessible to kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly)
        val status = SecItemAdd(add, null)
        CFRelease(add)
        CFRelease(dataRef)
        check(status == errSecSuccess) { "Keychain 쓰기 실패($status)" }
    }

    /** 이 앱의 토큰 항목을 가리키는 질의 + [extra]. 쓴 뒤 CFRelease 한다. */
    private fun query(vararg extra: Pair<CPointer<*>?, CFTypeRef?>): CFMutableDictionaryRef? {
        val dict = CFDictionaryCreateMutable(null, 0, kCFTypeDictionaryKeyCallBacks.ptr, kCFTypeDictionaryValueCallBacks.ptr)
        val service = CFBridgingRetain(SERVICE as NSString)
        val account = CFBridgingRetain(ACCOUNT as NSString)
        CFDictionaryAddValue(dict, kSecClass, kSecClassGenericPassword)
        CFDictionaryAddValue(dict, kSecAttrService, service)
        CFDictionaryAddValue(dict, kSecAttrAccount, account)
        extra.forEach { (key, value) -> CFDictionaryAddValue(dict, key, value) }
        CFRelease(service)
        CFRelease(account)
        return dict
    }

    private companion object {
        const val SERVICE = "com.stellaforge.moonlet.session"
        const val ACCOUNT = "session_token"
    }
}
