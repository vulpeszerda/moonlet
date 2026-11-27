package com.stellaforge.moonlet.core.update

import kotlinx.coroutines.runBlocking
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull

/** 업데이트 뒤 첫 실행 팝업(LEADER-1159)의 "언제 뜨나" 표 — 다섯 경우와 닫으면 다시 안 뜨는지. */
class ReleaseNotesNoticeTest {
    private class Store(override var seenCode: Int?) : SeenReleaseStore

    private class Installer(override val currentVersionCode: Int) : AppInstaller {
        override val platformKey = "android"
        override suspend fun downloadAndInstall(release: AppRelease, download: UpdateDownload, onProgress: (Float) -> Unit) =
            InstallResult.Started
    }

    private val calls = mutableListOf<Triple<String, Int, Int>>()
    private fun notice(store: Store, current: Int = 122, result: () -> ReleaseNotes) =
        ReleaseNotesNotice(Installer(current), store) { p, a, u -> calls += Triple(p, a, u); result() }

    private val four = ReleaseNotes("0.1.118", (122 downTo 119).map { ReleaseNote(it, "0.1.$it", "11월 27일", "변경 $it") })

    @Test
    fun olderSeenShowsSkippedVersionsAndDismissRecords() = runBlocking {
        val store = Store(118)
        val n = notice(store) { four }
        assertEquals(four, n.load())
        assertEquals(listOf(Triple("android", 118, 122)), calls)
        assertEquals(118, store.seenCode) // 닫기 전에는 기록하지 않는다
        n.dismiss()
        assertEquals(122, store.seenCode)
        assertNull(n.load()) // 닫은 뒤 다시 열면 안 뜬다
        assertEquals(1, calls.size)
    }

    @Test
    fun sameOrNewerSeenDoesNotShow() = runBlocking {
        assertNull(notice(Store(122)) { four }.load())
        assertNull(notice(Store(130)) { four }.load())
        assertEquals(0, calls.size)
    }

    @Test
    fun freshInstallRecordsWithoutShowing() = runBlocking {
        val store = Store(null)
        val n = notice(store) { four }
        n.onStart(signedIn = false)
        assertEquals(122, store.seenCode)
        assertNull(n.load())
        assertEquals(0, calls.size)
    }

    @Test
    fun existingSignedInDeviceWithoutRecordShowsCurrentVersionOnly() = runBlocking {
        val store = Store(null)
        val one = ReleaseNotes("0.1.121", listOf(ReleaseNote(122, "0.1.122", "11월 27일", "변경 122")))
        val n = notice(store) { one }
        n.onStart(signedIn = true)
        assertNull(store.seenCode)
        // 지금 버전 하나만 묻고, 부제에 "이전 → 지금"을 쓰지 않게 이전 이름은 지운다
        assertEquals(one.copy(fromVersionName = null), n.load())
        assertEquals(listOf(Triple("android", 121, 122)), calls)
    }

    @Test
    fun failureDoesNotRecordAndEmptyRecordsOnly() = runBlocking {
        val store = Store(118)
        assertNull(notice(store) { throw IllegalStateException("offline") }.load())
        assertEquals(118, store.seenCode) // 다음 실행에 다시 시도
        assertNull(notice(store) { ReleaseNotes("0.1.118", emptyList()) }.load())
        assertEquals(122, store.seenCode)
    }

    @Test
    fun platformsWithoutInstallerDoNothing() = runBlocking {
        val store = Store(null)
        val n = ReleaseNotesNotice(null, store) { _, _, _ -> four }
        n.onStart(signedIn = false)
        assertNull(n.load())
        n.dismiss()
        assertNull(store.seenCode)
    }
}
