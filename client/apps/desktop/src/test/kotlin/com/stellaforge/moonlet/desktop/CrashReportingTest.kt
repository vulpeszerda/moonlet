package com.stellaforge.moonlet.desktop

import io.sentry.Sentry
import io.sentry.protocol.SentryId
import kotlin.test.AfterTest
import kotlin.test.Test
import kotlin.test.assertFalse
import kotlin.test.assertNotEquals
import kotlin.test.assertTrue

class CrashReportingTest {
    @AfterTest
    fun close() = Sentry.close()

    @Test
    fun `DSN이 없으면 Sentry를 켜지 않는다`() {
        assertFalse(initCrashReporting(dsn = "", versionName = "1.0.0", versionCode = "1", packaged = true))
        assertFalse(Sentry.isEnabled())
    }

    /**
     * 연동 확인(LEADER-900): 환경 변수 SENTRY_DSN_DESKTOP이 있을 때만 moonlet-desktop에 시험 에러를 실제로 보낸다.
     * 평소 시험·배포 빌드에는 그 변수가 없어 건너뛴다.
     */
    @Test
    fun `DSN을 주면 시험 에러가 moonlet-desktop으로 간다`() {
        val dsn = System.getenv("SENTRY_DSN_DESKTOP").orEmpty()
        if (dsn.isBlank()) return
        assertTrue(initCrashReporting(dsn, versionName = "0.0.0-test", versionCode = "0", packaged = false))
        val id = Sentry.captureException(IllegalStateException("Moonlet Sentry 시험 에러(데스크톱 시험)"))
        Sentry.flush(10_000)
        assertNotEquals(SentryId.EMPTY_ID, id)
        println("SENTRY_TEST_EVENT_ID=$id")
    }
}
