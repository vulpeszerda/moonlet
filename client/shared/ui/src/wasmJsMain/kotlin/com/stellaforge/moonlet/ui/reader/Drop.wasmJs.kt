package com.stellaforge.moonlet.ui.reader

import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.ui.Modifier
import kotlinx.coroutines.await
import kotlinx.coroutines.launch
import kotlin.js.Promise

/*
 * 웹: 브라우저 창에 놓은 파일·폴더. 브라우저 파일은 다시 열 경로가 없어 이어 읽기에 남기지 않는다(UX-304 6절).
 * Compose 캔버스가 놓기를 받지 않아 창(window)의 drag·drop 이벤트를 직접 듣는다 — 서재 홈이 보이는 동안만.
 * 폴더는 놓는 그 순간에만 안을 볼 수 있어(webkitGetAsEntry) 놓을 때 안 파일 목록을 펼쳐 둔다. 바이트는 읽을 때 slice로.
 */

@Composable
internal actual fun rememberFileDrop(onHover: (Boolean) -> Unit, onDrop: (List<DropItem>) -> Unit): FileDrop? {
    val hover by rememberUpdatedState(onHover)
    val drop by rememberUpdatedState(onDrop)
    val scope = rememberCoroutineScope()
    DisposableEffect(Unit) {
        val off = listenDrops({ on -> hover(on) }) { promise ->
            scope.launch {
                val items = runCatching { toItems(promise.await()) }.getOrDefault(emptyList())
                if (items.isNotEmpty()) drop(items)
            }
        }
        onDispose { call(off) }
    }
    return FileDrop(keepsRecord = false, Modifier)
}

private fun toItems(arr: JsAny): List<DropItem> = (0 until jsLen(arr)).map { i ->
    val o = at(arr, i)
    val name = str(o, "name")
    if (flag(o, "dir")) {
        val kids = field(o, "kids")
        DropItem(name, "drop/$name", 0, true, children = (0 until jsLen(kids)).map { k ->
            val c = at(kids, k)
            val n = str(c, "name")
            DropItem(n, "drop/$name/$n", num(c, "size").toLong(), false, BlobRead(field(c, "file"), num(c, "size").toLong()))
        })
    } else DropItem(name, "drop/$name", num(o, "size").toLong(), false, BlobRead(field(o, "file"), num(o, "size").toLong()))
}

private class BlobRead(private val file: JsAny, override val size: Long) : RandomRead {
    override suspend fun read(from: Long, len: Int): ByteArray {
        val end = minOf(size, from + len)
        if (end <= from) return ByteArray(0)
        val bytes = u8(slice(file, from.toDouble(), end.toDouble()).await())
        return ByteArray(jsLen(bytes)) { byteAt(bytes, it).toByte() }
    }
}

// ---- 브라우저 ----

/** 창에 drag·drop을 걸고, 떼는 함수를 돌려준다. 놓으면 [onDrop]에 [{name,size,dir,file|kids}] Promise. */
private fun listenDrops(onHover: (Boolean) -> Unit, onDrop: (Promise<JsAny>) -> Unit): JsAny = js("""(() => {
  let depth = 0;
  const has = (e) => !!e.dataTransfer && Array.from(e.dataTransfer.types || []).includes('Files');
  const enter = (e) => { if (!has(e)) return; e.preventDefault(); depth++; onHover(true); };
  const over = (e) => { if (!has(e)) return; e.preventDefault(); e.dataTransfer.dropEffect = 'copy'; };
  const leave = (e) => { if (!has(e)) return; depth = Math.max(0, depth - 1); if (depth === 0) onHover(false); };
  const fileOf = (fe) => new Promise((ok, no) => fe.file(ok, no));
  const readAll = (dir) => new Promise((ok) => {
    const r = dir.createReader(); const out = [];
    const step = () => r.readEntries((es) => { if (!es.length) ok(out); else { out.push(...es); step(); } }, () => ok(out));
    step();
  });
  const walk = async (dir, prefix, out) => {
    for (const en of await readAll(dir)) {
      if (en.isDirectory) await walk(en, prefix + en.name + '/', out);
      else { const f = await fileOf(en); out.push({ name: prefix + en.name, size: f.size, file: f }); }
    }
  };
  const drop = (e) => {
    if (!has(e)) return;
    e.preventDefault(); depth = 0; onHover(false);
    const dt = e.dataTransfer;
    const files = Array.from(dt.files || []);
    const entries = Array.from(dt.items || []).filter((i) => i.kind === 'file').map((i) => i.webkitGetAsEntry ? i.webkitGetAsEntry() : null);
    onDrop((async () => {
      const res = [];
      for (let k = 0; k < files.length; k++) {
        const en = entries[k];
        if (en && en.isDirectory) { const kids = []; await walk(en, '', kids); res.push({ name: en.name, size: 0, dir: true, kids: kids }); }
        else res.push({ name: files[k].name, size: files[k].size, dir: false, file: files[k] });
      }
      return res;
    })());
  };
  window.addEventListener('dragenter', enter, true);
  window.addEventListener('dragover', over, true);
  window.addEventListener('dragleave', leave, true);
  window.addEventListener('drop', drop, true);
  return () => {
    window.removeEventListener('dragenter', enter, true);
    window.removeEventListener('dragover', over, true);
    window.removeEventListener('dragleave', leave, true);
    window.removeEventListener('drop', drop, true);
  };
})()""")

private fun call(f: JsAny): Unit = js("f()")
private fun jsLen(a: JsAny): Int = js("a.length")
private fun at(a: JsAny, i: Int): JsAny = js("a[i]")
private fun field(o: JsAny, k: String): JsAny = js("o[k]")
private fun str(o: JsAny, k: String): String = js("String(o[k])")
private fun num(o: JsAny, k: String): Double = js("Number(o[k])")
private fun flag(o: JsAny, k: String): Boolean = js("!!o[k]")
private fun slice(f: JsAny, a: Double, b: Double): Promise<JsAny> = js("f.slice(a, b).arrayBuffer()")
private fun u8(buf: JsAny): JsAny = js("new Uint8Array(buf)")
private fun byteAt(a: JsAny, i: Int): Int = js("a[i]")
