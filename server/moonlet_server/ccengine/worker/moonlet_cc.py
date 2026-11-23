#!/usr/bin/env python3
"""그리핀 스킬이 부르는 CLI(DV-436). 세션 엔진 훅 API에 묻고 JSON을 찍는다. 표준 라이브러리만 쓴다.

엔진 주소·훅 토큰·세션·턴은 `claude`가 물려준 env(`MOONLET_CC_*`)로 안다 — 비밀 값을 다룰 일이 없다.
  send-file <경로> [--name 이름]                        결과 파일을 이 세션으로 보낸다(moonlet-files)
  spawn --prompt 글 [--title 제목]                      같은 레포에 새 세션을 연다(moonlet-spawn)
  schedule add (--cron "0 9 * * *" | --in 1분 | --at "2026-11-10 14:05") --name 이름 --prompt 글 [--backend codex] [--model m]
  · schedule list · schedule remove <id>                (moonlet-schedule — --in·--at은 한 번만)
  notify <내용> [--title 제목]                           집주인 앱에 알림(moonlet-notify)
  sessions list · sessions read <세션 번호> [--limit N | --answer M]   다른 세션 읽기(moonlet-sessions)
  rename <제목>                                         이 세션 제목 바꾸기(moonlet-rename)
  screen [-d 기기] [--live | --last] · screen devices   집주인 앱 화면 사진 + 화면 정보(moonlet-screen)
"""

import argparse
import json
import os
import sys
import urllib.error
import urllib.request


def post(path: str, body: dict) -> dict:
    url = os.environ.get("MOONLET_CC_URL")
    if not url:
        sys.stderr.write("MOONLET_CC_URL이 없다 — 이 세션은 그리핀(Moonlet 세션 엔진) 안에서 돌고 있지 않다.\n")
        raise SystemExit(2)
    body = {"session": int(os.environ.get("MOONLET_CC_SESSION") or 0), "turn": int(os.environ.get("MOONLET_CC_TURN") or 0), **body}
    req = urllib.request.Request(
        url.rstrip("/") + path, data=json.dumps(body, ensure_ascii=False).encode(),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {os.environ.get('MOONLET_CC_HOOK_TOKEN', '')}"},
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        try:
            return {"ok": False, **json.load(e)}
        except ValueError:
            return {"ok": False, "error": f"HTTP {e.code}"}
    except OSError as e:
        return {"ok": False, "error": f"세션 엔진에 닿지 않음: {e}"}


def main(argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="moonlet_cc.py")
    sub = p.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("send-file")
    f.add_argument("path")
    f.add_argument("--name", default="")
    s = sub.add_parser("spawn")
    s.add_argument("--prompt", required=True)
    s.add_argument("--title", default="")
    sc = sub.add_parser("schedule").add_subparsers(dest="op", required=True)
    a = sc.add_parser("add")
    when = a.add_mutually_exclusive_group(required=True)
    when.add_argument("--cron")
    when.add_argument("--in", dest="after", help="지금부터 얼마 뒤 한 번: 1분 · 30m · 2시간 · 1h30m · 1일")
    when.add_argument("--at", help="이 시각에 한 번: '2026-11-10 14:05' 또는 14:05(다음에 오는 그 시각)")
    a.add_argument("--name", required=True)
    a.add_argument("--prompt", required=True)
    a.add_argument("--backend", default="", help="다른 에이전트로 돌리기: claude · codex · grok · opencode · kimi(비우면 이 세션 것)")
    a.add_argument("--model", default="", help="그 에이전트의 모델(비우면 --backend를 줬으면 그 에이전트 기본, 아니면 이 세션 모델)")
    sc.add_parser("list")
    r = sc.add_parser("remove")
    r.add_argument("id", type=int)
    ss = sub.add_parser("sessions").add_subparsers(dest="op", required=True)
    ss.add_parser("list")
    rd = ss.add_parser("read")
    rd.add_argument("id", type=int)
    rd.add_argument("--limit", type=int, default=20)
    rd.add_argument("--answer", type=int, default=None, help="인용 표시의 m — 그 답 하나만 전부")
    rn = sub.add_parser("rename")
    rn.add_argument("title")
    nt = sub.add_parser("notify")
    nt.add_argument("text")
    nt.add_argument("--title", default="")
    sn = sub.add_parser("screen")
    sn.add_argument("what", nargs="?", choices=["devices"], help="devices: 화면을 볼 수 있는 기기 목록")
    sn.add_argument("-d", "--device", default="", help="기기 id·앞 4자 이상·호스트 이름·플랫폼(android 등). 비우면 가장 최근에 쓴 기기")
    when = sn.add_mutually_exclusive_group()
    when.add_argument("--live", action="store_const", const="live", dest="mode", help="지금 화면을 찍는다")
    when.add_argument("--last", action="store_const", const="last", dest="mode", help="그리핀으로 넘어오기 직전에 보관한 화면")
    args = p.parse_args(argv)

    if args.cmd == "send-file":
        out = post("/v1/hook/file", {"path": os.path.abspath(os.path.expanduser(args.path)), "name": args.name})
    elif args.cmd == "spawn":
        out = post("/v1/hook/spawn", {"prompt": args.prompt, "title": args.title})
    elif args.cmd == "schedule":
        body = {"op": args.op}
        if args.op == "add":
            body |= {"cron": args.cron or "", "at": args.at or "", "after": args.after or "", "name": args.name, "prompt": args.prompt,
                     "backend": args.backend, "model": args.model}
        elif args.op == "remove":
            body["id"] = args.id
        out = post("/v1/hook/schedule", body)
    elif args.cmd == "notify":
        out = post("/v1/hook/notify", {"text": args.text, "title": args.title})
    elif args.cmd == "rename":
        out = post("/v1/hook/rename", {"title": args.title})
    elif args.cmd == "screen":
        out = post("/v1/hook/screen", {"op": args.what or "get", "device": args.device, "mode": args.mode or "auto"})
    else:
        out = post("/v1/hook/sessions", {"op": args.op, "id": getattr(args, "id", None), "limit": getattr(args, "limit", 20),
                                         "answer": getattr(args, "answer", None)})
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if out.get("ok", True) else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
