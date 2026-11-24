package com.stellaforge.moonlet.core.messaging

import com.russhwolf.settings.Settings
import com.stellaforge.moonlet.core.auth.AuthGuard
import com.stellaforge.moonlet.core.network.ApiException
import com.stellaforge.moonlet.core.network.MoonletApi
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharedFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asSharedFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.withTimeoutOrNull
import kotlin.time.Duration.Companion.seconds
import kotlin.uuid.ExperimentalUuidApi
import kotlin.uuid.Uuid

/** 플랫폼 푸시(FCM 등) 토큰 공급자. 푸시가 없는 플랫폼(웹·데스크톱)은 null로 둔다. */
fun interface PushTokenSource {
    suspend fun currentToken(): String?
}

/** 이 설치를 식별하는 기기 ID. 처음 실행할 때 만들어 저장해 두고 계속 쓴다. */
/**
 * @param settings 기기 ID를 두는 곳. Android는 백업에서 뺀 저장소를 넘긴다 — 복원된 폰이 같은 ID로 서로 밀어내지 않게(#828).
 * @param legacy 옛 자리. [settings]에 없고 여기 있으면 옮기고 지운다(업데이트해도 같은 기기로 남는다).
 */
class DeviceIdentity(val platform: ClientPlatform, settings: Settings = Settings(), legacy: Settings? = null) {
    @OptIn(ExperimentalUuidApi::class)
    val deviceId: String = settings.getStringOrNull(KEY)
        ?: legacy?.getStringOrNull(KEY)?.also { settings.putString(KEY, it); legacy.remove(KEY) }
        ?: Uuid.random().toString().also { settings.putString(KEY, it) }

    private companion object {
        const val KEY = "moonlet.device_id"
    }
}

/**
 * 메시지 수신의 단일 입구. 웹소켓이든 FCM이든 여기로 들어오고, 링버퍼로 중복을 걸러
 * 처음 보는 메시지만 [incoming]으로 내보낸다.
 */
class MessageCenter(
    private val api: MoonletApi,
    private val dedup: MessageDeduplicator,
    private val device: DeviceIdentity,
    /** 받은편지함을 받은 동안 로그인이 바뀌었으면 쓰지 않는다(#579). */
    private val guard: AuthGuard = AuthGuard.None,
) {
    private val _incoming = MutableSharedFlow<InboxMessage>(extraBufferCapacity = 64)

    /** 새 메시지(중복 제외). 화면 알림·시스템 알림은 이걸 구독한다. */
    val incoming: SharedFlow<InboxMessage> = _incoming.asSharedFlow()

    private val _inbox = MutableStateFlow<List<InboxMessage>>(emptyList())
    val inbox: StateFlow<List<InboxMessage>> = _inbox.asStateFlow()

    /** @return 처음 받은 메시지면 true */
    suspend fun receive(message: InboxMessage, channel: DeliveryChannel): Boolean {
        val isNew = dedup.markIfNew(message.id)
        if (isNew) {
            _inbox.update { current -> (listOf(message) + current.filterNot { it.id == message.id }).take(INBOX_LIMIT) }
            _incoming.emit(message)
        }
        // 웹소켓은 RealtimeClient가 프레임으로 ack한다. 푸시는 여기서 HTTP로 ack해 재전송을 막는다.
        // 수신 콜백이 느린 네트워크를 기다리지 않게 짧게 끊는다(#592). 못 보낸 ack는 서버가 pending으로 두었다가
        // 다음 웹소켓 연결 때 다시 보내고(7일), 링버퍼가 중복을 거르니 따로 재시도 작업을 두지 않는다.
        if (channel == DeliveryChannel.Push) {
            runCatching { withTimeoutOrNull(PUSH_ACK_TIMEOUT) { api.ackMessages(AckRequest(device.deviceId, listOf(message.id))) } }
        }
        return isNew
    }

    /** FCM data 페이로드 수신. 새 메시지면 돌려준다(플랫폼이 시스템 알림을 띄울지 결정). */
    suspend fun receivePush(data: Map<String, String>): InboxMessage? {
        val message = InboxMessage.fromPushData(data) ?: return null
        return message.takeIf { receive(it, DeliveryChannel.Push) }
    }

    suspend fun refreshInbox() {
        guard.forCurrentUser({ api.messages() }) { _inbox.value = it }
    }

    /** 기기 알림 상태(issue #589) — 놓친 지우기 푸시를 맞출 때. 서버에 닿지 못했거나 옛 서버(404)면 null. */
    suspend fun noticeStates(): List<NoticeState>? =
        try {
            api.notices()
        } catch (e: ApiException) {
            null
        }

    internal suspend fun registerDevice(pushToken: String?) {
        api.registerDevice(DeviceRegisterRequest(device.deviceId, device.platform.wire, pushToken))
    }

    /** 실패는 부르는 쪽(로그아웃)이 무시한다. */
    internal suspend fun unregisterDevice() {
        api.unregisterDevice(device.deviceId)
    }

    internal fun clear() {
        _inbox.value = emptyList()
    }

    private companion object {
        const val INBOX_LIMIT = 100
        val PUSH_ACK_TIMEOUT = 5.seconds
    }
}
