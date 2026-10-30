"""이용 기록 요약을 손으로 다시 만든다(서버는 한 시간마다 스스로 만든다 — usage_rollup.py).

uv run python -m moonlet_server.usage_cli summary                 # 한국 시간 어제까지
uv run python -m moonlet_server.usage_cli summary --date 2026-10-30
"""

import argparse
from datetime import date

from .config import get_settings
from .db import Database
from .usage_rollup import UsageRollup


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Moonlet 이용 기록 요약")
    sub = parser.add_subparsers(dest="command", required=True)
    summary = sub.add_parser("summary", help="하루 요약·latest.md를 다시 만들고 30일 지난 원본을 지운다")
    summary.add_argument("--date", type=date.fromisoformat, help="요약할 날(한국 시간, 기본: 어제)")
    args = parser.parse_args(argv)

    settings = get_settings()
    db = Database(settings.database_url)
    db.create_all()
    for path in UsageRollup(settings, db).run_once(args.date):
        print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
