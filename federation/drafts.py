"""预约草稿在紧急停用后的保留与重新核验。

规则：
- 草稿保留给本人，creator_reference 只是此前的本地认证引用，不再是授权；
- 受影响范围内，只有本人经仍受认可的学校身份重新核验后才能提交；
- 同一人在同场馆另一条可独立证明、未受影响的会话，可照常办理其本有权限的草稿；
- 场馆之间授权独立：另一场馆接受同一学校，不代表本场馆也放行。
"""
from dataclasses import dataclass

from .wire import materials
from .venues import World


@dataclass
class DraftDecision:
    draft_id: str
    venue_id: str
    school_id: str
    subject: str
    status: str  # retained / submittable / requires_recheck
    reason: str


def evaluate_drafts(world: World, login_index):
    """login_index: (venue_id, school_id, subject) -> 本次演练实际核验通过的 LoginResult。"""
    decisions = []
    for draft in materials("drafts"):
        venue = world.venues[draft["venue"]]
        school_id = draft["school"]
        subject = draft["subject"]
        affected = any(s.school_id in ("", school_id) for s in world.stops)
        session = login_index.get((venue.venue_id, school_id, subject))

        if session is not None and session.accepted:
            decisions.append(DraftDecision(
                draft["id"], venue.venue_id, school_id, subject,
                "submittable",
                f"本人已用仍受认可的 {session.key_label} 重新核验，可提交"))
        elif affected:
            decisions.append(DraftDecision(
                draft["id"], venue.venue_id, school_id, subject,
                "requires_recheck",
                "旧认证引用命中紧急停用范围，草稿保留给本人，须经仍受认可的学校身份重新核验"))
        else:
            decisions.append(DraftDecision(
                draft["id"], venue.venue_id, school_id, subject,
                "retained",
                "未受停用影响，草稿保留；提交时按场馆常规核验"))
    return decisions
