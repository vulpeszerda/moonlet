package com.stellaforge.moonlet.ui.news

import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier

/**
 * 앱 안 웹뷰(브리핑 기사 상세, 설계 AR-52 5절 · UX-273 1절): 원문 페이지를 그 자리에 그린다.
 * 기사 상세 화면은 이것 하나만 부르고 플랫폼을 가르지 않는다 — 웹뷰가 없는 플랫폼은 [platformArticleWeb]이 null이다.
 */
internal interface ArticleWeb {
    /** [url]을 연다. 사람이 페이지를 스크롤할 때마다 [onScroll]에 세로로 움직인 양(아래로 +, 위로 −, px)을 알린다 — 추천 질문 칩 숨기기. */
    @Composable
    fun Content(url: String, onScroll: (Float) -> Unit, modifier: Modifier)
}

/**
 * 이 기기의 웹뷰(Android WebView · iOS WKWebView). 데스크톱·웹은 null — 원문은 브라우저(웹은 새 탭)로 열고
 * 앱은 같은 화면을 노바 패널만으로 그린다(UX-273 2절, UP-283 "데스크톱·웹 상세: 원문은 브라우저, 노바는 앱 패널").
 */
internal expect val platformArticleWeb: ArticleWeb?
