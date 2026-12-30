package com.stellaforge.moonlet.ui.reader

import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.lazy.LazyListItemInfo
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.Immutable
import androidx.compose.runtime.Stable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.layout.onGloballyPositioned
import androidx.compose.ui.layout.positionInRoot
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.TextMeasurer
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.unit.Constraints
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.ui.chat.ChatFind
import com.stellaforge.moonlet.ui.chat.markWord
import com.stellaforge.moonlet.ui.novel.needsLightInk
import com.stellaforge.moonlet.ui.theme.ReaderColors
import com.stellaforge.moonlet.ui.theme.Space
import kotlin.math.roundToInt

/*
 * 글 읽기 화면의 찾기(issue #1209, UP-462): 고른 낱말이 든 줄의 위끝을 늘 찾기 칸 아래끝 + 16dp에 둔다 — 막대·키보드에 가리지 않고,
 * 지금 낱말은 색을 뒤집어([FindPaint]) 한 줄에 같은 낱말이 둘이어도 안다. 소설([com.stellaforge.moonlet.ui.novel.NovelReader])과 서재 글([TextReader])이 함께 쓴다.
 */

/** 찾아 간 낱말: 글 안 위치 [pos], 그때의 건너뛴 횟수 [jump]. 고를 때마다 새로 만든다 — 같은 낱말을 다시 골라도 그 자리로 온다. */
internal class Found(val pos: Int, val jump: Int)

/** 찾아 간 낱말과 그 줄을 둘 자리. 손으로 굴리거나 쪽을 넘기면([leave]) 더는 끌어오지 않는다. */
@Stable
internal class FindSpot(private val find: ChatFind) {
    private var bar by mutableStateOf<Float?>(null)
    private var body by mutableStateOf<Float?>(null)
    private var found by mutableStateOf<Found?>(null)

    fun found(pos: Int, jump: Int) { found = Found(pos, jump) }
    fun leave() { found = null }

    /** 이어 칠 때 찾기 시작할 자리. 진행 막대 등으로 다른 데로 건너뛰었으면([jump]가 다르면) null. "없음"이어도 남는다("등ㄷ"을 거쳐 "등대"). */
    fun from(jump: Int): Int? = found?.takeIf { it.jump == jump }?.pos

    /** 지금 [top]에 보여야 할 낱말. 찾기를 닫았거나 찾은 것이 없으면 null. */
    fun shown(jump: Int): Found? = found?.takeIf { find.open && find.at != null && it.jump == jump }

    /** 찾은 줄의 위끝이 올 자리(본문 위끝에서 잰 px). 찾기가 닫혀 있거나 아직 칸이 놓이지 않았으면 null. */
    fun top(density: Density): Int? {
        val b = bar ?: return null
        val t = body ?: return null
        return if (find.open) (b - t).roundToInt() + with(density) { Space.LG.roundToPx() } else null
    }

    /** 찾기 칸에 붙인다 — 여백 뒤, 칸의 실제 크기를 재는 자리에. */
    val barEdge: Modifier = Modifier.onGloballyPositioned { bar = it.positionInRoot().y + it.size.height }

    /** 본문이 놓이는 상자에 붙인다. */
    val bodyEdge: Modifier = Modifier.onGloballyPositioned { body = it.positionInRoot().y }
}

/**
 * 찾은 낱말 칠하기(issue #1217): [word]는 모두 노랑, [at](글 전체에서 센 자리)의 지금 낱말만 본문 글자색 [ink]·바탕색 [paper]를 맞바꾼다.
 * 지금 낱말이 없으면("0/5") [at]은 null. 손으로 굴려도 남는다([FindSpot.shown]과 다르다).
 */
@Immutable
internal data class FindPaint(val word: String, val at: Int?, val ink: Color, val paper: Color) {
    /** 글의 [start]번째 글자부터인 조각 [text]를 칠한다. 앞 [bold]자는 굵게. */
    fun paint(text: String, start: Int, bold: Int): AnnotatedString {
        val yellow = if (needsLightInk(paper)) ReaderColors.FIND_DARK else ReaderColors.FIND
        val all = markWord(boldHead(text, bold), word, SpanStyle(background = yellow))
        val from = ((at ?: return all) - start).coerceAtLeast(0)
        val to = (at - start + word.length).coerceAtMost(text.length)
        if (from >= to) return all
        return buildAnnotatedString { append(all); addStyle(SpanStyle(color = paper, background = ink), from, to) }
    }
}

/** 이 조각(글의 [start]번째 글자부터)을 [find]대로 칠한 글. 찾는 중이 아니면(null이거나 빈 낱말) 굵게만. */
@Composable
internal fun String.marked(find: FindPaint?, start: Int = 0, bold: Int = 0): AnnotatedString =
    if (find == null || find.word.isEmpty()) boldHead(this, bold) else remember(this, find, start, bold) { find.paint(this, start, bold) }

/** 찾은 자리 [hits](글 순서) 가운데 [from]부터의 첫 번째. 뒤에 없으면 [hits]의 크기. */
internal fun nextHit(hits: List<Int>, from: Int): Int = hits.indexOfFirst { it >= from }.let { if (it < 0) hits.size else it }

/** [at]번째 글자가 든 줄의 위끝(글 위끝에서 잰 px). */
internal fun lineTop(measurer: TextMeasurer, text: AnnotatedString, style: TextStyle, width: Int, at: Int): Int {
    val r = measurer.measure(text, style, constraints = Constraints(maxWidth = width.coerceAtLeast(1)))
    return r.getLineTop(r.getLineForOffset(at.coerceIn(0, text.length))).roundToInt()
}

/** 본문 위끝에서 [line]px 아래에 걸친(또는 그 아래 첫) 줄 = 읽는 자리의 줄. 찾는 동안 위 여백이 커져도 같은 기준으로 본다. */
internal fun LazyListState.topItem(line: Int): LazyListItemInfo? = layoutInfo.let { l ->
    l.visibleItemsInfo.firstOrNull { it.offset + it.size + l.beforeContentPadding > line } ?: l.visibleItemsInfo.lastOrNull()
}

/**
 * 스크롤 본문의 여백. 찾는 동안([top]이 있을 때)만 위아래를 늘려 글 맨 처음 줄·맨 끝 줄도 [top]까지 올 수 있다.
 * 여백이 바뀌는 순간 그만큼 되굴려 보던 글은 움직이지 않는다.
 */
@Composable
internal fun findPadding(list: LazyListState, width: Dp, height: Dp, top: Int?): PaddingValues {
    val density = LocalDensity.current
    val pad = top ?: with(density) { Space.LG.roundToPx() }
    val was = remember(list) { intArrayOf(pad) }
    DisposableEffect(list, pad) {
        if (was[0] != pad) list.requestScrollToItem(list.firstVisibleItemIndex, list.firstVisibleItemScrollOffset + pad - was[0])
        was[0] = pad
        onDispose {}
    }
    val padDp = with(density) { pad.toDp() }
    return scrollPadding(width, top = padDp, bottom = if (top == null) Space.LG else (height - padDp).coerceAtLeast(Space.LG))
}

/**
 * 찾은 줄([found])을 [top]으로 굴린다 — 새로 골랐을 때와, 그대로 둔 채 창 폭·칸 자리가 바뀌었을 때만. 목록을 놓기 전에 불러 한 번에 그 자리에 그려진다.
 * [line]은 글 폭(px)을 받아 (목록의 몇 번째, 그 안에서 찾은 줄의 위끝)을 준다.
 */
@Composable
internal fun AimAtFound(list: LazyListState, found: Found?, width: Dp, top: Int?, line: (Int) -> Pair<Int, Int>?) {
    val density = LocalDensity.current
    DisposableEffect(list, found, width, top) {
        if (found != null && top != null) {
            val textWidth = with(density) { width.roundToPx() - scrollSide(width).roundToPx() * 2 }
            line(textWidth)?.let { (i, y) -> list.requestScrollToItem(i, y) }
        }
        onDispose {}
    }
}

/** 스크롤 본문의 여백: 목록은 창 폭 전체라 넓은 창의 양옆 빈 곳에서도 휠이 먹고, 글만 [BODY_MAX] 안에 가운데로 둔다. */
internal fun scrollPadding(width: Dp, top: Dp = Space.LG, bottom: Dp = Space.LG): PaddingValues =
    PaddingValues(start = scrollSide(width), end = scrollSide(width), top = top, bottom = bottom)

private fun scrollSide(width: Dp): Dp = Space.XL + ((width - BODY_MAX) / 2).coerceAtLeast(0.dp)
