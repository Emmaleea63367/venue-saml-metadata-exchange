"""演练命令行入口：打印值班端报告，或输出机读 JSON 摘要。"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from federation.console import (
    channels_report,
    drafts_report,
    full_report,
    login_report,
    metadata_report,
    venue_login_view,
    venue_report,
)
from federation.engine import build_drill

VIEWS = {
    "all": full_report,
    "metadata": lambda: metadata_report(build_drill()),
    "venues": lambda: venue_report(build_drill()),
    "channels": lambda: channels_report(build_drill()),
    "logins": lambda: login_report(build_drill()),
    "drafts": lambda: drafts_report(build_drill()),
    "view": lambda: venue_login_view(build_drill()),
}


def summary_json():
    drill = build_drill()
    return json.dumps({
        "packages": {
            name: {
                "channel": p.channel, "serial": p.serial, "kind": p.kind,
                "trusted": p.trusted, "expired": p.expired,
                "out_of_scope": p.out_of_scope,
            } for name, p in drill.packages.items()
        },
        "logins": [
            {"file": a.filename, "accepted": a.accepted,
             "reason": a.error or (a.result.key_label if a.result else "")}
            for a in drill.attempts
        ],
        "drafts": [
            {"id": d.draft_id, "status": d.status, "reason": d.reason}
            for d in drill.draft_decisions
        ],
    }, ensure_ascii=False, indent=2)


def main():
    parser = argparse.ArgumentParser(description="联营 SAML 身份互认演练")
    parser.add_argument("view", nargs="?", choices=list(VIEWS), default="all")
    parser.add_argument("--json", action="store_true", help="输出机读 JSON 摘要")
    args = parser.parse_args()
    if args.json:
        print(summary_json())
    else:
        print(VIEWS[args.view]())


if __name__ == "__main__":
    main()
