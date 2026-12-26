package com.stellaforge.moonlet.desktop

import com.sun.jna.Memory
import com.sun.jna.Native
import com.sun.jna.Pointer
import com.sun.jna.platform.win32.Kernel32
import com.sun.jna.platform.win32.User32
import com.sun.jna.platform.win32.WinDef.HWND
import com.sun.jna.platform.win32.WinDef.RECT
import com.sun.jna.platform.win32.WinNT.HANDLE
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

    @Suppress("FunctionName")
    private interface Power : StdCallLibrary {
        fun CallNtPowerInformation(level: Int, input: Pointer?, inputSize: Int, output: IntByReference, outputSize: Int): Int
    }

    @Suppress("FunctionName")
    private interface Jobs : StdCallLibrary {
        fun CreateJobObjectW(security: Pointer?, name: Pointer?): HANDLE?
        fun SetInformationJobObject(job: HANDLE, infoClass: Int, info: Pointer, size: Int): Boolean
        fun AssignProcessToJobObject(job: HANDLE, process: HANDLE): Boolean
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

    /** 전체 화면 창(게임·영상)이 어느 모니터에든 떠 있는가. 맨 앞 창이 아니어도 센다 — 둘째 모니터에서 보는 영상. */
    fun fullScreen(): Boolean {
        var found = false
        User32.INSTANCE.EnumWindows({ hWnd, _ ->
            if (runCatching { coversMonitor(hWnd) }.getOrDefault(false)) found = true
            !found
        }, null)
        return found
    }

    private fun coversMonitor(hWnd: HWND): Boolean {
        if (!User32.INSTANCE.IsWindowVisible(hWnd) || extra.IsIconic(hWnd) || cloaked(hWnd)) return false
        val rect = RECT()
        if (!User32.INSTANCE.GetWindowRect(hWnd, rect)) return false
        val info = WinUser.MONITORINFO()
        val monitor = User32.INSTANCE.MonitorFromWindow(hWnd, WinUser.MONITOR_DEFAULTTONEAREST)
        if (!User32.INSTANCE.GetMonitorInfo(monitor, info).booleanValue()) return false
        val m = info.rcMonitor
        if (rect.left > m.left || rect.top > m.top || rect.right < m.right || rect.bottom < m.bottom) return false
        val name = CharArray(256)
        User32.INSTANCE.GetClassName(hWnd, name, name.size)
        return fullScreenStyle(Native.toString(name), User32.INSTANCE.GetWindowLong(hWnd, GWL_STYLE), User32.INSTANCE.GetWindowLong(hWnd, GWL_EXSTYLE))
    }

    /**
     * 화면을 다 덮은 창 가운데 전체 화면 앱인 것. 빼는 것: 바탕 화면(Progman·WorkerW), 제목 줄이 있는 창(작업 표시줄 없는 모니터에서
     * 최대화한 보통 창), 클릭이 지나가거나 활성이 안 되는 덮개(GPU 드라이버·게임 바 오버레이).
     */
    internal fun fullScreenStyle(className: String, style: Int, exStyle: Int): Boolean =
        className != "Progman" && className != "WorkerW" && style and WS_CAPTION != WS_CAPTION &&
            exStyle and (WS_EX_TOOLWINDOW or WS_EX_TRANSPARENT or WS_EX_NOACTIVATE) == 0

    /** 어떤 앱이 "화면을 끄지 마"를 걸어 두었는가 — 창으로 보는 영상·화상 통화·많은 게임. 우리 [ES_SYSTEM_REQUIRED][DesktopComputeHost.keepAwake]는 해당 없음. */
    fun displayRequired(): Boolean {
        val state = IntByReference()
        val status = power.CallNtPowerInformation(SYSTEM_EXECUTION_STATE, null, 0, state, 4)
        check(status == 0) { "CallNtPowerInformation $status" }
        return state.value and ES_DISPLAY_REQUIRED != 0
    }

    /**
     * 이 프로세스를 앱과 함께 끝나게 묶는다(작업 개체, KILL_ON_JOB_CLOSE). 핸들은 닫지 않는다 — 앱이 어떻게 죽든 Windows가 닫으며
     * 묶인 프로세스를 끝낸다. 묶였으면 true.
     */
    fun dieWithApp(pid: Long): Boolean {
        val job = appJob ?: return false
        val process = Kernel32.INSTANCE.OpenProcess(PROCESS_SET_QUOTA or PROCESS_TERMINATE, false, pid.toInt()) ?: return false
        return try { jobs.AssignProcessToJobObject(job, process) } finally { Kernel32.INSTANCE.CloseHandle(process) }
    }

    private val power: Power by lazy { Native.load("powrprof", Power::class.java) }
    private val jobs: Jobs by lazy { Native.load("kernel32", Jobs::class.java) }
    private val appJob: HANDLE? by lazy {
        jobs.CreateJobObjectW(null, null)?.takeIf { job ->
            // JOBOBJECT_EXTENDED_LIMIT_INFORMATION(64비트 144바이트)에서 LimitFlags(16바이트 자리)만 채운다
            val info = Memory(144).apply { clear(); setInt(16, JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE) }
            jobs.SetInformationJobObject(job, JOB_OBJECT_EXTENDED_LIMIT_INFORMATION, info, 144)
        }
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
    private const val GWL_STYLE = -16
    private const val WS_CAPTION = 0x00C00000
    private const val WS_EX_TRANSPARENT = 0x20
    private const val WS_EX_TOOLWINDOW = 0x80
    private const val WS_EX_NOACTIVATE = 0x08000000
    private const val SYSTEM_EXECUTION_STATE = 16
    private const val ES_DISPLAY_REQUIRED = 0x2
    private const val JOB_OBJECT_EXTENDED_LIMIT_INFORMATION = 9
    private const val JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000
    private const val PROCESS_TERMINATE = 0x1
    private const val PROCESS_SET_QUOTA = 0x100
    private const val DWMWA_CLOAKED = 14
    private const val SW_RESTORE = 9
    private const val VK_MENU = 0x12
    private const val KEYEVENTF_EXTENDEDKEY = 0x1
    private const val KEYEVENTF_KEYUP = 0x2
}
