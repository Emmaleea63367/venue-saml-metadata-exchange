"""把本地资料装配成一次完整演练，并执行登录往返与草稿判定。"""
from dataclasses import dataclass, field

from .drafts import evaluate_drafts
from .login import LoginError, LoginResult, verify_response
from .metadata import parse_package
from .venues import build_world
from .wire import load_fingerprint_labels, load_json, wire_bytes, WIRE

METADATA_FILES = [
    "metadata-12.xml",
    "metadata-17.xml",
    "metadata-18.xml",
    "metadata-19.xml",
    "metadata-20.xml",
]
RESPONSE_FILES = [
    "response-east-old.xml",
    "response-east-new.xml",
    "response-west-old.xml",
    "response-west-other.xml",
    "response-east-student.xml",
]
# 每个响应样本对应 requests.json 中的场馆请求名
RESPONSE_REQUEST = {
    "response-east-old.xml": "east-old",
    "response-east-new.xml": "east-new",
    "response-west-old.xml": "west-old",
    "response-west-other.xml": "west-other",
    "response-east-student.xml": "east-student",
}
# 响应样本送达的场馆
RESPONSE_VENUE = {
    "response-east-old.xml": "east",
    "response-east-new.xml": "east",
    "response-west-old.xml": "west",
    "response-west-other.xml": "west",
    "response-east-student.xml": "east",
}

# 演练“当前时刻”：所有部署与通知之后的营业分钟（当地 10:40）
DRILL_NOW = 640


@dataclass
class Attempt:
    filename: str
    result: LoginResult | None = None
    error: str = ""

    @property
    def accepted(self):
        return self.result is not None and self.result.accepted


@dataclass
class Drill:
    world: object
    packages: dict
    requests: dict
    attempts: list[Attempt] = field(default_factory=list)
    draft_decisions: list = field(default_factory=list)

    def accepted_logins(self):
        return {
            (a.result.venue_id, a.result.school_id, a.result.subject): a.result
            for a in self.attempts if a.accepted
        }


def build_drill():
    labels = load_fingerprint_labels()
    packages = {name: parse_package(name, labels=labels) for name in METADATA_FILES}
    world = build_world(packages, at=DRILL_NOW)
    requests = {row["name"]: row for row in load_json(WIRE / "requests.json")}

    drill = Drill(world=world, packages=packages, requests=requests)
    for filename in RESPONSE_FILES:
        venue = world.venues[RESPONSE_VENUE[filename]]
        request_record = requests[RESPONSE_REQUEST[filename]]
        try:
            result = verify_response(
                wire_bytes(filename), request_record, venue, world, labels)
            result.response_name = filename
            drill.attempts.append(Attempt(filename, result=result))
        except LoginError as exc:
            drill.attempts.append(Attempt(filename, error=str(exc)))

    drill.draft_decisions = evaluate_drafts(world, drill.accepted_logins())
    return drill
