package com.stellaforge.moonlet.ui.news

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.doubleOrNull
import kotlinx.serialization.json.jsonPrimitive

/*
 * 원문 페이지의 글 자리에 저장된 번역을 끼운다(집주인 지시 LEADER-1101, UX-321 3절, 결정 UP-337).
 * - 짝은 서버가 준 [원문 해시, 번역](news/segments.py). 페이지 글을 같은 방법으로 다듬고 해시해 맞으면 그 덩어리의 글만 바꾼다
 *   (글 노드의 data만 — HTML로 넣지 않는다). 서버의 key·digest와 이 파일의 key·digest는 늘 같은 값을 내야 한다.
 * - 본문 영역(맞은 긴 글을 품는 자리) 안에서만, 제목 짝은 h1에서도. 짧은 글(head)은 h1~h4만 — 사이트 메뉴가 바뀌지 않게.
 * - 페이지가 다시 그려 되돌리면 다시 끼운다(MAX_APPLY번까지). 주소가 바뀌면(페이지 안 이동) 멈춘다.
 * - 앱에 열어 주는 다리(JavascriptInterface 등)는 없다: 앱이 [REPORT]를 불러 숫자만 받고 [parseReport]가 값을 검사한다.
 */

/** 번역 짝 하나: 원문 해시 [h] → 번역 [ko]. [head]면 제목·소제목(h1~h4)에서만 맞춘다. */
internal class KoPair(val h: String, val ko: String, val head: Boolean)

internal fun parsePairs(raw: JsonArray?): List<KoPair> = raw.orEmpty().mapNotNull { el ->
    val o = el as? JsonObject ?: return@mapNotNull null
    val h = (o["h"] as? JsonPrimitive)?.content.orEmpty()
    val ko = (o["ko"] as? JsonPrimitive)?.content.orEmpty()
    if (h.isBlank() || ko.isBlank()) null else KoPair(h, ko, (o["head"] as? JsonPrimitive)?.booleanOrNull == true)
}

/** 페이지에 다시 끼우는 횟수 상한. */
private const val MAX_APPLY = 40

/** 끼우는 스크립트. 짝은 JSON 글로 넣는다(스크립트 안에서 JSON.parse — 글이 코드가 되지 않는다). */
internal fun injectScript(pairs: List<KoPair>): String {
    val data = JsonArray(pairs.map { JsonArray(listOf(JsonPrimitive(it.h), JsonPrimitive(it.ko), JsonPrimitive(if (it.head) 1 else 0))) }).toString()
    return INJECT.replace("__MAX__", MAX_APPLY.toString()).replace("__PAIRS__", jsString(data))
}

/** 자바스크립트 문자열 글(JSON 글 + 자바스크립트에서 줄바꿈인 U+2028·2029). */
internal fun jsString(s: String): String = JsonPrimitive(s).toString().replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")

private val INJECT = """
(function () {
  'use strict';
  if (window.top !== window || window.__mlKo) return;
  var map = new Map(), want = 0, seenIx = {};
  JSON.parse(__PAIRS__).forEach(function (p, i) { if (!map.has(p[0])) { map.set(p[0], {ko: p[1], head: !!p[2], i: i}); want += p[1].length; } });
  var path = location.origin + location.pathname;
  var SKIP = {SCRIPT: 1, STYLE: 1, NOSCRIPT: 1, SVG: 1, svg: 1, BUTTON: 1, IFRAME: 1};
  var done = new Map(), applies = 0, region = null, timer = null;
  var st = window.__mlKo = {report: report};
  function digest(s) {
    var k = s.normalize('NFC').replace(/[^\p{L}\p{N}]+/gu, '').toLowerCase();
    if (k.length < 2) return '';
    var a = 0xDEADBEEF, b = 0x41C6CE57;
    for (var i = 0; i < k.length; i++) { var c = k.charCodeAt(i); a = Math.imul(a ^ c, 2654435761); b = Math.imul(b ^ c, 1597334677); }
    var x = Math.imul(a ^ (a >>> 16), 2246822507) ^ Math.imul(b ^ (b >>> 13), 3266489909);
    var y = Math.imul(b ^ (b >>> 16), 2246822507) ^ Math.imul(a ^ (a >>> 13), 3266489909);
    return (4294967296 * (2097151 & y) + (x >>> 0)).toString(16);
  }
  st.digest = digest;
  function texts(el, out) {
    for (var n = el.firstChild; n; n = n.nextSibling) {
      if (n.nodeType === 3) out.push(n); else if (n.nodeType === 1 && !SKIP[n.tagName]) texts(n, out);
    }
    return out;
  }
  function put(el, ko) {
    var ns = texts(el, []);
    if (!ns.length) return;
    var best = ns[0];
    ns.forEach(function (n) { if (n.parentNode === el && (best.parentNode !== el || n.data.length > best.data.length)) best = n; });
    ns.forEach(function (n) { n.data = n === best ? ko : ''; });
    el.style.wordBreak = 'keep-all'; el.style.overflowWrap = 'anywhere'; el.lang = 'ko';
  }
  function candidates() {
    var out = [], els = document.querySelectorAll('p,li,h1,h2,h3,h4,figcaption,td,th,blockquote,[data-component="text-block"],div');
    for (var i = 0; i < els.length; i++) {
      var el = els[i];
      if (el.tagName === 'DIV' && (el.children.length > 6 || el.querySelector('p,div,li,article,section,h2'))) continue;
      var raw = texts(el, []).map(function (n) { return n.data; }).join('');
      if (!raw || raw.length > 8000) continue;
      var p = map.get(digest(raw));
      if (!p) continue;
      var head = /^H[1-4]$/.test(el.tagName);
      if (p.head && !head) continue;
      out.push({el: el, p: p, head: head});
    }
    return out;
  }
  function findRegion(found) {
    var body = found.filter(function (c) { return !c.head; }).map(function (c) { return c.el; });
    if (!body.length) return null;
    var need = Math.ceil(body.length * 0.8), e = body[Math.floor(body.length / 2)].parentElement;
    while (e && e !== document.body && body.filter(function (x) { return e.contains(x); }).length < need) e = e.parentElement;
    var wrap = e && e.closest('article,main');
    return wrap || e || document.body;
  }
  function apply() {
    if (location.origin + location.pathname !== path || applies >= __MAX__) return;
    var found = candidates();
    if (!found.length) return;
    if (!region || !region.isConnected) region = findRegion(found);
    var todo = found.filter(function (c) { return (region && region.contains(c.el)) || c.el.tagName === 'H1'; });
    if (!todo.length) return;
    applies++;
    todo.forEach(function (c) { put(c.el, c.p.ko); done.set(c.el, c.p); });
  }
  function shown(el) {
    if (!el.isConnected || !el.getClientRects().length) return false;
    var s = getComputedStyle(el);
    return s.visibility !== 'hidden' && s.display !== 'none' && +s.opacity > 0.05;
  }
  function covered() {
    // 화면을 격자(5×10)로 찍어 떠 있는 창(fixed·sticky)이 덮은 자리를 센다 — 3할 넘게 덮으면 동의·구독 창으로 본다(머리 줄·작은 띠는 1~2할)
    var w = innerWidth, h = innerHeight, hits = 0;
    for (var i = 0; i < 50; i++) {
      for (var e = document.elementFromPoint(w * (i % 5 + .5) / 5, h * (Math.floor(i / 5) + .5) / 10); e && e !== document.body; e = e.parentElement) {
        var pos = getComputedStyle(e).position;
        if ((pos === 'fixed' || pos === 'sticky') && !(region && (e.contains(region) || region.contains(e)))) { hits++; break; }
      }
    }
    if (hits > 15) return 1;
    var root = document.scrollingElement || document.documentElement;
    var lock = getComputedStyle(document.documentElement).overflowY === 'hidden' || getComputedStyle(document.body).overflowY === 'hidden' ||
      getComputedStyle(document.body).position === 'fixed';
    if (!lock || root.scrollHeight <= h * 1.3) return 0;
    for (var r = region; r && r !== document.body; r = r.parentElement) {
      if (/auto|scroll/.test(getComputedStyle(r).overflowY) && r.scrollHeight > r.clientHeight + 8) return 0;
    }
    return 2;
  }
  function report() {
    var seen = 0, counted = {};
    done.forEach(function (p, el) {
      if (counted[p.i] || !shown(el)) return;
      if (texts(el, []).map(function (n) { return n.data; }).join('').indexOf(p.ko) < 0) return;
      counted[p.i] = 1; seen += p.ko.length;
    });
    return JSON.stringify({want: want, seen: seen, cover: covered(), y: Math.round(window.scrollY || 0), applies: applies});
  }
  function kick() { if (timer) return; timer = setTimeout(function () { timer = null; try { apply(); } catch (e) {} }, 60); }
  new MutationObserver(kick).observe(document, {childList: true, subtree: true, characterData: true});
  window.addEventListener('load', kick);
  try { apply(); } catch (e) {}
})();
""".trimIndent()

/** 앱이 부르는 잰 값(글로 된 JSON). 아직 안 끼웠으면 빈 글. */
internal const val REPORT = "(function(){try{return window.__mlKo?window.__mlKo.report():''}catch(e){return ''}})()"

/** 문서가 준비됐나와 지금 주소(글로 된 JSON). */
internal const val PROBE = "(function(){try{return JSON.stringify([document.readyState,location.href])}catch(e){return ''}})()"

/** 페이지가 준 잰 값. 페이지 스크립트가 흉내 낼 수 있으니 숫자만 받고 범위를 벗어나면 버린다. */
internal class InjectReport(val want: Int, val seen: Int, val cover: Int, val y: Int, val applies: Int) {
    /** 남아 보이는 번역의 비율. 끼울 것이 없으면 0. */
    val ratio: Float get() = if (want <= 0) 0f else seen.toFloat() / want

    /** 실패: 덜 남아 보이거나, 동의·구독 창이 덮거나(1) 스크롤을 막는다(2). */
    val failed: Boolean get() = ratio < MIN_SEEN || cover != 0
}

/** 남아 보이는 번역 글자가 이보다 적으면 실패(UX-321 제안값 80% — 실제 기사로 맞춘다). */
internal const val MIN_SEEN = 0.8f

internal fun parseReport(raw: String?): InjectReport? {
    val o = runCatching { Json.parseToJsonElement(raw ?: return null) as? JsonObject }.getOrNull() ?: return null
    fun n(key: String, max: Int): Int? = (o[key] as? JsonPrimitive)?.takeIf { !it.isString }?.doubleOrNull?.takeIf { it >= 0 && it <= max }?.toInt()
    return InjectReport(
        want = n("want", 1_000_000) ?: return null, seen = n("seen", 1_000_000)?.takeIf { s -> s <= (n("want", 1_000_000) ?: 0) } ?: return null,
        cover = n("cover", 2) ?: return null, y = n("y", 100_000_000) ?: return null, applies = n("applies", MAX_APPLY) ?: return null,
    )
}

/** [PROBE]의 답: (readyState, 주소). */
internal fun parseProbe(raw: String?): Pair<String, String>? {
    val a = runCatching { Json.parseToJsonElement(raw ?: return null) as? JsonArray }.getOrNull() ?: return null
    return runCatching { a[0].jsonPrimitive.content to a[1].jsonPrimitive.content }.getOrNull()
}

/** [url]이 [start] 기사 페이지인가 — 호스트나 경로가 같다(사이트가 bbc.co.uk → bbc.com처럼 저절로 옮겨 보내기도 한다). */
internal fun samePage(url: String, start: String): Boolean {
    fun path(u: String) = u.substringAfter("://").substringBefore('?').substringBefore('#').substringAfter('/', "").trimEnd('/')
    val host = webHost(url) ?: return false
    return host == webHost(start) || path(url).let { it.isNotEmpty() && it == path(start) }
}

/** 주소의 호스트(www.·m.·amp. 뗀 소문자). http·https가 아니면 null. */
internal fun webHost(url: String): String? {
    val scheme = url.substringBefore("://", "").lowercase()
    if (scheme != "http" && scheme != "https") return null
    val host = url.substringAfter("://").substringBefore('/').substringBefore('?').substringBefore('#')
        .substringAfterLast('@').substringBefore(':').lowercase()
    return host.removePrefix("www.").removePrefix("m.").removePrefix("amp.").takeIf { it.isNotBlank() }
}
