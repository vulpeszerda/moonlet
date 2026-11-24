package com.stellaforge.moonlet.android

import android.content.Context
import android.content.SharedPreferences
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import com.stellaforge.moonlet.core.auth.SessionStore
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

/**
 * 세션 토큰을 Android Keystore의 AES 키로 암호화해 [SECURE_PREFS]에 둔다(#828).
 * 키는 기기 밖으로 나가지 않고, [SECURE_PREFS]는 백업에서 뺀다(res/xml/backup_rules.xml·data_extraction_rules.xml).
 * 그래서 백업을 새 폰에 복원해도 토큰이 따라가지 않아 다시 로그인한다. 실패하면 예외를 던진다 — [com.stellaforge.moonlet.core.auth.SecureSessionStore]가 옛 방식으로 돌아간다.
 */
class KeystoreTokenVault(context: Context) : SessionStore {
    private val prefs: SharedPreferences = securePrefs(context)

    override fun readToken(): String? {
        val stored = prefs.getString(KEY, null) ?: return null
        val bytes = Base64.decode(stored, Base64.NO_WRAP)
        val cipher = Cipher.getInstance(TRANSFORMATION)
        cipher.init(Cipher.DECRYPT_MODE, key(), GCMParameterSpec(128, bytes, 0, IV_SIZE))
        return String(cipher.doFinal(bytes, IV_SIZE, bytes.size - IV_SIZE), Charsets.UTF_8)
    }

    override fun writeToken(token: String?) {
        if (token == null) {
            check(prefs.edit().remove(KEY).commit()) { "토큰 지우기 실패" }
            return
        }
        val cipher = Cipher.getInstance(TRANSFORMATION)
        cipher.init(Cipher.ENCRYPT_MODE, key())
        val iv = cipher.iv
        check(iv.size == IV_SIZE) { "IV 길이 ${iv.size}" }
        val encoded = Base64.encodeToString(iv + cipher.doFinal(token.toByteArray(Charsets.UTF_8)), Base64.NO_WRAP)
        check(prefs.edit().putString(KEY, encoded).commit()) { "토큰 쓰기 실패" }
    }

    private fun key(): SecretKey {
        val store = KeyStore.getInstance(ANDROID_KEYSTORE).apply { load(null) }
        (store.getKey(ALIAS, null) as? SecretKey)?.let { return it }
        val generator = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, ANDROID_KEYSTORE)
        generator.init(
            KeyGenParameterSpec.Builder(ALIAS, KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setKeySize(256)
                .build(),
        )
        return generator.generateKey()
    }

    companion object {
        /** 백업에서 뺀 SharedPreferences 파일 이름. 백업 규칙 xml의 `moonlet_secure.xml`과 같아야 한다. */
        const val SECURE_PREFS = "moonlet_secure"

        /** 토큰(암호문)과 기기 ID를 두는 백업 제외 저장소. */
        fun securePrefs(context: Context): SharedPreferences =
            context.getSharedPreferences(SECURE_PREFS, Context.MODE_PRIVATE)

        private const val KEY = "moonlet.session_token.v1"
        private const val ALIAS = "moonlet.session_token"
        private const val ANDROID_KEYSTORE = "AndroidKeyStore"
        private const val TRANSFORMATION = "AES/GCM/NoPadding"
        private const val IV_SIZE = 12
    }
}
