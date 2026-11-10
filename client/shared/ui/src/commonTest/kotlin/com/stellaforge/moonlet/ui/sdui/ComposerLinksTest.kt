package com.stellaforge.moonlet.ui.sdui

import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.TextRange
import androidx.compose.ui.text.input.TextFieldValue
import kotlin.test.Test
import kotlin.test.assertEquals

/** 입력창 링크 라벨(집주인 지시 LEADER-664): 글은 원래 URL, 화면에만 짧은 칩. 칩은 한 덩어리로 지워진다. */
class ComposerLinksTest {
    // 서버 tf.py griffin_continue가 채우는 실제 링크 꼴(ui/links.tf_ticket, LEADER-661)
    private val ticket = "moonlet://tf/moonlet.LEADER-618"

    @Test
    fun labelsReadLikeSlackAndGithub() {
        assertEquals("moonlet#431", linkLabel("https://github.com/vulpeszerda/moonlet/pull/431"))
        assertEquals("taskforce-engine#131", linkLabel("https://github.com/vulpeszerda/taskforce-engine/issues/131"))
        assertEquals("LEADER-618", linkLabel(ticket))
        assertEquals("LEADER-618", linkLabel("moonlet://tf/ticket?node=moonlet:/&t=LEADER-618"))  // 옛 주소(LEADER-661 전)
        assertEquals("LEADER-646", linkLabel("moonlet://tf/LEADER-646"))  // 인스턴스 접두어 없는 경로형
        assertEquals("LEADER-646", linkLabel("moonlet://tf/moonlet.LEADER-646"))
        assertEquals("DV-437", linkLabel("moonlet://tf/ticket?node=moonlet&id=DV-437"))
        assertEquals("그리핀 대화 #12", linkLabel("moonlet://griffin/12"))
        assertEquals("그리핀 대화 #12", linkLabel("moonlet://admin.cc/session?s=12"))
        assertEquals("example.com/docs/a", linkLabel("https://www.example.com/docs/a?x=1"))
        assertEquals("example.com", linkLabel("https://example.com/"))
        assertEquals(32, linkLabel("https://example.com/" + "a".repeat(80)).length)
    }

    @Test
    fun findsLinksButNotTrailingPunctOrKorean() {
        val text = "봐 줘 ${ticket}왜? 그리고 https://github.com/o/r/pull/1."
        val links = composerLinks(text)
        assertEquals(listOf(ticket, "https://github.com/o/r/pull/1"), links.map { it.url })
        assertEquals(ticket, text.substring(links[0].start, links[0].end))
    }

    @Test
    fun screenShowsLabelButCursorNeverEntersLink() {
        val text = "$ticket 왜 멈췄어?"
        val t = LinkLabels(composerLinks(text), Color.Blue).filter(AnnotatedString(text))
        assertEquals(" LEADER-618  왜 멈췄어?", t.text.text)
        assertEquals(0, t.offsetMapping.originalToTransformed(0))
        assertEquals(12, t.offsetMapping.originalToTransformed(ticket.length)) // 칩 뒤
        assertEquals(12, t.offsetMapping.originalToTransformed(10)) // 링크 안 → 칩 뒤
        assertEquals(14, t.offsetMapping.originalToTransformed(ticket.length + 2))
        assertEquals(ticket.length, t.offsetMapping.transformedToOriginal(12))
        assertEquals(ticket.length, t.offsetMapping.transformedToOriginal(9)) // 칩 뒤쪽 반을 누르면 링크 뒤
        assertEquals(0, t.offsetMapping.transformedToOriginal(2)) // 앞쪽 반이면 링크 앞
        assertEquals(ticket.length + 2, t.offsetMapping.transformedToOriginal(14))
    }

    @Test
    fun backspaceAfterChipDeletesWholeLink() {
        val old = TextFieldValue("앞 $ticket", TextRange(2 + ticket.length))
        val new = TextFieldValue("앞 ${ticket.dropLast(1)}", TextRange(1 + ticket.length))
        assertEquals(TextFieldValue("앞 ", TextRange(2)), keepLinksWhole(old, new))
        // 칩 앞에서 Delete
        val before = TextFieldValue("$ticket 뒤", TextRange(0))
        assertEquals(TextFieldValue(" 뒤", TextRange(0)), keepLinksWhole(before, TextFieldValue("${ticket.drop(1)} 뒤", TextRange(0))))
        // 링크와 상관없는 글 지우기는 그대로
        val plain = TextFieldValue("$ticket 뒤", TextRange(ticket.length + 2))
        val erased = TextFieldValue("$ticket ", TextRange(ticket.length + 1))
        assertEquals(erased, keepLinksWhole(plain, erased))
    }

    @Test
    fun typingRightAfterChipStaysOutsideLink() {
        val old = TextFieldValue(ticket, TextRange(ticket.length))
        // 한글은 URL 글자가 아니라 그대로 붙는다
        val korean = TextFieldValue("${ticket}왜", TextRange(ticket.length + 1))
        assertEquals(korean, keepLinksWhole(old, korean))
        // 영문은 빈칸을 하나 두고
        assertEquals(TextFieldValue("$ticket a", TextRange(ticket.length + 2)),
            keepLinksWhole(old, TextFieldValue("${ticket}a", TextRange(ticket.length + 1))))
        // 폰 키보드가 조합 중이면(composition) 글을 바꾸지 않는다 — 바꾸면 키보드가 다시 시작해 친 글자가 사라진다
        val composing = TextFieldValue("${ticket}w", TextRange(ticket.length + 1), TextRange(ticket.length, ticket.length + 1))
        assertEquals(composing, keepLinksWhole(old, composing))
        // 칩 뒤에서 커서를 왼쪽으로 옮겨 링크 안에 들어가면 칩을 건너 앞으로, 앞에서 오른쪽이면 뒤로
        assertEquals(TextRange(0), keepLinksWhole(old, old.copy(selection = TextRange(ticket.length - 1))).selection)
        val start = old.copy(selection = TextRange(0))
        assertEquals(TextRange(ticket.length), keepLinksWhole(start, start.copy(selection = TextRange(1))).selection)
    }
}
