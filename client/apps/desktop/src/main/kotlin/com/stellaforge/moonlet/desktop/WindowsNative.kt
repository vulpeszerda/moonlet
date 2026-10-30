package com.stellaforge.moonlet.desktop

import com.sun.jna.Native
import com.sun.jna.Pointer
import com.sun.jna.platform.win32.Kernel32
import com.sun.jna.platform.win32.User32
import com.sun.jna.platform.win32.WinDef.HWND
import com.sun.jna.platform.win32.WinDef.RECT
import com.sun.jna.platform.win32.WinUser
import com.sun.jna.ptr.IntByReference
import com.sun.jna.win32.StdCallLibrary

/**
 * 원격 조종에 쓰는 Windows user32 기능 중 AWT Robot에 없는 것(창 목록·창 앞으로·유휴 시간·보안 화면·소리 키).
 * Windows가 아니거나 JNA를 못 올리면 [available]이 false — 부르는 쪽이 "unsupported"로 돌려준다.
 * 좌표는 Windows 실제 픽셀이다(JDK는 모니터별 DPI 인식 프로세스).
 */
internal object WindowsNative {
    @Suppress("FunctionName")
    private interface Extra : StdCallLibrary {
        fun IsWindow(hWnd: HWND): Boolean
        fun IsIconic(hWnd: HWND): Boolean
        fun GetWindowTextLengthW(hWnd: HWND): Int
        fun GetWindowTextW(hWnd: HWND, text: CharArray, max: Int): Int
        fun OpenInputDesktop(flags: Int, inherit: Boolean, access: Int): Pointer?
        fun CloseDesktop(desktop: Pointer): Boolean
        fun keybd_event(vk: Byte, scan: Byte, flags: Int, extraInfo: Pointer?)
    }

    @Suppress("FunctionName")
    private interface Dwm : StdCallLibrary {
        fun DwmGetWindowAttribute(hWnd: HWND, attribute: Int, value: IntByReference, size: Int): Int
    }

    class Window(val id: Long, val title: String, val pid: Int, val minimized: Boolean, val rect: RECT)

    // 이름에 W를 직접 붙였으니 이름 바꾸기 옵션 없이 올린다(char[] = wchar_t, boolean = BOOL).
    private val extra: Extra by lazy { Native.load("user32", Extra::class.java) }
    private val dwm: Dwm? by lazy { runCatching { Native.load("dwmapi", Dwm::class.java) }.getOrNull() }

    val available: Boolean by lazy {
        System.getProperty("os.name").orEmpty().lowercase().contains("win") && runCatching { User32.INSTANCE; extra; true }.getOrDefault(false)
    }

    /** 사람·조종 가리지 않고 마지막 키보드·마우스 입력 뒤 ms. */
    fun idleMs(): Long? {
        val info = WinUser.LASTINPUTINFO()
        if (!User32.INSTANCE.GetLastInputInfo(info)) return null
        return (Kernel32.INSTANCE.GetTickCount() - info.dwTime).toLong() and 0xFFFFFFFFL
    }

    /** 입력 데스크톱을 못 열면 잠금 화면·UAC 확인 창(보안 데스크톱)이 떠 있는 것이다. */
    fun secureDesktop(): Boolean {
        val desktop = extra.OpenInputDesktop(0, false, DESKTOP_READOBJECTS) ?: return true
        extra.CloseDesktop(desktop)
        return false
    }

    fun foreground(): Long? = User32.INSTANCE.GetForegroundWindow()?.let { Pointer.nativeValue(it.pointer) }?.takeIf { it != 0L }

    /** 작업 표시줄에 나올 만한 창(보이고, 제목이 있고, 숨김 처리·도구 창이 아님). EnumWindows 순서 = 맨 앞 것부터. */
    fun windows(): List<Window> {
        val out = mutableListOf<Window>()
        User32.INSTANCE.EnumWindows({ hWnd, _ ->
            runCatching { describe(hWnd) }.getOrNull()?.let(out::add)
            true
        }, null)
        return out
    }

    fun window(id: Long): Window? = describe(HWND(Pointer(id)))

    private fun describe(hWnd: HWND): Window? {
        if (!User32.INSTANCE.IsWindowVisible(hWnd) || cloaked(hWnd)) return null
        if (User32.INSTANCE.GetWindowLong(hWnd, GWL_EXSTYLE) and WS_EX_TOOLWINDOW != 0) return null
        val length = extra.GetWindowTextLengthW(hWnd)
        if (length <= 0) return null
        val buffer = CharArray(length + 1)
        extra.GetWindowTextW(hWnd, buffer, buffer.size)
        val pid = IntByReference()
        User32.INSTANCE.GetWindowThreadProcessId(hWnd, pid)
        val rect = RECT()
        User32.INSTANCE.GetWindowRect(hWnd, rect)
        return Window(Pointer.nativeValue(hWnd.pointer), Native.toString(buffer), pid.value, extra.IsIconic(hWnd), rect)
    }

    /** 가상 데스크톱·멈춘 UWP 앱 창은 '보임'인데 실제로는 안 보인다(DWM cloaked). */
    private fun cloaked(hWnd: HWND): Boolean {
        val value = IntByReference()
        return dwm?.DwmGetWindowAttribute(hWnd, DWMWA_CLOAKED, value, 4) == 0 && value.value != 0
    }

    /** 창을 앞으로. 최소화면 되살린다. 앞으로 왔으면 true. */
    fun focus(id: Long): Boolean {
        val hWnd = HWND(Pointer(id))
        if (!extra.IsWindow(hWnd)) return false
        if (extra.IsIconic(hWnd)) User32.INSTANCE.ShowWindow(hWnd, SW_RESTORE)
        // Windows는 다른 프로그램 창을 앞으로 가져오는 것을 막는다(포그라운드 잠금). Alt를 한 번 누르면 허용된다.
        tap(VK_MENU, extended = false)
        User32.INSTANCE.SetForegroundWindow(hWnd)
        return foreground() == id
    }

    /** 가상 키 하나를 눌렀다 뗀다(소리·재생 키는 확장 키). */
    fun tap(vk: Int, extended: Boolean = true) {
        val flag = if (extended) KEYEVENTF_EXTENDEDKEY else 0
        extra.keybd_event(vk.toByte(), 0, flag, null)
        extra.keybd_event(vk.toByte(), 0, flag or KEYEVENTF_KEYUP, null)
    }

    /** 소리·재생 키 이름 → Windows 가상 키. */
    val MEDIA_KEYS = mapOf(
        "volumemute" to 0xAD, "volumedown" to 0xAE, "volumeup" to 0xAF,
        "nexttrack" to 0xB0, "prevtrack" to 0xB1, "playpause" to 0xB3,
    )

    private const val DESKTOP_READOBJECTS = 0x0001
    private const val GWL_EXSTYLE = -20
    private const val WS_EX_TOOLWINDOW = 0x80
    private const val DWMWA_CLOAKED = 14
    private const val SW_RESTORE = 9
    private const val VK_MENU = 0x12
    private const val KEYEVENTF_EXTENDEDKEY = 0x1
    private const val KEYEVENTF_KEYUP = 0x2
}
