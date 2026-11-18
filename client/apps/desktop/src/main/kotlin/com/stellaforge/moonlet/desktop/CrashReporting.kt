package com.stellaforge.moonlet.desktop

import io.sentry.Sentry

/**
 * 크래시·처리 안 된 오류를 Sentry(moonlet-desktop)로 보낸다(LEADER-900). macOS·Windows 모두 같은 프로젝트이고 OS는 이벤트에 함께 실린다.
 * DSN이 비면(개발 실행·시험·DSN 없이 만든 빌드) 켜지 않고 false. 개인정보(sendDefaultPii)는 보내지 않는다.
 * 기본 처리기(UncaughtExceptionHandler)를 Sentry가 감싸므로, Main의 이용 기록 처리기보다 먼저 부른다.
 */
fun initCrashReporting(dsn: String, versionName: String, versionCode: String, packaged: Boolean): Boolean {
    if (dsn.isBlank()) return false
    Sentry.init { options ->
        options.dsn = dsn
        options.release = "moonlet-desktop@$versionName+$versionCode"
        options.environment = if (packaged) "production" else "development"
        options.isSendDefaultPii = false
        // Sentry가 처리기를 넘겨받아도 지금처럼 꺼질 때 스택을 찍는다(Main의 printStackTrace는 이전 처리기가 없을 때만이다).
        options.isPrintUncaughtStackTrace = true
    }
    return true
}
