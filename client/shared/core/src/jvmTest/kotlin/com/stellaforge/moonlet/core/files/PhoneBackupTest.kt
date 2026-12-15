package com.stellaforge.moonlet.core.files

import com.russhwolf.settings.PropertiesSettings
import com.stellaforge.moonlet.core.network.ApiException
import kotlinx.coroutines.runBlocking
import java.util.Properties
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNull
import kotlin.test.assertTrue

/**
 * 휴대폰 자동 백업(LEADER-1361 8번, UX-434 #8): 맥미니 `~/Moonlet 백업/<기기 이름>/사진·다운로드`로 복사.
 * 같은 이름·크기는 다시 안 보냄 · 이름만 같으면 "이름 (2)"(서버 rename) · 한 번 돌 때 기록 한 줄 · 맥미니가 안 닿으면 이유를 남긴다.
 */
@OptIn(kotlin.time.ExperimentalTime::class)
class PhoneBackupTest {
    private class FakeServer : BackupServer {
        val files = mutableMapOf<String, Long>()  // 경로 → 크기
        val dirs = mutableSetOf("/Users/stella")
        val logs = mutableListOf<BackupLogBody>()
        var down = false
        var truncate = false
        override suspend fun home() = check().let { "/Users/stella" }
        override suspend fun ensureDir(path: String) { check(); require(path.substringBeforeLast('/') in dirs) { "부모 없음 $path" }; dirs += path }
        override suspend fun list(dir: String): FileList? {
            check()
            if (dir !in dirs) return null
            val inDir = files.filterKeys { it.substringBeforeLast('/') == dir }
            val entries = inDir.map { (p, s) -> FileEntry(p.substringAfterLast('/'), p, "file", s) }
            return if (truncate) FileList(dir, entries = emptyList(), total = entries.size, truncated = entries.isNotEmpty()) else FileList(dir, entries = entries, total = entries.size)
        }
        override suspend fun size(path: String): Long? = check().let { files[path] }
        override suspend fun upload(dir: String, name: String, size: Long, read: suspend (Long, Int) -> ByteArray): Boolean {
            check()
            val bytes = read(0, size.toInt())
            var target = "$dir/$name"
            var n = 2
            val stem = name.substringBeforeLast('.')
            val ext = name.substringAfterLast('.', "").let { if (it.isEmpty()) "" else ".$it" }
            while (target in files) target = "$dir/$stem (${n++})$ext"
            files[target] = bytes.size.toLong()
            return true
        }
        override suspend fun log(body: BackupLogBody) { logs += body }
        private fun check() { if (down) throw ApiException(0, "서버에 연결할 수 없습니다 (refused)") }
    }

    private class FakePhone(var photos: List<BackupItem>, var downloads: List<BackupItem> = emptyList(), var allow: Boolean = true) : BackupSource {
        var asked = 0
        override suspend fun deviceName() = "갤럭시/S24"
        override suspend fun requestAccess(): Boolean { asked++; return allow }
        override suspend fun photos() = photos
        override suspend fun downloads() = downloads
        override suspend fun read(item: BackupItem, offset: Long, max: Int): ByteArray {
            if (item.rel.startsWith("bad")) throw java.io.IOException("읽기 실패")
            return ByteArray(item.size.toInt())
        }
    }

    private class Ledger : BackupLedger {
        val keys = mutableSetOf<String>()
        override fun has(key: String) = key in keys
        override fun add(key: String) { keys += key }
    }

    private class Sched : BackupScheduler {
        var on = false
        override fun schedule() { on = true }
        override fun cancel() { on = false }
    }

    private val base = "/Users/stella/Moonlet 백업/갤럭시_S24"
    private fun item(rel: String, size: Long, key: String = "p:$rel") = BackupItem(rel, size, key)

    @Test
    fun copiesNewOnlyAndKeepsBothOnSameNameDifferentSize() = runBlocking {
        val server = FakeServer()
        val phone = FakePhone(listOf(item("IMG_1.jpg", 10), item("IMG_2.jpg", 20)), listOf(item("KakaoTalk/계약서.pdf", 5, "d:1")))
        val settings = PropertiesSettings(Properties())
        val backup = PhoneBackup(phone, server, Ledger(), Sched(), settings, now = { 1_797_300_000_000 })

        val first = backup.run("now")!!
        assertEquals(3, first.count)
        assertNull(first.error)
        assertEquals(setOf("$base/사진/IMG_1.jpg", "$base/사진/IMG_2.jpg", "$base/다운로드/KakaoTalk/계약서.pdf"), server.files.keys)

        // 다시 누르면 새 것만: 장부를 잃어도(새로 깐 앱) 맥미니에 같은 이름·크기가 있으면 건너뛴다
        phone.photos = phone.photos + item("IMG_3.jpg", 30)
        val fresh = PhoneBackup(phone, server, Ledger(), Sched(), settings)
        assertEquals(1, fresh.run("auto")!!.count)
        // 이름이 같고 크기가 다르면 "이름 (2)" — 그 뒤에는 (2)를 보고 다시 안 보낸다
        phone.photos = listOf(item("IMG_1.jpg", 11, "p:other"))
        assertEquals(1, PhoneBackup(phone, server, Ledger(), Sched(), settings).run("auto")!!.count)
        assertEquals(11L, server.files["$base/사진/IMG_1 (2).jpg"])
        val again = PhoneBackup(phone, server, Ledger(), Sched(), settings).run("auto")!!
        assertEquals(0, again.count)

        // 한 번 돌 때 기록 한 줄씩(개수 포함)
        assertEquals(listOf(3 to "now", 1 to "auto", 1 to "auto", 0 to "auto"), server.logs.map { it.count to it.trigger })
        assertEquals("갤럭시_S24", server.logs.first().device)
        assertEquals(listOf(0, 3, 1, 2), server.logs.map { it.skipped })
        // 마지막 결과는 기기에 남는다(앱을 다시 켜도)
        assertEquals(again, PhoneBackup(phone, server, Ledger(), Sched(), settings).last.value)
        assertEquals(kotlin.time.Instant.fromEpochMilliseconds(1_797_300_000_000).toString(), first.at)
    }

    @Test
    fun truncatedListStillFindsSameFile() = runBlocking {
        val server = FakeServer()
        val phone = FakePhone(listOf(item("a.jpg", 10)))
        PhoneBackup(phone, server, Ledger(), Sched(), PropertiesSettings(Properties())).run("now")
        server.truncate = true  // 맥미니 폴더가 5000개를 넘어 목록이 잘림
        assertEquals(0, PhoneBackup(phone, server, Ledger(), Sched(), PropertiesSettings(Properties())).run("auto")!!.count)
        assertEquals(1, server.files.size)
    }

    @Test
    fun unreachableAndUnreadable() = runBlocking {
        val server = FakeServer()
        val phone = FakePhone(listOf(item("bad.jpg", 3), item("ok.jpg", 4)))
        val backup = PhoneBackup(phone, server, Ledger(), Sched(), PropertiesSettings(Properties()))
        // 그 파일만 못 읽으면 다음 파일로 가고, 결과는 실패 한 줄
        val r = backup.run("now")!!
        assertEquals(1, r.count)
        assertEquals("1개를 보내지 못했어요", r.error)
        assertEquals(1, server.logs.single().failed)
        // 맥미니가 꺼져 있으면 이유를 남긴다(기록 한 줄은 못 보낸다)
        server.down = true
        assertEquals(PhoneBackup.UNREACHABLE, backup.run("now")!!.error)
        assertNull(backup.progress.value)
        assertEquals("로그인이 풀렸어요. 다시 로그인해 주세요", PhoneBackup.reasonOf(ApiException(401, "unauthorized")))
    }

    @Test
    fun switchAsksPermissionAndSchedules() = runBlocking {
        val sched = Sched()
        val phone = FakePhone(emptyList(), allow = false)
        val settings = PropertiesSettings(Properties())
        val backup = PhoneBackup(phone, FakeServer(), Ledger(), sched, settings)
        // 거절하면 꺼진 채
        assertFalse(backup.setEnabled(true))
        assertFalse(backup.enabled.value)
        assertFalse(sched.on)
        phone.allow = true
        assertTrue(backup.setEnabled(true))
        assertTrue(sched.on)
        assertTrue(PhoneBackup(phone, FakeServer(), Ledger(), Sched(), settings).enabled.value)  // 이 기기에 저장
        backup.setEnabled(false)
        assertFalse(sched.on)
        assertEquals(2, phone.asked)  // 끌 때는 묻지 않는다
    }

    @Test
    fun names() {
        assertEquals("갤럭시_S24", PhoneBackup.safeFolderName(" 갤럭시/S24 "))
        assertEquals("이 휴대폰", PhoneBackup.safeFolderName("  "))
        assertTrue(PhoneBackup.sameOrNumbered("a (2).jpg", "a.jpg"))
        assertTrue(PhoneBackup.sameOrNumbered("a (13).jpg", "a.jpg"))
        assertFalse(PhoneBackup.sameOrNumbered("a (x).jpg", "a.jpg"))
        assertFalse(PhoneBackup.sameOrNumbered("ab.jpg", "a.jpg"))
        assertTrue(PhoneBackup.sameOrNumbered("README (2)", "README"))
    }
}
