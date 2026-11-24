package com.stellaforge.moonlet.core.auth

import com.russhwolf.settings.PreferencesSettings
import com.stellaforge.moonlet.core.messaging.ClientPlatform
import com.stellaforge.moonlet.core.messaging.DeviceIdentity
import java.util.prefs.Preferences
import kotlin.test.AfterTest
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNotEquals
import kotlin.test.assertNull

/** #828: 토큰을 보안 저장소로 옮기고, 업데이트해도 로그인이 이어지고, 보안 저장소가 안 되면 옛 방식으로 돈다. */
class SecureSessionStoreTest {
    private class Memory : SessionStore {
        var value: String? = null
        var writes = 0
        var reads = 0
        override fun readToken(): String? { reads++; return value }
        override fun writeToken(token: String?) { writes++; value = token }
    }

    private class Broken : SessionStore {
        override fun readToken(): String? = error("잠김")
        override fun writeToken(token: String?) = error("잠김")
    }

    private val node = Preferences.userRoot().node("moonlet-test-${System.nanoTime()}")

    @AfterTest
    fun cleanup() = node.removeNode()

    @Test
    fun movesLegacyTokenOnFirstRunAndRemovesIt() {
        val legacy = Memory().apply { value = "tok-old" }
        val secure = Memory()
        val store = SecureSessionStore(secure, legacy)
        assertEquals("tok-old", store.readToken()) // 업데이트해도 다시 로그인하지 않는다
        assertEquals("tok-old", secure.value)
        assertNull(legacy.value)
        // 다음 실행: 보안 저장소에서 읽는다
        assertEquals("tok-old", SecureSessionStore(secure, legacy).readToken())
    }

    @Test
    fun realLegacySettingsStoreIsMigrated() {
        val legacy = SettingsSessionStore(PreferencesSettings(node))
        legacy.writeToken("tok-pref")
        val secure = Memory()
        assertEquals("tok-pref", SecureSessionStore(secure, legacy).readToken())
        assertNull(node.get("moonlet.session_token", null))
        assertEquals("tok-pref", secure.value)
    }

    @Test
    fun writesGoToSecureOnlyAndSignOutClearsBoth() {
        val legacy = Memory()
        val secure = Memory()
        val store = SecureSessionStore(secure, legacy)
        assertNull(store.readToken())
        store.writeToken("tok-new")
        assertEquals("tok-new", secure.value)
        assertNull(legacy.value)
        val readsBefore = secure.reads
        repeat(3) { assertEquals("tok-new", store.readToken()) } // 요청마다 보안 저장소를 다시 열지 않는다
        assertEquals(readsBefore, secure.reads)
        legacy.value = "stale"
        store.writeToken(null)
        assertNull(store.readToken())
        assertNull(secure.value)
        assertNull(legacy.value)
    }

    @Test
    fun brokenSecureStoreFallsBackToLegacy() {
        val legacy = Memory().apply { value = "tok-old" }
        val store = SecureSessionStore(Broken(), legacy)
        assertEquals("tok-old", store.readToken())
        assertEquals("tok-old", legacy.value) // 못 옮겼으면 지우지 않는다
        store.writeToken("tok-2")
        assertEquals("tok-2", legacy.value)
        assertEquals("tok-2", SecureSessionStore(Broken(), legacy).readToken())
    }

    @Test
    fun deviceIdMovesToNoBackupStoreAndStaysTheSame() {
        val legacy = PreferencesSettings(node.node("default"))
        val noBackup = PreferencesSettings(node.node("no-backup"))
        val before = DeviceIdentity(ClientPlatform.Android, legacy).deviceId
        val after = DeviceIdentity(ClientPlatform.Android, noBackup, legacy = legacy).deviceId
        assertEquals(before, after) // 업데이트해도 같은 기기
        assertNull(legacy.getStringOrNull("moonlet.device_id")) // 백업되는 자리에서 지웠다
        assertEquals(after, DeviceIdentity(ClientPlatform.Android, noBackup, legacy = legacy).deviceId)
        // 복원된 새 폰(백업 제외 저장소가 비고 옛 자리도 빔)은 새 ID를 받는다
        val restored = DeviceIdentity(ClientPlatform.Android, PreferencesSettings(node.node("restored")), legacy = legacy).deviceId
        assertNotEquals(after, restored)
    }
}
