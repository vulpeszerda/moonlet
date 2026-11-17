package com.stellaforge.moonlet.android

import android.util.Log
import com.google.firebase.messaging.FirebaseMessagingService
import com.google.firebase.messaging.RemoteMessage
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking

/**
 * FCM 수신. 서버는 data-only 메시지만 보내므로 앱이 꺼져 있어도 여기로 온다.
 * 처리는 공통 MessageCenter에 맡긴다: 링버퍼로 중복을 거르고 HTTP로 ack한다.
 * 알림 표시는 MoonletApplication의 incoming 구독이 담당한다.
 */
class MoonletMessagingService : FirebaseMessagingService() {
    private val app get() = application as MoonletApplication

    override fun onMessageReceived(message: RemoteMessage) {
        // tf 의견 요청·범용 알림(그리핀·미디어 스튜디오 등)은 메시지가 아니다(받은편지함·ack 없음).
        // 앱을 쓰는 중이면 시스템 알림을 띄우지 않는다 — 앱 안 알림 목록·뱃지로 보인다(LEADER-512, 메시지와 같은 규칙).
        // 순서 기억(rev, #589)은 파일에 쓰므로 끝까지 기다린다.
        runBlocking {
            when (message.data["type"]) {
                "tf_ask" -> app.notifier.showTfAsk(message.data, display = !app.isInForeground)
                "notice" -> app.notifier.showNotice(message.data, display = !app.isInForeground)
                // 해결된 건(답함·다른 기기에서 열어 봄)의 알림을 지우라는 조용한 푸시
                "tf_ask_clear" -> app.notifier.clearTfAsk(message.data)
                "notice_clear" -> app.notifier.clearNotice(message.data)
            }
        }
        if (message.data["type"] in NOT_MESSAGES) return
        // 이 콜백은 백그라운드 스레드에서 불리고, 반환하면 프로세스가 곧 정리될 수 있어 끝까지 기다린다.
        // 중복 기록·목록 반영은 바로 끝나고, HTTP ack는 MessageCenter가 짧게 끊는다(#592).
        val fresh = runBlocking { app.core.messages.receivePush(message.data) }
        Log.i("Moonlet", "FCM 수신 id=${message.data["id"]} ${if (fresh == null) "(중복 → 무시)" else "(새 메시지)"}")
    }

    /**
     * FCM이 쌓인 푸시를 버렸다(오래 꺼져 있었음 등, #592). 알림 상태를 서버에 맞춘다.
     * 메시지는 서버가 ack 전까지 pending으로 두고 웹소켓이 붙으면 다시 보낸다.
     */
    override fun onDeletedMessages() {
        Log.i("Moonlet", "FCM이 쌓인 푸시를 버림 → 알림 상태를 서버와 맞춤")
        app.core.scope.launch { app.core.messages.noticeStates()?.let { app.notifier.sync(it) } }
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

    private companion object {
        val NOT_MESSAGES = setOf("tf_ask", "notice", "tf_ask_clear", "notice_clear")
    }
}
