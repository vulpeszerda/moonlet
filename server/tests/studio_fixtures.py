"""미디어 스튜디오 시험 데이터: tmp에 까는 가짜 도구(fake_media_tool.py)와 실제 image-gen과 비슷한 capabilities·세트.

test_tools.py·test_studio.py(동작 검사)와 ui_fixtures.py(화면 스냅샷)가 같이 쓴다.
"""

import json
import shutil
import stat
import sys
from pathlib import Path

CAPS = {
    "contract": "moonlet-media/1", "tool": "image-gen", "version": "0.4.0", "tracks": ["sfw", "nsfw"], "kinds": ["image"],
    "data_root": "",
    "models": [
        {"name": "photo", "title": "실사", "note": "RealVisXL V5", "steps": 30, "cfg": 5.0, "seconds_per_image": 12,
         "size_multiple": 8, "tracks": ["sfw", "nsfw"]},
        {"name": "moss-fast", "title": "MOSS 빠름", "note": "장당 약 8초", "steps": 8, "cfg": 1.0, "seconds_per_image": 8,
         "size_multiple": 16, "tracks": ["sfw", "nsfw"]},
    ],
    "sizes": [{"name": "portrait", "title": "세로", "width": 832, "height": 1216},
              {"name": "square", "title": "정사각", "width": 1024, "height": 1024},
              {"name": "landscape", "title": "가로", "width": 1216, "height": 832}],
    "limits": {"per_scene": 8, "per_request": 32, "scenes": 8, "prompt_chars": 1000},
    "advanced": {"steps": [1, 60], "cfg": [0.0, 15.0], "seed": [1, 2147483647]},
    "recipes": [
        {"name": "portrait", "title": "인물 사진", "description": "자연광 인물 사진", "audience": "family", "model": "photo",
         "size": "portrait", "n": 4, "scenes": ["a smiling person in soft window light"], "variants": []},
        {"name": "poster", "title": "포스터", "description": "글자 없는 영화 포스터 느낌", "audience": "family",
         "model": "photo", "size": "portrait", "n": 2, "scenes": [], "variants": ["retro"]},
        {"name": "glamour", "title": "글래머 화보", "description": "화보", "audience": "owner", "model": "moss-fast",
         "size": "portrait", "n": 3, "scenes": ["glamour editorial photo"], "variants": ["korean"]},
        # audience가 빠진 레시피는 owner로 본다(계약 2.1)
        {"name": "pilates", "title": "필라테스", "description": "", "model": "moss-fast", "size": "portrait", "n": 2,
         "scenes": [], "variants": []},
    ],
    "translate": True, "hide_check": True,
}

# 실제 shorts-factory 0.2.0의 모양(2026-10-30 운영 맥 `shorts capabilities --json`): nsfw 전용, 레시피 없음,
# 명세에 없는 필드(worker·characters)가 더 있다. 캐릭터 이름은 지어낸 것.
SHORTS_CAPS = {
    "contract": "moonlet-media/1", "tool": "shorts-factory", "version": "0.2.0", "tracks": ["nsfw"], "kinds": ["image"],
    "data_root": "",
    "models": [{"name": "lustify", "title": "Lustify 실사", "note": "nsfw 실사 SDXL", "steps": 30, "cfg": 4.5,
                "seconds_per_image": 8, "size_multiple": 8, "tracks": ["nsfw"]}],
    "sizes": [{"name": "portrait", "title": "세로", "width": 832, "height": 1216},
              {"name": "square", "title": "정사각", "width": 1024, "height": 1024}],
    "limits": {"per_scene": 8, "per_request": 32, "scenes": 8, "prompt_chars": 1000},
    "advanced": {"steps": [1, 60], "cfg": [0.0, 15.0], "seed": [1, 2147483647]},
    "recipes": [], "translate": True, "hide_check": False, "worker": True,
    "characters": [{"name": "alice", "lora": True}, {"name": "bella", "lora": False}],
}

# 2단계 shorts-factory(계약 추가분 AR-20): 두 트랙의 영상 모델을 `video_models`로 따로 내놓고, 영상은 다른 폴더에 둔다.
# 이미지 모델은 1단계 그대로 nsfw만. data_roots는 FakeTool이 tmp 경로로 채운다.
VIDEO_CAPS = dict(
    SHORTS_CAPS, version="0.3.0", tracks=["sfw", "nsfw"], kinds=["image", "video"], data_roots=[],
    video_models=[{"name": "wan22-i2v", "title": "Wan 2.2 영상", "note": "고른 장을 첫 장면으로 짧게 움직여요(소리 없음)",
                   "input": "image", "tracks": ["sfw", "nsfw"], "fps": 16, "seconds": [2, 3, 5], "default_seconds": 5,
                   "sizes": [{"name": "portrait", "width": 480, "height": 832},
                             {"name": "landscape", "width": 832, "height": 480},
                             {"name": "square", "width": 640, "height": 640}],
                   "seconds_per_clip": 70, "audio": False}],
    video_limits={"per_request": 4, "prompt_chars": 500},
)


def make_set(key, images=2, scenes=1, **kw):
    return {
        "set": key, "track": None, "kind": "image", "title": key, "created_at": "2026-10-20T16:25:06+09:00",
        "recipe": None, "variant": None, "model": "moss-fast", "size": [832, 1216], "steps": 8, "cfg": 1.0, "negative": "",
        "requested_by": None, "legacy": False, "jobs": [],
        "scenes": [{"index": s, "prompt": f"scene {s}: a corgi in a yellow raincoat"} for s in range(1, scenes + 1)],
        "images": [{"image": f"p{s}_s{s * 100 + n}", "scene": s, "seed": s * 100 + n, "width": 832, "height": 1216,
                    "state": "ok", "hidden": None} for s in range(1, scenes + 1) for n in range(1, images + 1)],
        **kw,
    }


def make_video_set(key, clips=2, **kw):
    """영상 세트(계약 추가분 2.4): 영상 하나 = images[] 한 칸, 처음 고른 원본 장은 source."""
    return make_set(key, kind="video", model="wan22-i2v", size=[480, 832], fps=16, seconds=5,
                    source={"tool": "image-gen", "set": "20261030-kid", "image": "p1_s101"},
                    scenes=1, **kw) | {
        "images": [{"image": f"v1_s{n}", "scene": 1, "seed": n, "width": 480, "height": 832, "seconds": 5.06,
                    "frames": 81, "state": "ok", "hidden": None} for n in range(1, clips + 1)]}


class FakeTool:
    """tmp에 깐 가짜 도구 하나. state를 고친 뒤 save()하면 다음 명령부터 반영된다."""

    def __init__(self, root: Path, name="image-gen", caps=CAPS):
        self.dir = root / f"bin-{name}"
        self.dir.mkdir()
        self.cli = self.dir / name
        shutil.copy(Path(__file__).with_name("fake_media_tool.py"), self.cli)
        self.cli.write_text(f"#!{sys.executable}\n" + self.cli.read_text())
        self.cli.chmod(self.cli.stat().st_mode | stat.S_IEXEC)
        self.data_root = root / f"data-{name}"
        self.data_root.mkdir()
        caps = dict(caps, tool=name, data_root=str(self.data_root))
        if "data_roots" in caps:  # 영상 폴더는 data_root 밖에 따로
            self.video_root = root / f"videos-{name}"
            self.video_root.mkdir()
            caps["data_roots"] = [str(self.data_root), str(self.video_root)]
        self.state = {"capabilities": caps, "sets": [], "events": [],
                      "pod": {"state": "ready", "gpu": "RTX 4090", "cost_per_hour": 0.69, "currency": "USD",
                              "session_cost": 0.12, "boot_seconds": 240, "idle_off_minutes": 30, "idle_minutes": 4,
                              "busy": False},
                      "jobs": {"jobs": []},
                      "translate": {"items": []},
                      "submit": {"job": "j_new0001", "set": "20261030-210405-new", "position": 0,
                                 "estimate": {"images": 4, "seconds": 290, "pod_boot_seconds": 240, "pod_state": "off"}}}
        self.save()

    def save(self):
        (self.dir / "state.json").write_text(json.dumps(self.state, ensure_ascii=False))

    def calls(self, cmd: str | None = None) -> list[dict]:
        path = self.dir / "calls.jsonl"
        rows = [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []
        return [r for r in rows if cmd is None or r["args"][0] == cmd]

    def stdin(self, cmd: str) -> list[dict]:
        return [json.loads(r["stdin"]) for r in self.calls(cmd)]
