package com.stellaforge.moonlet.core.messaging

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

@Serializable
data class InboxMessage(
    val id: String,
    val kind: String,
    val title: String,
    val body: String,
    @SerialName("created_at") val createdAt: String,
) {
    companion object {
        /** FCM data 페이로드(문자열 맵)에서 만든다. 필수 값이 없으면 null. */
        fun fromPushData(data: Map<String, String>): InboxMessage? {
            return InboxMessage(
                id = data["id"] ?: return null,
                kind = data["kind"] ?: "message",
                title = data["title"] ?: "",
                body = data["body"] ?: "",
                createdAt = data["created_at"] ?: "",
            )
        }
    }
}

@Serializable
data class Recipient(val id: Int, val label: String)

enum class DeliveryChannel { WebSocket, Push }

/** 서버의 Device.platform 값과 같다. */
enum class ClientPlatform(val wire: String) {
    Android("android"),
    Ios("ios"),
    Desktop("desktop"),
    Web("web"),
}

@Serializable
internal data class DeviceRegisterRequest(
    @SerialName("device_id") val deviceId: String,
    val platform: String,
    @SerialName("push_token") val pushToken: String? = null,
)

@Serializable
internal data class AckRequest(
    @SerialName("device_id") val deviceId: String,
    @SerialName("message_ids") val messageIds: List<String>,
)

@Serializable
internal data class SendMessageRequest(
    @SerialName("to_user_id") val toUserId: Int,
    val title: String,
    val body: String,
)
