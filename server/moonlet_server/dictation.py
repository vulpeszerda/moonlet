"""그리핀 입력창 받아쓰기(집주인 지시 LEADER-1305, 답 UP-388 — 맥미니 whisper, UX-402 안 B).

앱이 녹음한 WAV(16kHz 모노 16비트 PCM)를 올리면 한국어 글을 돌려준다. 앱은 그 글을 입력 칸에 채우기만 한다(보내지 않음).
- 소리는 메모리에서만 다룬다 — 파일로 저장하거나 로그에 남기지 않는다. 받아쓴 글도 로그에 남기지 않는다.
- 모델은 mlx-whisper(Apple Silicon GPU). 처음 부를 때 한 번 읽어 서버 프로세스에 둔다(mlx_whisper가 마지막 모델을 들고 있음).
  GPU 하나라 한 번에 하나만 받아쓴다([_LOCK]).
- 디코딩에 ffmpeg를 쓰지 않는다 — WAV를 직접 읽어 배열로 넘긴다(launchd PATH에 ffmpeg가 없어도 된다).
"""

import io
import threading
import wave

MODEL = "mlx-community/whisper-large-v3-turbo"
RATE = 16_000
# 녹음은 앱이 2분에서 멈춘다(16kHz 16비트 모노 = 약 3.8MB). 다른 형식(44.1kHz 스테레오 등)도 받도록 넉넉히
MAX_BYTES = 24 * 1024 * 1024
MAX_SECONDS = 130
# 이보다 조용하면(최대 진폭, 16비트 정수 기준) 말이 없다고 보고 모델을 부르지 않는다 —
# whisper는 무음에 "시청해 주셔서 감사합니다" 같은 글을 지어내는 일이 있다
SILENCE_PEAK = 300

_LOCK = threading.Lock()


class DictationError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def read_wav(data: bytes):
    """WAV 바이트 → 16kHz 모노 float32 배열(-1..1). 16비트 PCM만 받는다."""
    import numpy as np

    try:
        with wave.open(io.BytesIO(data)) as w:
            channels, width, rate, frames = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
            raw = w.readframes(frames)
    except (wave.Error, EOFError) as e:
        raise DictationError(400, f"녹음 파일을 읽을 수 없어요({e})") from None
    if width != 2:
        raise DictationError(400, "16비트 WAV만 받아요")
    if rate <= 0 or frames / rate > MAX_SECONDS:
        raise DictationError(413, "2분까지 받아써요")
    pcm = np.frombuffer(raw, dtype="<i2")
    if channels > 1:
        pcm = pcm[: len(pcm) // channels * channels].reshape(-1, channels).mean(axis=1)
    audio = pcm.astype(np.float32) / 32768.0
    if rate != RATE and len(audio):
        n = int(round(len(audio) * RATE / rate))
        audio = np.interp(np.linspace(0, len(audio) - 1, n), np.arange(len(audio)), audio).astype(np.float32)
    return audio


def is_silent(audio) -> bool:
    return len(audio) < RATE // 4 or float(abs(audio).max()) * 32768 < SILENCE_PEAK


def _whisper(audio) -> str:
    import mlx_whisper

    with _LOCK:
        out = mlx_whisper.transcribe(
            audio, path_or_hf_repo=MODEL, language="ko", task="transcribe",
            # 앞 조각 글에 끌려 같은 말을 되풀이하지 않게(긴 말)
            condition_on_previous_text=False, verbose=None,
        )
    return " ".join(str(out.get("text") or "").split())


def transcribe(data: bytes, engine=None) -> str:
    """녹음 → 한국어 글(말이 없으면 ""). [engine]은 시험이 바꿔 끼운다(없으면 whisper)."""
    if not data:
        raise DictationError(400, "녹음이 비었어요")
    if len(data) > MAX_BYTES:
        raise DictationError(413, "2분까지 받아써요")
    audio = read_wav(data)
    if is_silent(audio):
        return ""
    return (engine or _whisper)(audio)
