package com.stellaforge.moonlet.desktop

import com.stellaforge.moonlet.core.update.AppRelease
import com.stellaforge.moonlet.core.update.InstallResult
import com.stellaforge.moonlet.core.update.UpdateDownload
import com.sun.net.httpserver.HttpServer
import kotlinx.coroutines.runBlocking
import java.io.File
import java.net.InetSocketAddress
import java.nio.file.Files
import java.security.KeyFactory
import java.security.MessageDigest
import java.security.Signature
import java.security.spec.EdECPrivateKeySpec
import java.security.spec.NamedParameterSpec
import java.util.Base64
import kotlin.test.AfterTest
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertIs
import kotlin.test.assertNull
import kotlin.test.assertTrue

/** 데스크톱 업데이트 서명 확인(issue #826): 서명이 맞을 때만 받아서 설치한다. */
class DesktopUpdateSignatureTest {
    // 서버 tests/test_release_signing.py와 같은 값(씨앗 0..31) — 서명할 글의 모양이 두 쪽에서 같은지 본다.
    private val vectorPublic = "A6EHv/POEL4dcN0Y50vAmWfk1jCbpQ1fHdyGZBJVMbg="
    private val vectorSignature = "nhWhUGp7xgtPpofgNVuJHpsn1JRdwrMvD5h5Ws5xSINukP2PkAgdX+yHdcxqMGsfb1vgTKATgU6svTHj/oD8Dg=="
    private val seed = ByteArray(32) { it.toByte() }

    private val payload = "moonlet-msi".encodeToByteArray()
    private val payloadSha = MessageDigest.getInstance("SHA-256").digest(payload).joinToString("") { "%02x".format(it) }
    private val server = HttpServer.create(InetSocketAddress("127.0.0.1", 0), 0).apply {
        createContext("/dl") { ex ->
            ex.sendResponseHeaders(200, payload.size.toLong())
            ex.responseBody.use { it.write(payload) }
        }
        start()
    }
    private val cache = Files.createTempDirectory("moonlet-update-test").toFile()

    @AfterTest
    fun tearDown() {
        server.stop(0)
        cache.deleteRecursively()
    }

    private fun sign(platform: String, code: Int, sha: String): String {
        val key = KeyFactory.getInstance("Ed25519").generatePrivate(EdECPrivateKeySpec(NamedParameterSpec.ED25519, seed))
        return Signature.getInstance("Ed25519").run {
            initSign(key)
            update(signedMessage(platform, code, sha))
            Base64.getEncoder().encodeToString(sign())
        }
    }

    private fun release(code: Int = 45, sha: String = payloadSha, signature: String = sign("windows", code, sha)) =
        AppRelease(code, "1.0.44", sha, payload.size.toLong(), "", false, "/dl", signature)

    private inner class FakeUpdater : ScriptedUpdater(44, vectorPublic) {
        override val platformKey = "windows"
        override val cacheDir = cache
        override val extension = ".msi"
        val launched = mutableListOf<File>()
        override fun launchInstaller(installer: File): String? = null.also { launched += installer }
        override fun exitForInstall() {} // 시험 JVM을 끝내지 않는다
    }

    private fun install(updater: FakeUpdater, release: AppRelease) = runBlocking {
        updater.downloadAndInstall(release, UpdateDownload("http://127.0.0.1:${server.address.port}/dl", "t")) {}
    }

    @Test
    fun signatureVectorMatchesServer() {
        val sha = "ab".repeat(32)
        val r = AppRelease(44, "x", sha, 1, "", false, "/dl", vectorSignature)
        assertNull(releaseRejection(r, "windows", 43, vectorPublic))
        assertEquals(vectorSignature, sign("windows", 44, sha))
    }

    @Test
    fun signedReleaseInstallsAsBefore() {
        val updater = FakeUpdater()
        assertEquals(InstallResult.Started, install(updater, release()))
        assertEquals(listOf(payload.toList()), updater.launched.map { it.readBytes().toList() })
    }

    @Test
    fun missingSignatureFails() {
        val updater = FakeUpdater()
        assertIs<InstallResult.Failed>(install(updater, release(signature = "")))
        assertTrue(updater.launched.isEmpty())
    }

    @Test
    fun wrongSignatureFails() {
        val cases = listOf(
            release(signature = sign("desktop", 45, payloadSha)), // 다른 플랫폼(macOS) 서명을 옮겨 붙임
            release(signature = sign("windows", 46, payloadSha)), // 다른 버전 서명
            release(sha = "00".repeat(32), signature = sign("windows", 45, payloadSha)), // 해시를 바꿈
            release(signature = "not-base64!"),
        )
        for (r in cases) {
            val updater = FakeUpdater()
            assertIs<InstallResult.Failed>(install(updater, r), r.signature)
            assertTrue(updater.launched.isEmpty())
        }
    }

    @Test
    fun serverControlledHashCannotBypassSignature() {
        // 서버가 파일과 해시를 함께 바꿔도(해시는 맞음) 서명이 옛 해시에 대한 것이면 거절한다.
        val updater = FakeUpdater()
        val forged = release(signature = sign("windows", 45, "11".repeat(32)))
        assertIs<InstallResult.Failed>(install(updater, forged))
    }

    @Test
    fun signedOlderVersionIsRejected() {
        // 옛 버전도 정상 서명이 있다 — 되돌리기를 막으려면 앱에서 버전을 다시 본다.
        for (code in listOf(43, 44)) {
            val updater = FakeUpdater()
            assertIs<InstallResult.Failed>(install(updater, release(code = code)))
        }
    }

    @Test
    fun emptyPublicKeyRejectsEverything() {
        assertTrue(releaseRejection(release(), "windows", 44, "") != null)
    }
}
