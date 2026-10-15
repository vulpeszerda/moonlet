package com.stellaforge.moonlet.android

import android.content.Context
import androidx.core.content.edit

/** 마지막으로 받은 FCM 토큰. 로그인 직후 기기 등록에 쓴다. */
class PushTokenStore(context: Context) {
    private val prefs = context.getSharedPreferences("moonlet.push", Context.MODE_PRIVATE)

    var token: String?
        get() = prefs.getString(KEY, null)
        set(value) = prefs.edit { if (value == null) remove(KEY) else putString(KEY, value) }

    private companion object {
        const val KEY = "fcm_token"
    }
}
