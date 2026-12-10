"""그리핀 입력창 받아쓰기(LEADER-1305): POST /api/cc/transcribe — WAV를 읽어 whisper에 넘기고 {text}. 집주인만, 무음은 모델을 부르지 않는다."""

import io
import math
import struct
import wave

import pytest

from moonlet_server import dictation
from test_api import OWNER, client, login  # noqa: F401  (client fixture 재사용)
from test_cc import FAMILY


def wav(seconds=1.0, rate=16_000, channels=1, amp=8000, width=2) -> bytes:
    n = int(seconds * rate)
    frames = b"".join(struct.pack("<h", int(amp * math.sin(2 * math.pi * 440 * i / rate))) * channels for i in range(n))
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(width)
        w.setframerate(rate)
        w.writeframes(frames if width == 2 else b"\0" * n * channels * width)
    return buf.getvalue()


def test_read_wav_mono_stereo_and_resample():
    mono = dictation.read_wav(wav(1.0))
    assert len(mono) == 16_000 and mono.dtype.name == "float32"
    assert 0.2 < float(abs(mono).max()) < 0.3
    stereo = dictation.read_wav(wav(0.5, channels=2))
    assert len(stereo) == 8_000
    resampled = dictation.read_wav(wav(1.0, rate=44_100))
    assert abs(len(resampled) - 16_000) <= 1


def test_read_wav_rejects_bad_input():
    with pytest.raises(dictation.DictationError) as e:
        dictation.read_wav(b"not a wav")
    assert e.value.status == 400
    with pytest.raises(dictation.DictationError) as e:
        dictation.read_wav(wav(0.1, width=1))
    assert e.value.status == 400
    with pytest.raises(dictation.DictationError) as e:
        dictation.read_wav(wav(131, rate=8_000))
    assert e.value.status == 413


def test_silence_and_too_short_skip_model():
    called = []
    engine = lambda a: called.append(a) or "시청해 주셔서 감사합니다"  # noqa: E731 — whisper가 무음에 지어내는 글
    assert dictation.transcribe(wav(2.0, amp=50), engine) == ""
    assert dictation.transcribe(wav(0.1), engine) == ""
    assert called == []
    assert dictation.transcribe(wav(1.0), engine) == "시청해 주셔서 감사합니다"
    assert len(called) == 1


def test_endpoint_owner_only_and_returns_text(client, monkeypatch):
    got = []
    monkeypatch.setattr(dictation, "_whisper", lambda a: got.append(len(a)) or "  안녕하세요   그리핀  ")
    owner = login(client, OWNER)
    r = client.post("/api/cc/transcribe", content=wav(1.0), headers={**owner, "Content-Type": "audio/wav"})
    assert r.status_code == 200, r.text
    assert r.json() == {"text": "  안녕하세요   그리핀  "}  # 다듬기는 _whisper 안에서(공백 하나로) — 여기선 바꿔 끼운 값 그대로
    assert got == [16_000]
    client.post("/api/admin/members", json={"email": FAMILY, "role_key": "captain"}, headers=owner)
    assert client.post("/api/cc/transcribe", content=wav(1.0), headers=login(client, FAMILY)).status_code == 403
    assert client.post("/api/cc/transcribe", content=b"", headers=owner).status_code == 400
    assert client.post("/api/cc/transcribe", content=b"RIFFxxxx", headers=owner).status_code == 400
    assert client.post("/api/cc/transcribe", content=wav(1.0)).status_code == 401


def test_whisper_joins_whitespace(monkeypatch):
    """모델 글의 앞뒤·겹친 공백은 한 칸으로(앱이 입력 칸 글 뒤에 한 칸 띄워 붙인다)."""
    import sys
    import types

    seen = {}
    fake = types.SimpleNamespace(transcribe=lambda audio, **kw: seen.update(kw) or {"text": " 안녕하세요.\n 그리핀  "})
    monkeypatch.setitem(sys.modules, "mlx_whisper", fake)
    assert dictation._whisper([0.0]) == "안녕하세요. 그리핀"
    assert seen["language"] == "ko" and seen["path_or_hf_repo"] == dictation.MODEL


@pytest.mark.live
def test_live_whisper_model_loads():
    """진짜 모델(맥미니 캐시)로 1초 소리 — 모델이 읽히고 글(빈 글이어도)을 돌려주나. `pytest -m live`일 때만."""
    assert isinstance(dictation.transcribe(wav(1.0)), str)
