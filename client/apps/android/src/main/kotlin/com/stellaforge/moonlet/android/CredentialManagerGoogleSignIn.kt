package com.stellaforge.moonlet.android

import android.app.Activity
import androidx.credentials.CredentialManager
import androidx.credentials.CustomCredential
import androidx.credentials.GetCredentialRequest
import androidx.credentials.exceptions.GetCredentialCancellationException
import androidx.credentials.exceptions.GetCredentialException
import com.google.android.libraries.identity.googleid.GetSignInWithGoogleOption
import com.google.android.libraries.identity.googleid.GoogleIdTokenCredential
import com.google.android.libraries.identity.googleid.GoogleIdTokenParsingException
import com.stellaforge.moonlet.core.auth.GoogleSignInProvider
import com.stellaforge.moonlet.core.auth.GoogleSignInResult

/**
 * Android Credential Manager 기반 Google 로그인.
 * [serverClientId]는 서버가 aud로 검증하는 Web OAuth 클라이언트 ID다.
 */
class CredentialManagerGoogleSignIn(
    private val serverClientId: String,
    private val activity: () -> Activity?,
) : GoogleSignInProvider {

    override suspend fun requestIdToken(): GoogleSignInResult = request(nonce = null)

    /** 서버가 준 1회용 값을 넣은 토큰 — 주문용 휴대폰 등록의 다시 로그인(AR-57). 로그인 상태는 바꾸지 않는다. */
    suspend fun requestIdToken(nonce: String): GoogleSignInResult = request(nonce)

    private suspend fun request(nonce: String?): GoogleSignInResult {
        val activity = activity() ?: return GoogleSignInResult.Failure("화면이 준비되지 않았습니다")
        val request = GetCredentialRequest.Builder()
            .addCredentialOption(GetSignInWithGoogleOption.Builder(serverClientId).apply { nonce?.let(::setNonce) }.build())
            .build()
        return try {
            val credential = CredentialManager.create(activity).getCredential(activity, request).credential
            if (credential is CustomCredential && credential.type == GoogleIdTokenCredential.TYPE_GOOGLE_ID_TOKEN_CREDENTIAL) {
                GoogleSignInResult.Success(GoogleIdTokenCredential.createFrom(credential.data).idToken)
            } else {
                GoogleSignInResult.Failure("지원하지 않는 자격 증명입니다")
            }
        } catch (_: GetCredentialCancellationException) {
            GoogleSignInResult.Cancelled
        } catch (e: GetCredentialException) {
            GoogleSignInResult.Failure(e.message ?: "Google 로그인에 실패했습니다")
        } catch (e: GoogleIdTokenParsingException) {
            GoogleSignInResult.Failure(e.message ?: "Google 토큰을 읽지 못했습니다")
        }
    }
}
