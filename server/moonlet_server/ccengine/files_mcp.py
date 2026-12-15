"""파일 노바 MCP 서버 `moonlet_files`(집주인 지시 LEADER-1361 3번, 명세 UX-434) — 노바 파일 대화의 도구.

생일·기념일(`people_mcp.py`)과 같은 꼴의 얇은 중계다: 엔진 `/v1/hook/files`(filesdesk.py)이 세션 대상(`files` · `files:dir|file:<기기>:<경로>`)을
보고, 쓰기는 owner_said(집주인이 계획을 보고 확인한 말)가 실제로 있는지 맞댄 뒤 Moonlet 서버 로컬 창구(`rc_local.py`의 `/files/*`)에 넘긴다.
진짜로 지우는 도구는 없다 — 지우기는 늘 휴지통(trash). 파일 내용·zip 속 읽기 도구(inspect·read·archive_list·archive_read·zip_check,
LEADER-1360·UX-433)도 이 서버에 있다 — 읽기만 하고, 압축을 기기에 풀어 쓰는 도구는 없다(집주인 결정 UP-410 ㄱ).
"""

import json
import os
import sys

from .permission_mcp import _post, _text

SERVER_NAME = "moonlet_files"
FILE_OPS = ("inspect", "read", "archive_list", "archive_read", "zip_check")
READ_OPS = ("find", "list_dir", "stat", "storage_scan") + FILE_OPS  # storage_scan = 저장 공간 분석(파일 메뉴 개선 10번)
FIND_PER_TURN = 5  # 한 답에서 find를 부를 수 있는 횟수(UX-435) — filesdesk가 센다
WRITE_OPS = ("rename", "move", "trash", "mkdir")
# 주간 정리안(LEADER-1362 3번, 서버 files_tidy.py): 보기·끝내기 + 때 바꾸기(owner_said — 엔진이 맞댄다)
TIDY_OPS = ("tidy_plan", "tidy_close", "tidy_schedule")
# 읽을 폴더 목록(LEADER-1362 1번 2단계, 집주인 결정 UP-417 D — 서버 files_scope.py) · 두 버전 비교(2번)
SCOPE_OPS = ("read_scope", "allow_folder", "disallow_folder")
COMPARE = "compare"
BUNDLE = "bundle"  # 서류 묶음(LEADER-1362 4번 — 서버 files_bundle.py): 맥미니에 폴더·PDF로 복사
BUNDLE_WAIT = 600.0  # 묶음은 PC에서 가져오기까지 기다린다(서버 한도 540초) — MCP 쪽 기다림(650초)보다 짧게
SAID_OPS = WRITE_OPS + ("tidy_schedule", "allow_folder", "disallow_folder", BUNDLE)  # 엔진이 owner_said를 맞대 보는 도구
OPS = READ_OPS + WRITE_OPS + TIDY_OPS + SCOPE_OPS + (COMPARE, BUNDLE)
READ_TEXT_MAX = 1024 * 1024  # 한 답에서 한 파일을 읽는 글 양(UX-435 3절) — filesdesk가 센다
TOOLS = tuple(f"mcp__{SERVER_NAME}__{t}" for t in OPS)
PATHS_MAX = 100  # 한 계획 건수 한도(휴지통 API 한도와 같다)

_OWNER_SAID = {"type": "string", "description": "정리 계획을 보인 뒤 집주인이 확인한 말, 원문 그대로(예: \"이대로 해\") — 엔진이 그 말이 "
                                               "이 대화의 가장 최근 집주인 메시지에 있는지 맞대 보고 없으면 거절한다"}
_TARGET = {"type": "string", "description": "기기: 맥미니는 \"server\", 연결된 PC는 그 기기 id('보던 화면'·list_dir 결과에 있는 값), "
                                           "이 휴대폰·이 PC는 \"local\"(보기·읽기만 — 바꾸기 도구는 주간 정리안의 이 휴대폰 줄만 local로 된다)"}
_PATH = {"type": "string", "description": "절대 경로(그 기기의 구분자 그대로)"}
_FILE = {"type": "string", "description": "파일의 절대 경로(그 기기의 구분자 그대로)"}
_OFFSET = {"type": "integer", "minimum": 0, "description": "이어 읽을 바이트 자리(앞 결과의 next_offset). 처음이면 비운다"}
_WHY = {"type": "string", "enum": ["pointed", "self"],
        "description": "pointed = 집주인이 가리킨 파일('보던 화면'·고른 파일에 있거나 집주인이 이름·경로를 말함) · self = 노바가 find 등으로 스스로 고름. "
                       "엔진이 맞대 보고 근거가 없으면 self로 다룬다. self는 기본 세 폴더(문서·다운로드·데스크톱)와 읽기 목록 폴더만 읽고, "
                       "그 밖이면 내용 없이 need_permission을 준다"}
_SIDE = {"type": "object", "properties": {"target": _TARGET, "path": _FILE, "why": _WHY}, "required": ["target", "path"]}
_FOLDER = {"type": "string", "description": "폴더 전체 경로(그 기기의 구분자 그대로 — need_permission의 folder 그대로)"}
_DEVICE = {"type": "string", "description": "기기 id(need_permission·read_scope의 target — 맥미니 \"server\", 이 기기 \"local\")"}
_PATHS = {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": PATHS_MAX, "description": f"절대 경로 목록({PATHS_MAX}개까지)"}
_TOOLS = [
    {"name": "find", "description": "이름을 모르는 파일 찾기 — 켜진 모든 기기(맥미니·연결된 PC, 집주인 기기만)에서 이름(맥미니는 글 내용까지)으로 찾는다. "
                                   "결과 줄: device(기기 이름)·target·name·path·kind·size·modified(YYYY-MM-DD)·content_match(내용으로 맞았나). "
                                   "기기마다 50개·10초까지. 못 본 기기는 skipped(이유). 파일 내용은 주지 않는다. "
                                   f"낱말을 바꿔 가며 여러 번 불러도 되지만 한 답에서 {FIND_PER_TURN}번까지.",
     "inputSchema": {"type": "object", "properties": {
         "query": {"type": "string", "description": "찾을 낱말 하나(2~100자, 예 \"보험\", \"증권\") — 문장 말고 파일 이름에 들 법한 낱말"},
         "devices": {"type": "array", "items": {"type": "string"}, "description": "찾을 기기 id만(맥미니 \"server\"). 비우면 모든 기기"},
         "kind": {"type": "string", "enum": ["document", "image", "video", "archive", "any"],
                  "description": "document(pdf·hwp·hwpx·doc·docx·xls·xlsx·ppt·pptx·txt·md) · image · video · archive · any(기본)"},
         "modified_after": {"type": "string", "description": "이 날(YYYY-MM-DD) 이후에 바뀐 것만(그날 포함)"},
         "modified_before": {"type": "string", "description": "이 날(YYYY-MM-DD) 이전에 바뀐 것만(그날 포함)"}},
         "required": ["query"]}},
    {"name": "list_dir", "description": "폴더 항목(이름·경로·종류·크기·바꾼 때 mtime ms) — 계획을 세우려고 본다. path를 비우면 그 기기의 첫 폴더들(roots·home).",
     "inputSchema": {"type": "object", "properties": {"target": _TARGET, "path": _PATH}, "required": ["target"]}},
    {"name": "stat", "description": "파일·폴더 하나의 정보.",
     "inputSchema": {"type": "object", "properties": {"target": _TARGET, "path": _PATH}, "required": ["target", "path"]}},
    {"name": "storage_scan", "description": "저장 공간 분석 — 파일 화면 [큰 파일·중복 찾기]와 같은 결과. kind large = 큰 순서 50개(entries: name·path·size·"
                                           "mtime·atime ms), dup = 내용이 같은 파일 묶음(groups: size·save(아낄 크기)·files — 맨 앞이 가장 오래된 것, 1MB 미만 제외, "
                                           "아낄 크기 순서 30묶음). 숨은 폴더·Library는 보지 않는다. 60초까지 — 넘으면 partial(그때까지 결과). "
                                           "맥미니·연결된 PC만(이 휴대폰·이 PC는 앱 화면에서). 지우기는 이 결과로 계획을 보이고 확인받은 뒤 trash로.",
     "inputSchema": {"type": "object", "properties": {
         "target": _TARGET, "path": {"type": "string", "description": "이 폴더 아래만(절대 경로). 비우면 그 기기 홈"},
         "kind": {"type": "string", "enum": ["large", "dup"]}}, "required": ["target", "kind"]}},
    {"name": "inspect", "description": "파일 하나의 크기·바꾼 때와, 앞 바이트 서명으로 본 실제 종류(kind_label). 이름과 내용이 다르면 note "
                                      "(예: 이름은 .zip인데 실은 HTML).",
     "inputSchema": {"type": "object", "properties": {"target": _TARGET, "path": _FILE, "why": _WHY}, "required": ["target", "path", "why"]}},
    {"name": "read", "description": "파일 내용 읽기. 글이면 offset부터 64KB(인코딩 짐작, 더 있으면 next_offset) · PDF면 page쪽부터 글 64KB(더 있으면 next_page) · "
                                   "docx면 글만 offset부터 64KB · 그림이면 축소 그림 한 장 · 압축·바이너리는 종류만(속은 archive_list·zip_check). "
                                   f"한 답에서 한 파일은 글 {READ_TEXT_MAX // 1024 // 1024}MB까지.",
     "inputSchema": {"type": "object", "properties": {"target": _TARGET, "path": _FILE, "why": _WHY, "offset": _OFFSET,
                                                      "page": {"type": "integer", "minimum": 1, "description": "PDF 이어 읽을 쪽(앞 결과의 next_page). 처음이면 비운다"}},
                     "required": ["target", "path", "why"]}},
    {"name": "archive_list", "description": "압축 속 목록(zip·cbz·jar·apk 등 zip 꼴, tar·tar.gz): 이름·크기·압축 방식, 1,000줄까지(넘으면 more). "
                                           "7z·rar는 속을 못 본다.",
     "inputSchema": {"type": "object", "properties": {"target": _TARGET, "path": _FILE, "why": _WHY}, "required": ["target", "path", "why"]}},
    {"name": "archive_read", "description": "압축 속 파일 하나를 read와 같은 꼴로(offset부터 64KB). 서버 메모리에서만 풀고 기기에 풀어 쓰지 않는다.",
     "inputSchema": {"type": "object", "properties": {"target": _TARGET, "path": _FILE, "why": _WHY,
                                                      "member": {"type": "string", "description": "압축 속 이름(archive_list의 name 그대로)"},
                                                      "offset": _OFFSET}, "required": ["target", "path", "member", "why"]}},
    {"name": "zip_check", "description": "zip이 왜 안 열리는지 진단: 끝 목록(EOCD)·가운데 목록 잘림, 머리(local header) 깨짐, 압축 방식, 암호, zip64, "
                                        "항목별 CRC. summary(결론 한 줄)·more·broken을 한국어로 준다. 큰 zip도 필요한 자리만 읽는다.",
     "inputSchema": {"type": "object", "properties": {"target": _TARGET, "path": _FILE, "why": _WHY}, "required": ["target", "path", "why"]}},
    {"name": "compare", "description": "두 파일(다른 기기여도 된다)의 글을 뽑아 바뀐 줄만(앞뒤 한 줄씩) 준다. 글·PDF(글 있는 것)·docx만 — hwp·스캔 PDF는 "
                                      "'글을 뽑을 수 없어요'. 결과: changes(바뀐 곳 수)·diff(@@ 전 <쪽|줄> → 후 <쪽|줄>, '- ' 전 · '+ ' 후)·"
                                      "64KB가 넘으면 앞부분만과 more(남은 곳 수). 읽기 규칙(why)은 read와 같다.",
     "inputSchema": {"type": "object", "properties": {"a": {**_SIDE, "description": "전(옛) 버전"}, "b": {**_SIDE, "description": "후(새) 버전"}},
                     "required": ["a", "b"]}},
    {"name": "read_scope", "description": "노바가 스스로 읽는 폴더 목록: 기기마다 기본 세 폴더(문서·다운로드·데스크톱)와 뺀 것(removed)·허락한 폴더(allowed).",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "allow_folder", "description": "읽기 목록에 폴더를 더한다(하위 폴더 포함). need_permission을 받아 집주인에게 묻고 허락받은 말로만. "
                                           "숨김·보호 폴더는 넣을 수 없다.",
     "inputSchema": {"type": "object", "properties": {"device": _DEVICE, "folder": _FOLDER, "owner_said": _OWNER_SAID},
                     "required": ["device", "folder", "owner_said"]}},
    {"name": "disallow_folder", "description": "읽기 목록에서 폴더를 뺀다(기본 세 폴더도 뺄 수 있다). 바뀐 목록을 먼저 보이고 집주인이 확인한 말로만.",
     "inputSchema": {"type": "object", "properties": {"device": _DEVICE, "folder": _FOLDER, "owner_said": _OWNER_SAID},
                     "required": ["device", "folder", "owner_said"]}},
    {"name": "rename", "description": "같은 폴더 안에서 이름 바꾸기(name은 새 이름만 — 경로 아님). 같은 이름이 있으면 실패. 확인받은 계획에 있는 줄만.",
     "inputSchema": {"type": "object", "properties": {"target": _TARGET, "path": _PATH, "name": {"type": "string"}, "owner_said": _OWNER_SAID},
                     "required": ["target", "path", "name", "owner_said"]}},
    {"name": "move", "description": "같은 기기 안 다른 폴더(to_dir)로 옮기기. 같은 이름이 있으면 덮지 않고 그 줄만 실패. 결과 done·failed(이유). "
                                   "기기 사이 옮기기는 없다. 확인받은 계획에 있는 줄만.",
     "inputSchema": {"type": "object", "properties": {"target": _TARGET, "paths": _PATHS, "to_dir": _PATH, "owner_said": _OWNER_SAID},
                     "required": ["target", "paths", "to_dir", "owner_said"]}},
    {"name": "trash", "description": "그 기기 휴지통으로 보내기(진짜로 지우지 않는다 — 휴지통에서 되살릴 수 있다). 결과 done·failed(이유). 확인받은 계획에 있는 줄만.",
     "inputSchema": {"type": "object", "properties": {"target": _TARGET, "paths": _PATHS, "owner_said": _OWNER_SAID},
                     "required": ["target", "paths", "owner_said"]}},
    {"name": "mkdir", "description": "새 폴더(path는 만들 폴더의 전체 경로, 부모 폴더는 있어야 한다). 확인받은 계획에 있는 줄만.",
     "inputSchema": {"type": "object", "properties": {"target": _TARGET, "path": _PATH, "owner_said": _OWNER_SAID},
                     "required": ["target", "path", "owner_said"]}},
    {"name": "tidy_plan", "description": "주간 정리안 보기(서버가 매주 다운로드·데스크톱을 보고 만든 것 — Android에서 연 대화면 이 휴대폰 Download 줄도 더한다). "
                                        "id를 비우면 열린 정리안. "
                                        "결과 items 줄: n(번호)·device·target·path·name·action(move|trash|mkdir|rename)·to·reason·group. "
                                        "notes = 못 본 기기 한 줄들, more = 다음 주로 넘긴 수. 열린 것이 없으면 none.",
     "inputSchema": {"type": "object", "properties": {"id": {"type": "integer", "description": "정리안 번호('보던 화면'의 정리안 id)"}}}},
    {"name": "tidy_close", "description": "정리안 끝내기 — 실행을 마쳤으면 done, 집주인이 \"이번 주는 됐어\"면 dismissed. 파일 첫 화면 줄이 사라진다.",
     "inputSchema": {"type": "object", "properties": {"id": {"type": "integer"}, "state": {"type": "string", "enum": ["done", "dismissed"]}},
                     "required": ["id", "state"]}},
    {"name": "tidy_schedule", "description": "정리안을 받을 때 바꾸기(기본 매주 일요일 오전 10시). 바뀔 때를 먼저 보이고 집주인이 확인한 말로.",
     "inputSchema": {"type": "object", "properties": {
         "weekday": {"type": "integer", "minimum": 0, "maximum": 6, "description": "0 월 · 1 화 · 2 수 · 3 목 · 4 금 · 5 토 · 6 일"},
         "hour": {"type": "integer", "minimum": 0, "maximum": 23, "description": "시(0~23, 한국 시간)"},
         "owner_said": _OWNER_SAID}, "required": ["weekday", "hour", "owner_said"]}},
    {"name": "bundle", "description": "서류 묶음: items(기기·경로)를 맥미니 '문서/Moonlet 묶음/<name> <오늘 날짜>/'에 복사한다(원본은 그대로, 같은 이름 폴더면 ' (2)'). "
                                     "as가 pdf·both면 같은 폴더에 '<name>.pdf' 하나 — PDF는 쪽 그대로, 그림은 한 장 한 쪽, items 순서대로. "
                                     "hwp·docx·xlsx 등은 PDF에 못 넣고 폴더에만(pdf_skipped). 한 번에 100개 · 합계 1GB까지(넘으면 거절). "
                                     "이 휴대폰(local) 파일은 이 대화를 연 앱이 올린다(앱이 닫혔으면 failed). 꺼진 PC 파일은 못 가져온다(failed). "
                                     "결과: place·files·pdf{name, pages}·pdf_skipped·failed. "
                                     "묶음 계획을 보이고 확인받은 그대로만.",
     "inputSchema": {"type": "object", "properties": {
         "name": {"type": "string", "description": "묶음 이름(예 \"2025 연말정산\") — 폴더 이름 앞부분과 PDF 이름"},
         "items": {"type": "array", "minItems": 1, "maxItems": PATHS_MAX, "description": f"묶을 파일 순서대로({PATHS_MAX}개까지)",
                   "items": {"type": "object", "properties": {"target": _TARGET, "path": _FILE}, "required": ["target", "path"]}},
         "as": {"type": "string", "enum": ["folder", "pdf", "both"], "description": "폴더로 · PDF로 · 둘 다(집주인이 말하지 않았으면 both)"},
         "owner_said": _OWNER_SAID}, "required": ["name", "items", "as", "owner_said"]}},
]
_TOOLS.sort(key=lambda t: OPS.index(t["name"]))  # 목록 순서 = OPS(팩 FILES_TOOLS와 같게)


def call(op: str, args: dict, env: dict) -> dict:
    """도구 결과(MCP content). 그림 읽기(read의 image_b64)는 그림 한 장 + 나머지 정보 글."""
    try:
        resp = _post("/v1/hook/files", {"op": op, "args": args}, env)
    except ValueError as e:
        return _text(f"파일 도구 오류: {e}", True)
    except OSError:
        return _text("세션 엔진에 닿지 않아 파일을 다룰 수 없다. 그대로 알려라.", True)
    image = resp.pop("image_b64", None) if isinstance(resp, dict) else None
    out = _text(json.dumps(resp, ensure_ascii=False), not resp.get("ok", False))
    if image:
        out["content"].insert(0, {"type": "image", "data": image, "mimeType": resp.get("mime") or "image/jpeg"})
    return out


def handle(req: dict, env: dict | None = None) -> dict | None:
    if "id" not in req:
        return None
    env = dict(os.environ) if env is None else env
    rid, method = req["id"], req.get("method")
    if method == "initialize":
        version = (req.get("params") or {}).get("protocolVersion") or "2024-11-05"
        result = {"protocolVersion": version, "capabilities": {"tools": {}}, "serverInfo": {"name": SERVER_NAME, "version": "1"}}
    elif method == "tools/list":
        result = {"tools": _TOOLS}
    elif method == "tools/call":
        params = req.get("params") or {}
        if params.get("name") not in OPS:
            return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32602, "message": "unknown tool"}}
        result = call(params["name"], params.get("arguments") or {}, env)
    elif method == "ping":
        result = {}
    else:
        return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": f"method not found: {method}"}}
    return {"jsonrpc": "2.0", "id": rid, "result": result}


def main() -> None:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except ValueError:
            continue
        resp = handle(req) if isinstance(req, dict) else None
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
