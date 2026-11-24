package com.stellaforge.moonlet.ui.files

import com.russhwolf.settings.PropertiesSettings
import com.stellaforge.moonlet.core.files.FileEntry
import com.stellaforge.moonlet.core.files.FileRoot
import com.stellaforge.moonlet.core.files.FileRoots
import com.stellaforge.moonlet.core.files.FileTarget
import com.stellaforge.moonlet.core.files.LOCAL_TARGET
import com.stellaforge.moonlet.core.network.MoonletApi
import com.stellaforge.moonlet.core.ui.ServerUiRepository
import com.stellaforge.moonlet.ui.sdui.MenuStacks
import com.stellaforge.moonlet.ui.sdui.ServerScreenViewModel
import com.stellaforge.moonlet.ui.sdui.decodeLinks
import com.stellaforge.moonlet.ui.sdui.encodeLinks
import com.stellaforge.moonlet.ui.sdui.menuStack
import com.sun.net.httpserver.HttpServer
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeout
import java.net.InetSocketAddress
import java.util.Properties
import kotlin.test.AfterTest
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertSame
import kotlin.test.assertTrue

/**
 * 서재에서 들어간 폴더 화면은 어느 길로 왔든 폴더와 뷰어로 여는 파일(txt·zip·cbz·jpg·jpeg·png·webp·gif)만 보인다(집주인 지시 LEADER-1076).
 * 길마다 서재 메뉴 스택(LibraryScreens)에 화면이 쌓인 모습 그대로 맨 위 폴더 화면의 링크로 목록을 거른다:
 * 출처 카드(맥미니·이 휴대폰·이 PC) · 하위 폴더 두 단계 · 경로 표시줄 · 🔍 · 뒤로 · 두 칸 · 뷰어 "파일 정보"에서 돌아오기 · 프로세스 뒤 되살리기.
 */
class LibraryReadableTest {
    /** 앱 화면은 서버에 화면을 받지 않는다. 되살릴 때 "열리나"만 묻는다 — 늘 200. */
    private val server = HttpServer.create(InetSocketAddress("127.0.0.1", 0), 0).apply {
        createContext("/api/ui/screen") { ex ->
            ex.requestBody.readBytes()
            val bytes = """{"route":"x","title":"x","body":[]}""".encodeToByteArray()
            ex.responseHeaders.add("Content-Type", "application/json")
            ex.sendResponseHeaders(200, bytes.size.toLong())
            ex.responseBody.use { it.write(bytes) }
        }
        start()
    }

    private fun repo() = ServerUiRepository(MoonletApi("http://127.0.0.1:${server.address.port}", tokenProvider = { null }))

    @AfterTest
    fun stop() = server.stop(0)

    private val mini = FileTarget("server", "맥미니", "server", "macos", online = true, ready = true)
    private val miniRoots = FileRoots("/Users/stella", listOf(FileRoot("Macintosh HD", "/")), "/", "macos")
    private val pc = FileTarget("pc-1", "STELLA-PC", "desktop", "windows", online = true, ready = true)
    private val pcRoots = FileRoots("C:\\Users\\stella", listOf(FileRoot("C:", "C:\\")), "\\", "windows")

    /** 한 폴더에 든 것: 읽을 것 + 못 읽는 것(경계 — 대문자 확장자·heic·bmp·숨김 파일 포함). */
    private fun folder(dir: String, sep: String = "/") = listOf(
        "만화" to "dir", "a.txt" to "file", "b.zip" to "file", "c.cbz" to "file", "D.JPG" to "file", "e.webp" to "file",
        "견적서.pdf" to "file", "영상.mp4" to "file", "사진.heic" to "file", "그림.bmp" to "file", "만화 해설.pdf" to "file", ".DS_Store" to "file",
    ).map { (n, k) -> FileEntry(n, dir.trimEnd(sep.first()) + sep + n, k, size = 1_000, hidden = n.startsWith(".")) }

    private val readable = setOf("만화", "a.txt", "b.zip", "c.cbz", "D.JPG", "e.webp")

    private fun prefs(hidden: Boolean = false) = FileViewPrefs(PropertiesSettings(Properties())).also { if (hidden) it.hidden(true) }

    /** [link]로 연 폴더 화면이 보여 줄 이름들(DirScreen과 같은 dirShown). */
    private fun shown(link: Map<String, String>, query: String = "", hidden: Boolean = false): Set<String> =
        dirShown(folder(link.getValue("p"), link["s"] ?: "/"), isReadingOnly(link), prefs(hidden), query).map { it.name }.toSet()

    private fun assertReadableOnly(link: Map<String, String>, why: String) {
        val names = shown(link)
        assertEquals(readable, names, "$why: 폴더와 txt·zip·cbz·그림만 — $link")
        assertTrue(names.none { it.endsWith(".pdf") || it.endsWith(".mp4") }, "$why: pdf·mp4가 보이면 안 됨")
    }

    private suspend fun until(check: () -> Boolean) = withTimeout(10_000) {
        while (!withContext(Dispatchers.Main) { check() }) delay(20)
    }

    private suspend fun open(vm: ServerScreenViewModel, params: Map<String, String>, route: String = FILES_DIR, fromLeft: Boolean = false) {
        val before = withContext(Dispatchers.Main) { vm.current }
        withContext(Dispatchers.Main) { if (fromLeft) vm.open(route, params, origin = vm.stack.first()) else vm.open(route, params) }
        until { vm.current !== before && vm.current.route == route }
    }

    private suspend fun top(vm: ServerScreenViewModel): Map<String, String> = withContext(Dispatchers.Main) {
        assertSame(if (vm.current.route == FILES_DIR) DirKind else ViewKind, vm.current.kind, "서재 스택에서도 앱 폴더 화면이어야 함")
        vm.current.link.second
    }

    @Test
    fun sourceCardsOpenReadableOnly() {
        // 맥미니 · 이 휴대폰(Android) · 이 PC(맥·Windows) · 연결된 PC
        val local = localTarget("android")!!
        val androidRoots = FileRoots("/storage/emulated/0", emptyList(), "/", "android")
        assertReadableOnly(sourceParams(mini, miniRoots), "맥미니")
        assertReadableOnly(sourceParams(local, androidRoots), "이 휴대폰")
        assertReadableOnly(sourceParams(localTarget("macos")!!, miniRoots), "이 PC(맥)")
        assertReadableOnly(sourceParams(localTarget("windows")!!, pcRoots), "이 PC(Windows)")
        assertReadableOnly(sourceParams(pc, pcRoots), "연결된 PC")
        assertEquals(LOCAL_TARGET, sourceParams(local, androidRoots)["t"])
        // 숨김 파일 보기를 켜도 읽을 것만
        assertTrue(".DS_Store" !in shown(sourceParams(mini, miniRoots), hidden = true))
        // 대조: '파일' 메뉴의 같은 폴더는 다 보인다(거르기는 서재에서만)
        assertTrue("견적서.pdf" in shown(dirParams(mini, miniRoots.home, miniRoots)))
    }

    @Test
    fun everyPathInLibraryStackKeepsFilter(): Unit = runBlocking {
        val vm = withContext(Dispatchers.Main) { menuStack(repo(), LIBRARY_MENU) }
        // 출처 카드 → 맥미니 홈
        open(vm, sourceParams(mini, miniRoots))
        assertReadableOnly(top(vm), "출처 카드")
        // 하위 폴더 두 단계
        open(vm, nextDirParams(top(vm), "/Users/stella/만화"))
        assertReadableOnly(top(vm), "하위 폴더 1")
        open(vm, nextDirParams(top(vm), "/Users/stella/만화/원피스"))
        assertReadableOnly(top(vm), "하위 폴더 2")
        // 경로 표시줄로 위 폴더
        open(vm, nextDirParams(top(vm), "/Users/stella"))
        assertReadableOnly(top(vm), "경로 표시줄")
        assertEquals("/", top(vm)["r"], "뿌리(경로 표시줄 맨 앞)는 그대로")
        // 🔍: "만화"로 거르면 "만화 해설.pdf"도 이름은 맞지만 안 보인다
        assertEquals(setOf("만화"), shown(top(vm), query = "만화"), "검색")
        // 뷰어 "파일 정보"(미리보기) → 뒤로
        open(vm, mapOf("t" to "server", "tn" to "맥미니", "p" to "/Users/stella/a.txt", "s" to "/"), route = FILES_VIEW)
        withContext(Dispatchers.Main) { vm.back() }
        assertReadableOnly(top(vm), "파일 정보에서 돌아옴")
        // 뒤로 가기로 돌아온 화면들
        withContext(Dispatchers.Main) { vm.back() }
        assertReadableOnly(top(vm), "뒤로 1")
        withContext(Dispatchers.Main) { vm.back() }
        assertReadableOnly(top(vm), "뒤로 2")

        // 프로세스가 끝났다 되살린 스택(#596)
        val saved = withContext(Dispatchers.Main) { MenuStacks().also { it.register(LIBRARY_MENU, vm) }.links() }
        val again = withContext(Dispatchers.Main) {
            menuStack(repo(), LIBRARY_MENU, restored = MenuStacks(decodeLinks(encodeLinks(saved))).take(LIBRARY_MENU))
        }
        delay(300)
        withContext(Dispatchers.Main) {
            assertEquals(listOf(LIBRARY_MENU, FILES_DIR, FILES_DIR), again.stack.map { it.route })
            again.stack.drop(1).forEach { assertReadableOnly(it.link.second, "되살린 화면") }
        }
    }

    @Test
    fun twoPaneKeepsFilter(): Unit = runBlocking {
        // 넓은 창: 왼쪽 서재 첫 화면, 오른쪽 폴더. 왼쪽에서 다른 출처를 누르면 오른쪽 칸이 바뀐다
        val vm = withContext(Dispatchers.Main) { menuStack(repo(), LIBRARY_MENU).also { it.twoPane = true } }
        open(vm, sourceParams(mini, miniRoots))
        open(vm, sourceParams(pc, pcRoots), fromLeft = true)
        withContext(Dispatchers.Main) { assertEquals(2, vm.stack.size, "왼쪽 칸이 연 화면은 오른쪽 칸을 바꾼다") }
        assertReadableOnly(top(vm), "두 칸 — 다른 출처")
        // 오른쪽 칸에서 하위 폴더 → 한 칸씩 밀려 왼쪽 칸도 폴더
        open(vm, nextDirParams(top(vm), "C:\\Users\\stella\\만화"))
        assertReadableOnly(top(vm), "두 칸 — 하위 폴더")
        withContext(Dispatchers.Main) { assertReadableOnly(vm.left!!.link.second, "두 칸 — 왼쪽 칸 폴더") }
    }
}
