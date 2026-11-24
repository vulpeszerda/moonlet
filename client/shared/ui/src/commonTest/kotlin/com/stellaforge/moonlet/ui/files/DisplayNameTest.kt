package com.stellaforge.moonlet.ui.files

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull

/** 퍼센트 인코딩 파일 이름을 화면에서만 풀어 보이기(집주인 지시 LEADER-1077, UX-312 1절 표 그대로). */
class DisplayNameTest {
    @Test
    fun decodesOnlyValidPercentEncodedNames() {
        val table = listOf(
            "%EB%82%A8%ED%8E%B8%EC%9D%84+%EC%9C%84%ED%95%B4.txt" to "남편을 위해.txt",
            "%5B%EA%B0%80%EC%A1%B1%EC%95%A0+%EB%B2%88%EC%99%B8" to "[가족애 번외",
            "C++ 입문.txt" to "C++ 입문.txt",
            "100% 완료.txt" to "100% 완료.txt",
            "남편을 위해.txt" to "남편을 위해.txt",
            "%FF%FE.txt" to "%FF%FE.txt",
            "a%2Fb.txt" to "a%2Fb.txt",
            "%E1%84.txt" to "%E1%84.txt",
            "report%20final.pdf" to "report final.pdf",
        )
        table.forEach { (raw, want) -> assertEquals(want, displayName(raw), raw) }
    }

    @Test
    fun refusesSeparatorsControlsAndBrokenEscapes() {
        listOf("a%5Cb.txt", "a%0Ab.txt", "a%00", "%", "ab%2", "%E1%84%Z1.txt", "%EF%BF%BD.txt").forEach { assertEquals(it, displayName(it), it) }
    }

    @Test
    fun renameDialogStartsWithShownNameAndSkipsSameName() {
        val raw = "%EB%82%A8%ED%8E%B8%EC%9D%84+%EC%9C%84%ED%95%B4.txt"
        // 창 처음 값 = 풀린 이름, 그대로 저장하면 한글 이름으로 바꾼다
        assertEquals("남편을 위해.txt", displayName(raw))
        assertEquals("남편을 위해.txt", renameTo(raw, displayName(raw)))
        // 인코딩이 아닌 이름은 처음 값 그대로 저장해도 부르지 않는다(취소는 onDismiss라 rename 자체가 없음)
        assertNull(renameTo("메모.txt", displayName("메모.txt")))
        assertEquals("새 이름.txt", renameTo("메모.txt", "새 이름.txt"))
    }
}
