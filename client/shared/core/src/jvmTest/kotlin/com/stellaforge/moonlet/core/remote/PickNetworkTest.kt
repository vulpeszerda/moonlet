package com.stellaforge.moonlet.core.remote

import kotlin.test.Test
import kotlin.test.assertEquals

/** 깨우기(Wake-on-LAN)에 알릴 카드 고르기(LEADER-1361 2번): 가상 카드는 빼고 유선 우선. */
class PickNetworkTest {
    private val wifi = NetCard("wlan0", "Intel(R) Wi-Fi 6 AX201", "aa:aa:aa:aa:aa:01", "192.168.0.21")
    private val wired = NetCard("eth3", "Realtek PCIe GbE Family Controller", "aa:aa:aa:aa:aa:02", "192.168.0.22")
    private val vm = NetCard("eth9", "Hyper-V Virtual Ethernet Adapter", "aa:aa:aa:aa:aa:03", "172.20.0.1")

    @Test
    fun prefersWiredAndSkipsVirtual() {
        assertEquals("aa:aa:aa:aa:aa:02" to "192.168.0.22", pickNetwork(listOf(vm, wifi, wired)))
        assertEquals("aa:aa:aa:aa:aa:01" to "192.168.0.21", pickNetwork(listOf(vm, wifi)))  // 유선이 없으면 Wi-Fi
        assertEquals(null, pickNetwork(listOf(vm)))
        assertEquals(null, pickNetwork(emptyList()))
    }
}
