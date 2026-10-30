package com.stellaforge.moonlet.android

import android.util.Log
import com.google.firebase.messaging.FirebaseMessagingService
import com.google.firebase.messaging.RemoteMessage
import kotlinx.coroutines.runBlocking

/**
 * FCM 수신. 서버는 data-only 메시지만 보내므로 앱이 꺼져 있어도 여기로 온다.
 * 처리는 공통 MessageCenter에 맡긴다: 링버퍼로 중복을 거르고 HTTP로 ack한다.
 * 알림 표시는 MoonletApplication의 incoming 구독이 담당한다.
 */
class MoonletMessagingService : FirebaseMessagingService() {
    private val app get() = application as MoonletApplication

    override fun onMessageReceived(message: RemoteMessage) {
        // tf 의견 요청은 메시지가 아니다(받은편지함·ack 없음). 앱을 보고 있어도 소리·진동으로 알린다(#55).
        if (message.data["type"] == "tf_ask") {
            app.notifier.showTfAsk(message.data)
            return
        }
        if (message.data["type"] == "tf_ask_clear") {
            app.notifier.clearTfAsk(message.data)
            return
        }
        // 범용 알림(미디어 스튜디오 작업 완료 등)도 메시지가 아니다 — 받은편지함·ack 없이 띄우기만 한다.
        if (message.data["type"] == "notice") {
            app.notifier.showNotice(message.data)
            return
        }
        // 이 콜백은 백그라운드 스레드에서 불리고, 반환하면 프로세스가 곧 정리될 수 있어 끝까지 기다린다.
        val fresh = runBlocking { app.core.messages.receivePush(message.data) }
        Log.i("Moonlet", "FCM 수신 id=${message.data["id"]} ${if (fresh == null) "(중복 → 무시)" else "(새 메시지)"}")
    }

    /** FirebaseMessaging.register()의 결과이자 토큰 갱신 통지. */
    override fun onRegistered(token: String) {
        Log.i("Moonlet", "FCM 토큰 등록됨")
        app.pushTokenStore.token = token
        app.core.onPushTokenChanged(token)
    }

    override fun onUnregistered(token: String) {
        if (app.pushTokenStore.token == token) app.pushTokenStore.token = null
    }
}
