@file:OptIn(ExperimentalSerializationApi::class)

package com.stellaforge.moonlet.core.messaging

import com.stellaforge.moonlet.core.ScreenLink
import kotlinx.serialization.ExperimentalSerializationApi
import kotlinx.serialization.KSerializer
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.descriptors.PrimitiveKind
import kotlinx.serialization.descriptors.PrimitiveSerialDescriptor
import kotlinx.serialization.descriptors.SerialDescriptor
import kotlinx.serialization.descriptors.nullable
import kotlinx.serialization.encoding.Decoder
import kotlinx.serialization.encoding.Encoder
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonDecoder
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonObject

@Serializable
data class InboxMessage(
    val id: String,
    val kind: String,
    val title: String,
    val body: String,
    @SerialName("created_at") val createdAt: String,
    /** 사람이 보낸 메시지만 있다(시스템 메시지는 null). 아바타 색(id % 4)과 행 머리 이름에 쓴다. */
    @SerialName("sender_id") @Serializable(with = FlexibleIntSerializer::class) val senderId: Int? = null,
    @SerialName("sender_name") val senderName: String? = null,
    /** 누르면 열 화면(tf 알림, issue #158). params는 푸시와 같은 JSON 문자열. 옛 서버·옛 알림에는 없다. */
    val menu: String? = null,
    val route: String? = null,
    val params: String? = null,
) {
    /** 제목에서 앞의 "이름: "을 뺀 것(서버가 사람 메시지 제목을 "이름: 제목"으로 저장한다). */
    val subject: String
        get() = senderName?.let { title.removePrefix("$it: ") } ?: title

    /** 누르면 열 화면. 열 화면이 없거나 params를 못 읽으면 null. */
    val link: ScreenLink?
        get() {
            val menu = menu ?: return null
            val route = route ?: return null
            val obj = runCatching { Json.parseToJsonElement(params ?: "{}").jsonObject }.getOrNull() ?: return null
            return ScreenLink(menu, route, obj.mapValues { (it.value as? JsonPrimitive)?.contentOrNull ?: return null })
        }

    companion object {
        /** FCM data 페이로드(문자열 맵)에서 만든다. 필수 값이 없으면 null. */
        fun fromPushData(data: Map<String, String>): InboxMessage? {
            return InboxMessage(
                id = data["id"] ?: return null,
                kind = data["kind"] ?: "message",
                title = data["title"] ?: "",
                body = data["body"] ?: "",
                createdAt = data["created_at"] ?: "",
                senderId = data["sender_id"]?.toIntOrNull(),
                senderName = data["sender_name"],
            )
        }
    }
}

/** 숫자(REST)든 문자열(웹소켓·FCM 페이로드는 모두 문자열)이든 Int로 읽는다. 못 읽으면 null. */
internal object FlexibleIntSerializer : KSerializer<Int?> {
    override val descriptor: SerialDescriptor = PrimitiveSerialDescriptor("FlexibleInt", PrimitiveKind.STRING).nullable

    override fun deserialize(decoder: Decoder): Int? {
        val element = (decoder as? JsonDecoder)?.decodeJsonElement() ?: return decoder.decodeString().toIntOrNull()
        return (element as? JsonPrimitive)?.contentOrNull?.toIntOrNull()
    }

    override fun serialize(encoder: Encoder, value: Int?) {
        if (value == null) encoder.encodeNull() else encoder.encodeInt(value)
    }
}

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
