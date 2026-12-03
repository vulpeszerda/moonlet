"""롤플레이 답의 영어 작업 메모 걷어 내기(rp_clean, 집주인 지시 LEADER-1234)."""

from moonlet_server.ccengine.rp_clean import meta_line, strip_meta

BODY = "*서하는 현관 앞에서 거울을 오래 들여다보았다. 넘긴 머리가 이마 위에서 단정했다.*\n\n\"다녀와. 점심 맛있게 먹고.\"\n\n" * 6


def test_leaked_check_keeps_last_full_rewrite():
    """세션 345 턴 20 꼴: 초안 → 영어 점검(목록 포함) → "Full text:" → 고친 판 → 영어 글자 수 계산 → 조각."""
    text = (BODY + "초안 끝.\n\nWait I used banned words. Let me check:\n"
            "- \"한 번 더\" contains \"한 번\" which is banned phrase \"한 번\"\n"
            "- \"아래\" in \"배 아래에\" - 아래 is banned\n\n"
            "Full text:\n\n" + BODY + "고친 판 끝.\n\n"
            "Floor cold, mouth hot, humming, she matches the rhythm. ~150. 720+150=870. Add a bit more.\n\n"
            "*침을 닦지 않는다.*")
    out, cut = strip_meta(text)
    assert out.endswith("고친 판 끝.") and out.startswith("*서하는") and cut > 0
    assert "Wait" not in out and "banned" not in out and "870" not in out


def test_normal_korean_with_english_words_untouched():
    """영어 대사 줄 · 묘사 속 영어 낱말 · 고유명사 · 짧은 영어 한 줄은 그대로."""
    for text in (BODY + "\"I love you, okay? Don't go.\"\n\n" + BODY,
                 BODY + "*스타벅스 컵을 내려놓으며 iPhone 화면을 껐다. heat이 아직 남았다.*",
                 BODY + "Okay.\n\n" + BODY,
                 "*서하가 Netflix를 켰다. 오늘은 Wednesday 정주행이었다.*"):
        assert strip_meta(text) == (text, 0)


def test_too_little_korean_left_keeps_original():
    """메모를 걷으면 남는 한국어가 짧다 — 잘못 잘라 답을 잃지 않게 원문 그대로."""
    text = "*짧게 웃었다.*\n\nLet me write the scene more carefully now.\n\n*고개를 들었다.*"
    assert strip_meta(text) == (text, 0)


def test_meta_line_rules():
    assert meta_line("Wait I used banned words. Let me check:")
    assert meta_line("Full text:")
    assert meta_line("- \"한 번 더\" contains \"한 번\" which is banned phrase \"한 번\"")
    assert not meta_line("\"I don't know what you mean.\"")
    assert not meta_line("*He said nothing at all.*")
    assert not meta_line("서하는 Wi-Fi 비밀번호를 다시 적어 두었다.")
    assert not meta_line("OK")
