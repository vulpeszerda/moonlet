"""가짜 미디어 도구 CLI(계약 moonlet-media/1). 실제 image-gen·shorts처럼 부르면 같은 폴더의 state.json에서 답한다.

- 받은 명령은 calls.jsonl에 남긴다(`args`, `stdin`).
- state.json: capabilities · sets(계약 2.5 `set` 모양 목록) · events(watch 사건) · oldest · fail({"cmd", "error", "code", "exit"})
  · file_path(file이 돌려줄 경로를 바꿈 — data_root 밖 시험).
- `file`은 data_root 안에 작은 JPEG(또는 원본 png)을 써 두고 그 경로를 준다. 영상 세트(kind video)의 원본은
  data_roots 마지막 폴더에 mp4로 쓴다(계약 2단계). 쇼츠의 clip·draft·final 칸도 같다(3단계). `watch`는 사건을 다 내보내고 끝난다.
- `shorts-update`(3단계)는 state의 `shorts-update` 값, 없으면 stdin의 그 세트를 준다.

Pillow 없이 돈다. 시험이 이 파일을 tmp에 `image-gen` 같은 이름으로 복사하고 실행 권한을 준다.
"""

import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
JPEG = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00" + b"\x00" * 64 + b"\xff\xd9"
MP4 = (b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00isomiso2" + b"\x00" * 4096)[:4096]  # ftyp 머리만 있는 4KB(재생은 안 됨)


def main() -> None:
    args = sys.argv[1:]
    stdin = sys.stdin.read() if args and args[-1] == "-" else None
    with open(os.path.join(HERE, "calls.jsonl"), "a") as f:
        f.write(json.dumps({"args": args, "stdin": stdin}, ensure_ascii=False) + "\n")
    state = json.load(open(os.path.join(HERE, "state.json")))
    pos = [a for a in args if not a.startswith("--") and a != "-"]
    cmd = pos[0]
    fail = state.get("fail")
    if fail and fail.get("cmd") in (cmd, "*"):
        print("사람용 설명", file=sys.stderr)
        print(json.dumps({"error": fail["error"], "code": fail.get("code", "internal")}, ensure_ascii=False), file=sys.stderr)
        sys.exit(int(fail.get("exit", 1)))
    sets = {s["set"]: s for s in state.get("sets", [])}
    if cmd == "capabilities":
        out(state["capabilities"])
    elif cmd == "sets":
        found = []
        for s in sets.values():
            summary = {k: v for k, v in s.items() if k not in ("images", "scenes", "script")}
            ok = [i for i in s.get("images", []) if i.get("state") == "ok"]
            # 쇼츠·캐릭터(3단계)는 세트에 count·cover를 싣는다 — 있으면 그 값
            summary.setdefault("count", len(ok))
            summary.setdefault("cover", next((i["image"] for i in ok if not i.get("hidden")), None))
            found.append(summary)
        out({"sets": found})
    elif cmd == "set":
        if pos[1] not in sets:
            die(4, "not_found", "그 기록을 찾을 수 없어요")
        out(sets[pos[1]])
    elif cmd == "file":
        opt = dict(a[2:].split("=", 1) for a in args if a.startswith("--") and "=" in a)
        variant = opt.get("variant", "original")
        key, image = pos[1], pos[2]
        if key not in sets:
            die(4, "not_found", "그 기록을 찾을 수 없어요")
        if state.get("file_path"):
            out({"path": state["file_path"], "mime": "image/jpeg", "size": 1})
            return
        caps = state["capabilities"]
        role = next((i.get("role") for i in sets[key].get("images", []) if i.get("image") == image), None)
        video = sets[key].get("kind") == "video" or role in ("clip", "draft", "final")  # 쇼츠 영상 칸도 mp4
        # 영상 세트는 data_roots의 마지막 폴더(영상 폴더)에 둔다 — data_root 밖이라 data_roots를 봐야 받을 수 있다
        root = (caps.get("data_roots") or [caps["data_root"]])[-1] if video else caps["data_root"]
        folder = os.path.join(root, key) if variant == "original" else os.path.join(root, key, "." + variant.replace("thumb", "thumbs"))
        os.makedirs(folder, exist_ok=True)
        ext, mime, body = ".jpg", "image/jpeg", JPEG
        if variant == "original":
            ext, mime, body = (".mp4", "video/mp4", MP4) if video else (".png", "image/png", JPEG * 40)
        path = os.path.join(folder, image + ext)
        with open(path, "wb") as fh:
            fh.write(body)
        out({"path": path, "mime": mime, "size": os.path.getsize(path)})
    elif cmd == "watch":
        opt = dict(a[2:].split("=", 1) for a in args if a.startswith("--") and "=" in a)
        events = state.get("events", [])
        latest = max([e["seq"] for e in events], default=0)
        oldest = state.get("oldest", events[0]["seq"] if events else latest + 1)
        out({"seq": 0, "type": "hello", "latest": latest, "oldest": oldest, "contract": state["capabilities"].get("contract")})
        since = int(opt["since"]) if "since" in opt else latest
        if since < oldest - 1:
            out({"seq": 0, "type": "reset"})
            since = latest
        for e in events:
            if e["seq"] > since:
                out(e)
    elif cmd == "shorts-update":  # 3단계 씬 고치기: state 값, 없으면 그 세트 그대로
        key = json.loads(stdin or "{}").get("set")
        out(state.get("shorts-update") or sets.get(key) or {})
    else:
        out(state.get(cmd, {}))


def out(obj) -> None:
    print(json.dumps(obj, ensure_ascii=False), flush=True)


def die(code: int, err: str, message: str) -> None:
    print(json.dumps({"error": message, "code": err}, ensure_ascii=False), file=sys.stderr)
    sys.exit(code)


if __name__ == "__main__":
    main()
