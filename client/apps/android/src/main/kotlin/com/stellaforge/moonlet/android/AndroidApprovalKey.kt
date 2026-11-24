package com.stellaforge.moonlet.android

import android.app.Activity
import android.hardware.biometrics.BiometricManager
import android.hardware.biometrics.BiometricManager.Authenticators.BIOMETRIC_STRONG
import android.hardware.biometrics.BiometricPrompt
import android.os.Build
import android.os.CancellationSignal
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyPermanentlyInvalidatedException
import android.security.keystore.KeyProperties
import android.util.Base64
import androidx.activity.ComponentActivity
import androidx.annotation.RequiresApi
import androidx.lifecycle.DefaultLifecycleObserver
import androidx.lifecycle.LifecycleDestroyedException
import androidx.lifecycle.LifecycleOwner
import androidx.lifecycle.withStarted
import com.stellaforge.moonlet.core.approval.ApprovalKey
import com.stellaforge.moonlet.core.approval.ApprovalRequest
import com.stellaforge.moonlet.core.approval.ApprovalResult
import com.stellaforge.moonlet.core.approval.ApprovalResult.Cancelled
import com.stellaforge.moonlet.core.approval.ApprovalResult.Failed
import com.stellaforge.moonlet.core.auth.GoogleSignInResult
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.NonCancellable
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.withContext
import java.security.InvalidAlgorithmParameterException
import java.security.KeyPairGenerator
import java.security.KeyStore
import java.security.MessageDigest
import java.security.PrivateKey
import java.security.Signature
import java.security.UnrecoverableKeyException
import java.security.spec.ECGenParameterSpec
import kotlin.coroutines.resume

/**
 * 주식 주문에 서명하는 Keystore 열쇠(AR-57 9절). 서명마다 강한 생체 인증을 요구하고 잠금 번호로는 넘어가지 않는다.
 * 그 조건을 한 번에 거는 함수가 Android 11(API 30)부터라 그 아래는 os_old다.
 * 지문이 새로 등록되면 시스템이 열쇠를 못 쓰게 한다. 서명·토큰·인증서는 로그에도 저장소에도 남기지 않는다.
 */
class AndroidApprovalKey(
    private val activity: () -> Activity?,
    /** 서버가 준 1회용 값(nonce)을 넣은 Google 다시 로그인. 로그인 상태는 바꾸지 않는다. */
    private val google: (suspend (nonce: String) -> GoogleSignInResult)?,
) : ApprovalKey {

    override suspend fun enroll(request: ApprovalRequest): ApprovalResult {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.R) return Failed("os_old")
        val before = activity() ?: return Failed("unavailable")
        blocked(before)?.let { return it }
        val idToken = when (val result = google?.invoke(request.ref)) {
            is GoogleSignInResult.Success -> result.idToken
            GoogleSignInResult.Cancelled -> return Cancelled
            else -> return Failed("google")
        }
        var registered = false
        try {
            val signature = withContext(Dispatchers.IO) {
                create(alias(request.userId), sha256(request.ref.encodeToByteArray()))
                begin(alias(request.userId)) ?: error("방금 만든 열쇠가 없음")
            }
            return when (val result = ask(request, signature)) {
                is ApprovalResult.Signed -> {
                    val chain = withContext(Dispatchers.IO) { store().getCertificateChain(alias(request.userId)).map { base64(it.encoded) } }
                    registered = true
                    ApprovalResult.Enrolled(idToken, chain, result.signature, Build.MODEL.take(LABEL_MAX))
                }
                else -> result
            }
        } catch (_: InvalidAlgorithmParameterException) {
            // 화면 잠금이나 지문이 없으면 이런 열쇠를 만들 수 없다
            return Failed("none_enrolled")
        } finally {
            // 시험 서명까지 못 갔으면 쓸 수 없는 열쇠를 남기지 않는다
            if (!registered) withContext(NonCancellable + Dispatchers.IO) { runCatching { forget(request.userId) } }
        }
    }

    override suspend fun sign(request: ApprovalRequest): ApprovalResult {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.R) return Failed("os_old")
        blocked(activity() ?: return Failed("unavailable"))?.let { return it }
        val signature = try {
            withContext(Dispatchers.IO) { begin(alias(request.userId)) } ?: return Failed("missing")
        } catch (_: KeyPermanentlyInvalidatedException) {
            return changed(request.userId)
        } catch (_: UnrecoverableKeyException) {
            return changed(request.userId)
        }
        return ask(request, signature)
    }

    override fun forget(userId: Int) = store().deleteEntry(alias(userId))

    /** 지문이 바뀌어 못 쓰게 된 열쇠 — 지우고 다시 등록하게 한다. */
    private suspend fun changed(userId: Int): ApprovalResult {
        withContext(Dispatchers.IO) { runCatching { forget(userId) } }
        return Failed("changed")
    }

    /** 지금 강한 생체 인증을 할 수 없는 까닭. 할 수 있으면 null. */
    @RequiresApi(Build.VERSION_CODES.R)
    private fun blocked(activity: Activity): Failed? =
        when (activity.getSystemService(BiometricManager::class.java)?.canAuthenticate(BIOMETRIC_STRONG)) {
            BiometricManager.BIOMETRIC_SUCCESS -> null
            BiometricManager.BIOMETRIC_ERROR_NONE_ENROLLED -> Failed("none_enrolled")
            BiometricManager.BIOMETRIC_ERROR_NO_HARDWARE -> Failed("no_hardware")
            else -> Failed("unavailable")
        }

    @RequiresApi(Build.VERSION_CODES.R)
    private fun create(alias: String, challenge: ByteArray) {
        val spec = KeyGenParameterSpec.Builder(alias, KeyProperties.PURPOSE_SIGN)
            .setAlgorithmParameterSpec(ECGenParameterSpec("secp256r1"))
            .setDigests(KeyProperties.DIGEST_SHA256)
            .setUserAuthenticationRequired(true)
            .setUserAuthenticationParameters(0, KeyProperties.AUTH_BIOMETRIC_STRONG)
            .setInvalidatedByBiometricEnrollment(true)
            .setAttestationChallenge(challenge)
            .build()
        KeyPairGenerator.getInstance(KeyProperties.KEY_ALGORITHM_EC, ANDROID_KEYSTORE).apply { initialize(spec) }.generateKeyPair()
    }

    /** 서명을 시작한다(지문을 대야 끝난다). 열쇠가 없으면 null. */
    private fun begin(alias: String): Signature? {
        val key = store().getKey(alias, null) as? PrivateKey ?: return null
        return Signature.getInstance("SHA256withECDSA").apply { initSign(key) }
    }

    @RequiresApi(Build.VERSION_CODES.R)
    private suspend fun ask(request: ApprovalRequest, signature: Signature): ApprovalResult = withContext(Dispatchers.Main) {
        // Google 창에서 막 돌아왔으면 화면이 다시 보일 때까지 기다린다 — 뒤에 있는 앱은 지문 창을 띄울 수 없다
        val screen = activity() as? ComponentActivity ?: return@withContext Failed("unavailable")
        try {
            screen.lifecycle.withStarted {}
        } catch (_: LifecycleDestroyedException) {
            return@withContext Cancelled
        }
        val failure = prompt(screen, request, signature)
        if (failure != null) return@withContext failure
        withContext(Dispatchers.IO) {
            signature.update(request.message(::sha256))
            ApprovalResult.Signed(base64(signature.sign()))
        }
    }

    /** 지문 창. 지문이 맞으면 null, 아니면 까닭. 앱이 뒤로 가면 닫는다. */
    @RequiresApi(Build.VERSION_CODES.R)
    private suspend fun prompt(screen: ComponentActivity, request: ApprovalRequest, signature: Signature): ApprovalResult? {
        val cancel = CancellationSignal()
        val background = object : DefaultLifecycleObserver {
            override fun onStop(owner: LifecycleOwner) = cancel.cancel()
        }
        screen.lifecycle.addObserver(background)
        try {
            return suspendCancellableCoroutine { done ->
                fun finish(result: ApprovalResult?) {
                    if (done.isActive) done.resume(result)
                }
                done.invokeOnCancellation { cancel.cancel() }
                BiometricPrompt.Builder(screen)
                    .setTitle(request.title)
                    .setDescription(request.text)
                    .setAllowedAuthenticators(BIOMETRIC_STRONG)
                    .setConfirmationRequired(true)
                    .setNegativeButton("취소", screen.mainExecutor) { _, _ -> finish(Cancelled) }
                    .build()
                    .authenticate(
                        BiometricPrompt.CryptoObject(signature), cancel, screen.mainExecutor,
                        object : BiometricPrompt.AuthenticationCallback() {
                            override fun onAuthenticationSucceeded(result: BiometricPrompt.AuthenticationResult) =
                                finish(if (result.cryptoObject?.signature === signature) null else Failed("unavailable"))

                            override fun onAuthenticationError(code: Int, message: CharSequence?) = finish(
                                when (code) {
                                    BiometricPrompt.BIOMETRIC_ERROR_USER_CANCELED, BiometricPrompt.BIOMETRIC_ERROR_CANCELED,
                                    BiometricPrompt.BIOMETRIC_ERROR_TIMEOUT -> Cancelled
                                    BiometricPrompt.BIOMETRIC_ERROR_LOCKOUT, BiometricPrompt.BIOMETRIC_ERROR_LOCKOUT_PERMANENT -> Failed("locked")
                                    BiometricPrompt.BIOMETRIC_ERROR_NO_BIOMETRICS -> Failed("none_enrolled")
                                    BiometricPrompt.BIOMETRIC_ERROR_HW_NOT_PRESENT -> Failed("no_hardware")
                                    else -> Failed("unavailable")
                                },
                            )
                        },
                    )
            }
        } finally {
            screen.lifecycle.removeObserver(background)
        }
    }

    private fun store(): KeyStore = KeyStore.getInstance(ANDROID_KEYSTORE).apply { load(null) }

    private companion object {
        const val ANDROID_KEYSTORE = "AndroidKeyStore"
        const val LABEL_MAX = 40

        /** 사용자마다 다른 열쇠 — 같은 휴대폰에 다른 가족이 로그인해도 남의 열쇠를 쓰지 않는다. */
        fun alias(userId: Int) = "moonlet.stock.$userId"
        fun sha256(bytes: ByteArray): ByteArray = MessageDigest.getInstance("SHA-256").digest(bytes)
        fun base64(bytes: ByteArray): String = Base64.encodeToString(bytes, Base64.NO_WRAP)
    }
}
