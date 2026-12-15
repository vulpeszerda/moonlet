package com.stellaforge.moonlet.android.files

import androidx.work.NetworkType
import java.util.concurrent.TimeUnit
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/** 자동 백업(LEADER-1361 8번, 집주인 결정 UP-415 A): 하루 한 번, 충전 중 + 와이파이(측정 안 되는 네트워크)일 때만. */
class BackupScheduleTest {
    @Test
    fun dailyWhileChargingOnWifi() {
        val spec = backupRequest().workSpec
        assertEquals(TimeUnit.DAYS.toMillis(1), spec.intervalDuration)
        assertTrue(spec.constraints.requiresCharging())
        assertEquals(NetworkType.UNMETERED, spec.constraints.requiredNetworkType)
        assertEquals(BackupWorker::class.java.name, spec.workerClassName)
    }
}
