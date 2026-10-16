package com.stellaforge.moonlet.core.vpn

import com.russhwolf.settings.Settings
import com.stellaforge.moonlet.core.messaging.DeviceIdentity
import com.stellaforge.moonlet.core.network.ApiException
import com.stellaforge.moonlet.core.network.MoonletApi
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.collectLatest
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlin.time.Clock
import kotlin.time.Duration.Companion.seconds
import kotlin.time.ExperimentalTime

/** 해외 출구 노드(위치) 하나. */
@Serializable
data class VpnNode(
    val id: String,
    val name: String,
    val country: String,
    val online: Boolean,
    val endpoint: String? = null,
    @SerialName("public_key") val publicKey: String? = null,
)

/** 서버가 정해 준 이 기기의 터널 값. 개인키는 기기에만 있으므로 여기에 없다. */
@Serializable
data class VpnProfile(
    @SerialName("address_v4") val addressV4: String,
    @SerialName("address_v6") val addressV6: String,
    val dns: List<String>,
    val mtu: Int,
    val nodes: List<VpnNode>,
)

@Serializable
internal data class VpnPeerRequest(
    @SerialName("device_id") val deviceId: String,
    val platform: String,
    @SerialName("public_key") val publicKey: String,
)

/** 플랫폼 터널이 WireGuard 인터페이스를 올리는 데 쓰는 값. 모든 트래픽(IPv4·IPv6)을 노드로 보낸다. */
@Serializable
data class VpnTunnelConfig(
    val nodeId: String,
    val nodeName: String,
    val addresses: List<String>,
    val dns: List<String>,
    val mtu: Int,
    val peerPublicKey: String,
    val endpoint: String,
)

sealed interface VpnStatus {
    data object Disconnected : VpnStatus
    data class Connecting(val nodeId: String, val nodeName: String) : VpnStatus
    data class Connected(val nodeId: String, val nodeName: String, val sinceEpochMillis: Long) : VpnStatus
    data class Failed(val message: String) : VpnStatus
}

/** 터널 누적 통계. [lastHandshakeEpochMillis]가 0이면 아직 노드와 핸드셰이크를 못 했다. */
data class VpnTraffic(val rxBytes: Long, val txBytes: Long, val lastHandshakeEpochMillis: Long)

sealed interface VpnStartResult {
    data object Started : VpnStartResult
    /** 사용자가 시스템 VPN 연결 요청을 거절했다. */
    data object PermissionDenied : VpnStartResult
    data class Failed(val message: String) : VpnStartResult
}

/**
 * 플랫폼 VPN 터널. Android는 WireGuard(GoBackend) + 포그라운드 서비스로 구현한다.
 * 지원하지 않는 플랫폼은 [com.stellaforge.moonlet.core.PlatformServices.vpnTunnel]을 null로 둔다.
 */
interface VpnTunnel {
    val status: StateFlow<VpnStatus>

    /** 이 기기의 WireGuard 공개키. 키쌍이 없으면 만든다. 개인키는 기기 밖으로 나가지 않는다. */
    suspend fun publicKey(): String

    /** 필요하면 시스템 VPN 동의를 받고 터널을 올린다. 다른 노드에 붙어 있으면 바꿔 붙는다. */
    suspend fun connect(config: VpnTunnelConfig): VpnStartResult

    suspend fun disconnect()

    fun traffic(): VpnTraffic?

    /** 시스템 VPN 설정(항상 켜기·VPN 없는 연결 차단)을 열 수 있으면 연다. */
    fun openSystemSettings(): Boolean = false
}

/**
 * 위치 목록·선택·연결을 관리한다. 연결할 때마다 서버에 공개키를 다시 등록해 최신 노드 정보(공개키·주소)를 받으므로
 * 노드를 옮기거나 키를 바꿔도 앱 쪽에서 따로 할 일이 없다.
 */
class VpnManager internal constructor(
    private val api: MoonletApi,
    private val tunnel: VpnTunnel?,
    private val device: DeviceIdentity,
    private val settings: Settings = Settings(),
) {
    val supported: Boolean get() = tunnel != null

    val status: StateFlow<VpnStatus> = tunnel?.status ?: MutableStateFlow(VpnStatus.Disconnected)

    private val _profile = MutableStateFlow<VpnProfile?>(null)
    val profile: StateFlow<VpnProfile?> = _profile.asStateFlow()

    private val _selectedNodeId = MutableStateFlow(settings.getStringOrNull(KEY_SELECTED))
    val selectedNodeId: StateFlow<String?> = _selectedNodeId.asStateFlow()

    /** 공개키를 등록하고 최신 프로필(위치 목록 포함)을 받는다. */
    suspend fun refresh(): VpnProfile {
        val tunnel = tunnel ?: throw ApiException(0, "이 기기에서는 VPN을 쓸 수 없어요")
        val profile = api.registerVpnPeer(VpnPeerRequest(device.deviceId, device.platform.wire, tunnel.publicKey()))
        _profile.value = profile
        return profile
    }

    fun select(nodeId: String) {
        _selectedNodeId.value = nodeId
        settings.putString(KEY_SELECTED, nodeId)
    }

    /** 고른 위치(없으면 온라인인 첫 위치)로 연결한다. */
    suspend fun connect(): VpnStartResult {
        val tunnel = tunnel ?: return VpnStartResult.Failed("이 기기에서는 VPN을 쓸 수 없어요")
        val profile = try {
            refresh()
        } catch (e: ApiException) {
            return VpnStartResult.Failed(e.message)
        }
        val node = profile.nodes.firstOrNull { it.id == _selectedNodeId.value }
            ?: profile.nodes.firstOrNull { it.online }
            ?: return VpnStartResult.Failed("지금 연결할 수 있는 위치가 없어요")
        val endpoint = node.endpoint
        val publicKey = node.publicKey
        if (!node.online || endpoint == null || publicKey == null) {
            return VpnStartResult.Failed("${node.name} 노드가 지금 응답하지 않아요")
        }
        select(node.id)
        return tunnel.connect(
            VpnTunnelConfig(
                nodeId = node.id,
                nodeName = node.name,
                addresses = listOf(profile.addressV4, profile.addressV6),
                dns = profile.dns,
                mtu = profile.mtu,
                peerPublicKey = publicKey,
                endpoint = endpoint,
            ),
        )
    }

    suspend fun disconnect() {
        tunnel?.disconnect()
    }

    fun traffic(): VpnTraffic? = tunnel?.traffic()

    fun openSystemSettings(): Boolean = tunnel?.openSystemSettings() ?: false

    /**
     * 연결 중 노드와의 핸드셰이크가 끊기면 서버에 다시 물어본다. 권한이 빠졌으면(403) 터널을 내린다 —
     * 터널이 모든 트래픽을 잡고 있어서 그대로 두면 인터넷이 끊긴 채로 남는다.
     * Moonlet 앱 자신의 통신은 터널 밖으로 나가므로(플랫폼 구현이 제외) 노드가 죽어도 서버에는 닿는다.
     */
    @OptIn(ExperimentalTime::class)
    internal suspend fun watchdog() {
        status.collectLatest { status ->
            if (status !is VpnStatus.Connected) return@collectLatest
            while (true) {
                delay(WATCHDOG_INTERVAL)
                val traffic = traffic() ?: continue
                val age = Clock.System.now().toEpochMilliseconds() - traffic.lastHandshakeEpochMillis
                if (traffic.lastHandshakeEpochMillis != 0L && age < HANDSHAKE_STALE_MILLIS) continue
                try {
                    refresh()
                } catch (e: ApiException) {
                    if (e.status == 401 || e.status == 403) disconnect()
                }
            }
        }
    }

    internal fun clear() {
        _profile.value = null
    }

    private companion object {
        const val KEY_SELECTED = "moonlet.vpn.selected_node"
        val WATCHDOG_INTERVAL = 60.seconds
        // WireGuard는 트래픽이 있으면 2분마다 다시 핸드셰이크한다. 3분 넘게 없으면 노드나 권한을 의심한다.
        const val HANDSHAKE_STALE_MILLIS = 180_000L
    }
}
