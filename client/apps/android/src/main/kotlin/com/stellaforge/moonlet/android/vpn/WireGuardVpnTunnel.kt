package com.stellaforge.moonlet.android.vpn

import android.content.Context
import android.content.Intent
import android.net.VpnService
import android.provider.Settings
import android.util.Log
import androidx.core.content.ContextCompat
import com.stellaforge.moonlet.core.vpn.VpnStartResult
import com.stellaforge.moonlet.core.vpn.VpnStatus
import com.stellaforge.moonlet.core.vpn.VpnTraffic
import com.stellaforge.moonlet.core.vpn.VpnTunnel
import com.stellaforge.moonlet.core.vpn.VpnTunnelConfig
import com.wireguard.android.backend.BackendException
import com.wireguard.android.backend.GoBackend
import com.wireguard.android.backend.Tunnel
import com.wireguard.config.Config
import com.wireguard.config.InetNetwork
import com.wireguard.config.Interface
import com.wireguard.config.Peer
import com.wireguard.crypto.Key
import com.wireguard.crypto.KeyPair
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.Json
import java.io.File
import java.net.InetAddress

/**
 * WireGuard(wireguard-go) 터널. 프로세스당 하나이며 [VpnForegroundService]가 터널이 올라가 있는 동안
 * 포그라운드 서비스로 프로세스를 붙잡고 상태 알림을 띄운다.
 *
 * - 모든 IPv4·IPv6를 터널로 보낸다. peer가 하나뿐인 기본 경로라 GoBackend가 터널 밖 통신을 막는다(누출 방지).
 * - Moonlet 앱 자신은 터널에서 뺀다. 노드가 죽거나 권한이 빠져도 서버와는 계속 통신해 상황을 알 수 있다.
 * - 개인키는 noBackupFilesDir에 둔다(클라우드 백업으로 기기 밖에 나가지 않게).
 */
class WireGuardVpnTunnel(private val context: Context) : VpnTunnel {
    private val _status = MutableStateFlow<VpnStatus>(VpnStatus.Disconnected)
    override val status: StateFlow<VpnStatus> = _status.asStateFlow()

    private val backend by lazy { GoBackend(context) }
    private val lock = Mutex()
    private val dir = File(context.noBackupFilesDir, "vpn")
    private val keyFile = File(dir, "private.key")
    private val lastConfigFile = File(dir, "last-config.json")

    /** 시스템 VPN 동의 창을 띄워 줄 화면. MainActivity가 살아 있는 동안 등록된다. */
    var consentLauncher: ((Intent) -> Unit)? = null
    private var pendingConsent: CompletableDeferred<Boolean>? = null

    /** 위치를 바꿀 때 GoBackend가 기존 터널을 내리며 DOWN을 알리는데, 그건 끊김으로 보지 않는다. */
    @Volatile private var switching = false

    private val tunnel = object : Tunnel {
        override fun getName() = TUNNEL_NAME

        // 사용자가 시스템 설정에서 끊거나 다른 VPN 앱이 자리를 가져가면(onRevoke) 여기로 DOWN이 온다.
        override fun onStateChange(newState: Tunnel.State) {
            if (newState == Tunnel.State.DOWN && !switching && _status.value !is VpnStatus.Failed) {
                _status.value = VpnStatus.Disconnected
            }
        }
    }

    override suspend fun publicKey(): String = withContext(Dispatchers.IO) { keyPair().publicKey.toBase64() }

    override suspend fun connect(config: VpnTunnelConfig): VpnStartResult {
        VpnService.prepare(context)?.let { intent ->
            if (!requestConsent(intent)) return VpnStartResult.PermissionDenied
        }
        return bringUp(config)
    }

    override suspend fun disconnect() = withContext(Dispatchers.IO) {
        lock.withLock {
            runCatching { backend.setState(tunnel, Tunnel.State.DOWN, null) }
                .onFailure { Log.w(TAG, "터널 내리기 실패", it) }
            _status.value = VpnStatus.Disconnected
        }
    }

    override fun traffic(): VpnTraffic? {
        if (_status.value !is VpnStatus.Connected) return null
        val stats = runCatching { backend.getStatistics(tunnel) }.getOrNull() ?: return null
        val handshake = stats.peers().firstOrNull()?.let { stats.peer(it)?.latestHandshakeEpochMillis } ?: 0L
        return VpnTraffic(stats.totalRx(), stats.totalTx(), handshake)
    }

    override fun openSystemSettings(): Boolean = runCatching {
        context.startActivity(Intent(Settings.ACTION_VPN_SETTINGS).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
    }.isSuccess

    /** 시스템 '항상 켜기 VPN'이 부팅 때 서비스를 깨우면 마지막으로 쓰던 위치로 다시 붙는다. */
    suspend fun reconnectLast() {
        val config = withContext(Dispatchers.IO) {
            runCatching { Json.decodeFromString(VpnTunnelConfig.serializer(), lastConfigFile.readText()) }.getOrNull()
        } ?: return
        bringUp(config)
    }

    fun onConsentResult(granted: Boolean) {
        pendingConsent?.complete(granted)
        pendingConsent = null
    }

    private suspend fun requestConsent(intent: Intent): Boolean = withContext(Dispatchers.Main) {
        val launcher = consentLauncher ?: return@withContext false
        val result = CompletableDeferred<Boolean>()
        pendingConsent?.complete(false)
        pendingConsent = result
        launcher(intent)
        result.await()
    }

    private suspend fun bringUp(config: VpnTunnelConfig): VpnStartResult = withContext(Dispatchers.IO) {
        lock.withLock {
            _status.value = VpnStatus.Connecting(config.nodeId, config.nodeName)
            // 터널보다 서비스가 먼저 포그라운드에 올라야 터널을 세우는 동안 프로세스가 죽지 않는다.
            runCatching { ContextCompat.startForegroundService(context, VpnForegroundService.startIntent(context)) }
                .onFailure { Log.w(TAG, "포그라운드 서비스 시작 실패(백그라운드 시작 제한?)", it) }
            try {
                switching = true
                backend.setState(tunnel, Tunnel.State.UP, wireGuardConfig(config))
                saveLastConfig(config)
                _status.value = VpnStatus.Connected(config.nodeId, config.nodeName, System.currentTimeMillis())
                VpnStartResult.Started
            } catch (e: Exception) {
                Log.w(TAG, "터널 올리기 실패", e)
                val message = describe(e)
                _status.value = VpnStatus.Failed(message)
                VpnStartResult.Failed(message)
            } finally {
                switching = false
            }
        }
    }

    private fun wireGuardConfig(config: VpnTunnelConfig): Config {
        val iface = Interface.Builder()
            .setKeyPair(keyPair())
            .apply {
                config.addresses.forEach { addAddress(InetNetwork.parse(it)) }
                config.dns.forEach { addDnsServer(InetAddress.getByName(it)) }
            }
            .setMtu(config.mtu)
            .excludeApplication(context.packageName)
            .build()
        val peer = Peer.Builder()
            .parsePublicKey(config.peerPublicKey)
            .parseEndpoint(config.endpoint)
            .parseAllowedIPs("0.0.0.0/0, ::/0")
            // 휴대폰은 NAT 뒤에 있으므로 노드 쪽에서 들어오는 패킷이 막히지 않게 주기적으로 길을 열어 둔다.
            .setPersistentKeepalive(25)
            .build()
        return Config.Builder().setInterface(iface).addPeer(peer).build()
    }

    @Synchronized
    private fun keyPair(): KeyPair {
        if (keyFile.exists()) {
            runCatching { return KeyPair(Key.fromBase64(keyFile.readText().trim())) }
                .onFailure { Log.w(TAG, "저장된 VPN 키가 손상되어 새로 만듭니다", it) }
        }
        val pair = KeyPair()
        writeAtomically(keyFile, pair.privateKey.toBase64())
        return pair
    }

    private fun saveLastConfig(config: VpnTunnelConfig) {
        runCatching { writeAtomically(lastConfigFile, Json.encodeToString(VpnTunnelConfig.serializer(), config)) }
    }

    private fun writeAtomically(file: File, text: String) {
        file.parentFile?.mkdirs()
        val tmp = File(file.parentFile, file.name + ".tmp")
        tmp.writeText(text)
        if (!tmp.renameTo(file)) error("파일을 저장하지 못했습니다: ${file.name}")
    }

    private fun describe(e: Exception): String = when ((e as? BackendException)?.reason) {
        BackendException.Reason.VPN_NOT_AUTHORIZED -> "VPN 연결이 허용되지 않았어요"
        BackendException.Reason.DNS_RESOLUTION_FAILURE -> "노드 주소를 찾지 못했어요"
        BackendException.Reason.UNABLE_TO_START_VPN -> "VPN 서비스를 시작하지 못했어요. 다른 VPN 앱이 켜져 있는지 확인해 주세요"
        BackendException.Reason.TUN_CREATION_ERROR -> "VPN 인터페이스를 만들지 못했어요. 다른 VPN 앱이 켜져 있는지 확인해 주세요"
        else -> "VPN을 연결하지 못했어요 (${e.message ?: e::class.simpleName})"
    }

    private companion object {
        const val TAG = "MoonletVpn"
        const val TUNNEL_NAME = "Moonlet"
    }
}
