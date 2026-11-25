package com.stellaforge.moonlet.desktop

import com.sun.jna.Callback
import com.sun.jna.Function
import com.sun.jna.NativeLibrary
import com.sun.jna.Pointer

/**
 * macOS: 브리핑 기사 웹뷰(WKWebView)에 초점이 있을 때의 ⌘C·⌘X·⌘V·⌘A·⌘Z·⇧⌘Z. macOS는 이 키를 메뉴 항목으로만 처리하는데 이 앱에는 편집 메뉴가
 * 없어 웹뷰에서 듣지 않았다(LEADER-1101). 앱 메뉴 안에 숨은 항목으로 둔다 — 받을 곳을 정하지 않아 초점이 있는 쪽이 받고,
 * Compose 화면은 이 동작을 몰라 지금처럼 제 키 처리를 쓴다. 메뉴 막대는 초점이 바뀔 때 AWT가 앱 메뉴만 남기고 지워 따로 메뉴를 두지 않는다.
 */
internal object MacEditKeys {
    private class Key(val action: String, val key: String)

    private val keys = listOf(Key("cut:", "x"), Key("copy:", "c"), Key("paste:", "v"), Key("selectAll:", "a"), Key("undo:", "z"), Key("redo:", "Z"))

    private interface Work : Callback {
        @Suppress("unused")
        fun invoke(context: Pointer?)
    }

    private val objc by lazy { NativeLibrary.getInstance("objc") }
    private fun fn(name: String): Function = objc.getFunction(name)
    private fun cls(name: String): Pointer = fn("objc_getClass").invokePointer(arrayOf(name))
    private fun sel(name: String): Pointer = fn("sel_registerName").invokePointer(arrayOf(name))
    private fun send(o: Pointer, selector: String, vararg args: Any?): Pointer? = fn("objc_msgSend").invokePointer(arrayOf(o, sel(selector), *args))
    private fun count(o: Pointer, selector: String): Long = fn("objc_msgSend").invokeLong(arrayOf(o, sel(selector)))
    private fun text(s: String): Pointer = send(cls("NSString"), "stringWithUTF8String:", s)!!

    // 네이티브가 나중에 부르므로 붙들어 둔다
    private val work = object : Work {
        override fun invoke(context: Pointer?) {
            runCatching { add() }
        }
    }

    /** 창이 뜬 뒤 한 번. 못 해도 앱은 그대로 돈다. */
    fun install() {
        runCatching {
            val system = NativeLibrary.getInstance("System")
            system.getFunction("dispatch_async_f").invokeVoid(arrayOf(system.getGlobalVariableAddress("_dispatch_main_q"), null, work))
        }
    }

    private fun add() {
        val menu = send(send(cls("NSApplication"), "sharedApplication")!!, "mainMenu") ?: return
        if (count(menu, "numberOfItems") == 0L) return
        val app = send(send(menu, "itemAtIndex:", 0L)!!, "submenu") ?: return
        for (k in keys) {
            val item = send(send(cls("NSMenuItem"), "alloc")!!, "initWithTitle:action:keyEquivalent:", text(k.action), sel(k.action), text(k.key)) ?: return
            send(item, "setHidden:", 1)
            send(item, "setAllowsKeyEquivalentWhenHidden:", 1)
            send(app, "addItem:", item)
        }
    }
}
