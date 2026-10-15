package com.stellaforge.moonlet.desktop

import com.stellaforge.moonlet.core.auth.GoogleSignInProvider
import com.stellaforge.moonlet.core.auth.GoogleSignInResult
import com.sun.net.httpserver.HttpServer
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import java.awt.Desktop
import java.net.InetAddress
import java.net.InetSocketAddress
import java.net.URI
import java.net.URLDecoder
import java.net.URLEncoder
import java.net.http.HttpClient
import java.net.http.HttpRequest
import java.net.http.HttpResponse
import java.security.MessageDigest
import java.security.SecureRandom
import java.util.Base64
import kotlin.time.Duration.Companion.minutes

/**
 * 데스크톱용 Google 로그인: 시스템 브라우저 + loopback 리다이렉트 + PKCE (RFC 8252).
 * Desktop 유형 OAuth 클라이언트의 secret은 배포물에 들어가는 값이라 비밀로 취급되지 않는다(Google 문서 기준).
 */
class LoopbackGoogleSignIn(
    private val clientId: String,
    private val clientSecret: String,
) : GoogleSignInProvider {

    override suspend fun requestIdToken(): GoogleSignInResult = withContext(Dispatchers.IO) {
        val verifier = randomUrlSafe(64)
        val challenge = base64Url(MessageDigest.getInstance("SHA-256").digest(verifier.toByteArray()))
        val state = randomUrlSafe(16)

        val callback = CompletableDeferred<Map<String, String>>()
        val server = HttpServer.create(InetSocketAddress(InetAddress.getLoopbackAddress(), 0), 0).apply {
            createContext("/") { exchange ->
                val params = parseQuery(exchange.requestURI.rawQuery)
                val html = "<!doctype html><meta charset=utf-8><body style='font-family:sans-serif;background:#0A0E1F;color:#E3E5F5'>" +
                    "<h2>Moonlet 로그인 처리 중이에요. 이 창은 닫아도 돼요.</h2>"
                val bytes = html.toByteArray()
                exchange.responseHeaders.add("Content-Type", "text/html; charset=utf-8")
                exchange.sendResponseHeaders(200, bytes.size.toLong())
                exchange.responseBody.use { it.write(bytes) }
                callback.complete(params)
            }
            start()
        }
        val redirectUri = "http://127.0.0.1:${server.address.port}"
        try {
            val authUrl = "https://accounts.google.com/o/oauth2/v2/auth?" + formEncode(
                "client_id" to clientId,
                "redirect_uri" to redirectUri,
                "response_type" to "code",
                "scope" to "openid email profile",
                "code_challenge" to challenge,
                "code_challenge_method" to "S256",
                "state" to state,
                "prompt" to "select_account",
            )
            if (!Desktop.isDesktopSupported()) return@withContext GoogleSignInResult.Failure("브라우저를 열 수 없습니다")
            Desktop.getDesktop().browse(URI(authUrl))

            val params = withTimeoutOrNull(5.minutes) { callback.await() }
                ?: return@withContext GoogleSignInResult.Cancelled
            params["error"]?.let { error ->
                return@withContext if (error == "access_denied") GoogleSignInResult.Cancelled else GoogleSignInResult.Failure(error)
            }
            if (params["state"] != state) return@withContext GoogleSignInResult.Failure("잘못된 로그인 응답입니다(state)")
            val code = params["code"] ?: return@withContext GoogleSignInResult.Failure("인증 코드가 없습니다")
            exchangeForIdToken(code, verifier, redirectUri)
        } finally {
            server.stop(0)
        }
    }

    private fun exchangeForIdToken(code: String, verifier: String, redirectUri: String): GoogleSignInResult {
        val request = HttpRequest.newBuilder(URI("https://oauth2.googleapis.com/token"))
            .header("Content-Type", "application/x-www-form-urlencoded")
            .POST(
                HttpRequest.BodyPublishers.ofString(
                    formEncode(
                        "code" to code,
                        "client_id" to clientId,
                        "client_secret" to clientSecret,
                        "redirect_uri" to redirectUri,
                        "grant_type" to "authorization_code",
                        "code_verifier" to verifier,
                    ),
                ),
            )
            .build()
        val response = HttpClient.newHttpClient().send(request, HttpResponse.BodyHandlers.ofString())
        val body = runCatching { Json.parseToJsonElement(response.body()).jsonObject }.getOrNull()
        val idToken = body?.get("id_token")?.jsonPrimitive?.content
        return if (response.statusCode() == 200 && idToken != null) {
            GoogleSignInResult.Success(idToken)
        } else {
            GoogleSignInResult.Failure("토큰 교환 실패 (${response.statusCode()})")
        }
    }

    private fun parseQuery(raw: String?): Map<String, String> =
        raw.orEmpty().split('&').filter { '=' in it }.associate {
            val (k, v) = it.split('=', limit = 2)
            URLDecoder.decode(k, Charsets.UTF_8) to URLDecoder.decode(v, Charsets.UTF_8)
        }

    private fun formEncode(vararg pairs: Pair<String, String>): String =
        pairs.joinToString("&") { (k, v) -> "${URLEncoder.encode(k, Charsets.UTF_8)}=${URLEncoder.encode(v, Charsets.UTF_8)}" }

    private fun randomUrlSafe(bytes: Int): String = base64Url(ByteArray(bytes).also { SecureRandom().nextBytes(it) })

    private fun base64Url(data: ByteArray): String = Base64.getUrlEncoder().withoutPadding().encodeToString(data)
}
