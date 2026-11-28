"""值班端与场馆登录视图：人可读的演练报告。"""
from .engine import build_drill
from .wire import local_minutes_to_clock, materials


def _line(title):
    return f"\n== {title} " + "=" * max(0, 60 - len(title))


def metadata_report(drill):
    out = [_line("元数据包核验（发行签章 / 登记范围 / 序号）")]
    for name, package in drill.packages.items():
        status = "可建立信任" if package.trusted else "拒绝建立信任"
        out.append(
            f"- {name} 渠道={package.channel} 序号={package.serial} 类型={package.kind} "
            f"签章={package.signing_cert_label} 签名核验={package.signature_ok} -> {status}")
        for entity, entry in package.entities.items():
            out.append(f"    登记内实体 {entity} 键={entry.key_labels}")
        for entity in package.out_of_scope:
            out.append(f"    范围外实体（不建立信任） {entity}")
        for note in package.notes:
            out.append(f"    说明: {note}")
    return "\n".join(out)


def venue_report(drill):
    out = [_line("各场馆：下载了什么、实际选中了哪些证书")]
    for venue_id, venue in drill.world.venues.items():
        out.append(f"- 场馆 {venue_id}（{venue.entity}）接受学校={venue.trusted_schools}")
        for record in sorted(venue.inbox, key=lambda r: r.serial):
            downloaded = "未下载" if record.received_at is None else local_minutes_to_clock(record.received_at)
            activated = "未启用" if record.activated_at is None else local_minutes_to_clock(record.activated_at)
            trust = "可信" if record.trusted else "不可信"
            out.append(
                f"    序号 {record.serial} [{record.filename}] {trust} "
                f"下载={downloaded} 启用={activated}")
            for item in record.blocked:
                out.append(f"      拦截: {item}")
        out.append(f"    生效序号={venue.active_serial}")
        for entity, keys in venue.snapshot.items():
            out.append(f"    生效配置 {entity} 选中键={list(keys.values())}")
    return "\n".join(out)


def channels_report(drill):
    out = [_line("学校身份通道：哪些馆还能保证正常办理")]
    schools = {row["id"]: row for row in materials("schools")}
    for school_id, school in schools.items():
        for venue_id, venue in drill.world.venues.items():
            if school_id not in venue.trusted_schools:
                continue
            keys = venue.snapshot.get(school["entity"], {})
            usable = [label for fp, label in keys.items()
                      if not drill.world.is_key_stopped(label, school_id, drill.world.at)]
            state = "通道可用" if usable else "通道中断（无受认可键，须启用新资料）"
            out.append(f"- {school_id} @ {venue_id}: {state}；当前认可键={list(keys.values()) or '无'}")
    return "\n".join(out)


def login_report(drill):
    out = [_line("登录往返核验（签名/学校/接收方/请求关联/时间/主体范围）")]
    for attempt in drill.attempts:
        if attempt.accepted:
            result = attempt.result
            out.append(
                f"- 接受 {attempt.filename} @ {result.venue_id} 学校={result.school_id} "
                f"主体={result.subject} 键={result.key_label} 时刻={local_minutes_to_clock(result.moment)}")
            for check in result.checks:
                out.append(f"    ✓ {check}")
        else:
            out.append(f"- 拒绝 {attempt.filename}: {attempt.error}")
    return "\n".join(out)


def drafts_report(drill):
    out = [_line("预约草稿：停用后的保留、重新核验与场馆独立性")]
    for decision in drill.draft_decisions:
        out.append(
            f"- 草稿 {decision.draft_id} @ {decision.venue_id} "
            f"学校={decision.school_id} 主体={decision.subject} -> {decision.status}")
        out.append(f"    {decision.reason}")
    return "\n".join(out)


def venue_login_view(drill):
    """场馆登录视图：本人可用入口与须重新核验的原因。"""
    out = [_line("场馆登录视图（给本人看的入口说明）")]
    decisions = {(d.venue_id, d.school_id, d.subject): d for d in drill.draft_decisions}
    for attempt in drill.attempts:
        if not attempt.accepted:
            out.append(f"- 入口 {attempt.filename}: 当前不可用 —— {attempt.error}")
            continue
        result = attempt.result
        out.append(
            f"- 入口 {attempt.filename}: 可用；学校 {result.school_id} 主体 {result.subject} "
            f"经 {result.key_label} 核验，可在 {result.venue_id} 办理本人草稿")
    for (venue_id, school_id, subject), decision in sorted(decisions.items()):
        if decision.status == "requires_recheck":
            out.append(
                f"- 提示 {decision.draft_id}（{venue_id}/{subject}）: 草稿仍保留给本人，"
                "旧会话引用已随紧急停用失效，请用仍受认可的学校身份重新登录后提交；"
                "其他场馆的放行不改变本馆要求。")
    return "\n".join(out)


def full_report():
    drill = build_drill()
    return "\n".join([
        metadata_report(drill),
        venue_report(drill),
        channels_report(drill),
        login_report(drill),
        drafts_report(drill),
        venue_login_view(drill),
    ])
