"""场馆独立演进的资料状态、紧急停用与兼容期许可。

每个场馆独立接收并启用资料：
- received 只说明拿到了资料，active 才表示按该配置核验登录；
- 全量包按发布者全量替代快照，补遗只增改、不删除；
- 未通过登记/签章核验的包不能激活，也不能把已停用的键带回；
- stop 通知立即生效，可限定某学校或整张键（school 为空字符串即整键停用）；
- plan_overlap 是对旧键的明确兼容许可，旧键还须仍处有效期；
- 紧急停用前的登录按声明发出时刻已生效的配置核验，不被事后状态追溯否定。
"""
from bisect import bisect_right
from dataclasses import dataclass, field

from .metadata import MetadataPackage
from .wire import materials


@dataclass
class InboxRecord:
    channel: str
    serial: int
    filename: str
    trusted: bool
    received_at: int | None = None
    activated_at: int | None = None
    blocked: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


@dataclass
class Stop:
    key_label: str
    school_id: str  # 空字符串表示整张键停用
    from_time: int
    notice_id: str


@dataclass
class Overlap:
    key_label: str
    school_id: str
    until: int
    notice_id: str


def is_stopped(stops, key_label, school_id):
    return any(s.key_label == key_label and s.school_id in ("", school_id) for s in stops)


class VenueState:
    def __init__(self, venue_id, entity, callback, trusted_schools, scope, schools_index):
        self.venue_id = venue_id
        self.entity = entity
        self.callback = callback
        self.trusted_schools = list(trusted_schools)
        self.scope = scope
        self.schools_index = schools_index
        # (渠道, 序号) -> 已核验包
        self.packages: dict[tuple[str, int], MetadataPackage] = {}
        self.inbox: list[InboxRecord] = []
        # 渠道 -> 当前生效序号
        self.active_serial: dict[str, int] = {}
        # entityID -> {指纹: 简称}
        self.snapshot: dict[str, dict[str, str]] = {}
        # 激活历史：(时刻, 渠道, 序号)，供按时刻回放
        self.activation_log: list[tuple[int, str, int]] = []
        self.events: list[dict] = []

    def ingest(self, package: MetadataPackage):
        """登记一个已核验包；不可信包只入收件箱，绝不进入配置。"""
        self.packages[package.key] = package
        record = next((r for r in self.inbox
                       if r.channel == package.channel and r.serial == package.serial), None)
        if record is None:
            record = InboxRecord(
                package.channel, package.serial, package.filename, package.trusted)
            self.inbox.append(record)
        record.trusted = package.trusted
        record.notes = list(package.notes)
        return record

    def apply_deployment(self, channel, serial, at, action, stops_at):
        """按场馆上报的部署记录推进状态。stops_at(moment) 给出该时刻已生效停用。"""
        package = self.packages.get((channel, serial))
        record = next((r for r in self.inbox
                       if r.channel == channel and r.serial == serial), None)
        if action == "received":
            if record is not None:
                record.received_at = at
            self.events.append({"at": at, "action": "received", "serial": serial})
            return
        if action != "active":
            raise ValueError(f"未知部署动作: {action}")
        if record is not None:
            record.activated_at = at

        if package is None or not package.trusted:
            if record is not None:
                record.blocked.append(f"{at}: 包未通过登记/签章核验，拒绝激活")
            self.events.append({"at": at, "action": "activate-rejected", "serial": serial})
            return

        blocked_keys = self._apply_package(package, at, stops_at(at))
        if blocked_keys:
            record.blocked.extend(
                f"{at}: 键 {label} 在停用范围内，不随激活恢复"
                for label in sorted(blocked_keys))
        self.active_serial[channel] = serial
        self.activation_log.append((at, channel, serial))
        self.events.append({"at": at, "action": "active", "serial": serial})

    def _apply_package(self, package, at, stops):
        blocked = set()
        if package.kind == "full":
            next_snapshot = {
                entity: dict(keys) for entity, keys in self.snapshot.items()
                if entity in package.entities
            }
            for entity, entry in package.entities.items():
                next_snapshot[entity] = dict(zip(entry.key_fingerprints, entry.key_labels))
        else:
            next_snapshot = {entity: dict(keys) for entity, keys in self.snapshot.items()}
            for entity, entry in package.entities.items():
                next_snapshot.setdefault(entity, {}).update(
                    dict(zip(entry.key_fingerprints, entry.key_labels)))
        # 紧急停用优先：已停用的键不能被任何下载/激活重新带回
        for entity, keys in list(next_snapshot.items()):
            school_id = self._school_of_entity(entity)
            for fingerprint, label in list(keys.items()):
                if is_stopped(stops, label, school_id):
                    blocked.add(label)
                    del keys[fingerprint]
        self.snapshot = next_snapshot
        return blocked

    def _school_of_entity(self, entity):
        school = next((row for row in self.schools_index.values()
                       if row["entity"] == entity), None)
        return "" if school is None else school["id"]

    # ---- 按时刻回放：登录声明按其发出时刻已生效的配置核验 ----

    def state_at(self, moment, stops_at):
        """重放到 moment（含）为止的激活记录，返回当时快照与生效序号。"""
        snapshot: dict[str, dict[str, str]] = {}
        active_serial: dict[str, int] = {}
        cutoff = bisect_right(self.activation_log, (moment, chr(0x10FFFF), 10**9))
        for at, channel, serial in self.activation_log[:cutoff]:
            package = self.packages[(channel, serial)]
            if package.kind == "full":
                snapshot = {entity: dict(keys) for entity, keys in snapshot.items()
                            if entity in package.entities}
                for entity, entry in package.entities.items():
                    snapshot[entity] = dict(zip(entry.key_fingerprints, entry.key_labels))
            else:
                for entity, entry in package.entities.items():
                    snapshot.setdefault(entity, {}).update(
                        dict(zip(entry.key_fingerprints, entry.key_labels)))
            for entity, keys in list(snapshot.items()):
                school_id = self._school_of_entity(entity)
                for fingerprint, label in list(keys.items()):
                    if is_stopped(stops_at(at), label, school_id):
                        del keys[fingerprint]
            active_serial[channel] = serial
        # 时刻本身已生效的停用同样作用于当时快照
        for entity, keys in list(snapshot.items()):
            school_id = self._school_of_entity(entity)
            for fingerprint, label in list(keys.items()):
                if is_stopped(stops_at(moment), label, school_id):
                    del keys[fingerprint]
        return snapshot, active_serial


def load_stops_and_overlaps():
    stops, overlaps = [], []
    for row in materials("notices"):
        if row["kind"] == "stop":
            stops.append(Stop(row["key"], row["school"], row["from_time"], row["id"]))
        elif row["kind"] == "plan_overlap":
            overlaps.append(Overlap(row["key"], row["school"], row["from_time"], row["id"]))
    return stops, overlaps


def stops_active_at(stops, moment):
    return [s for s in stops if s.from_time <= moment]


def overlaps_active_at(overlaps, moment):
    # 兼容窗口含起点、不含到期点
    return [o for o in overlaps if moment < o.until]


def build_world(packages_by_filename, at=None):
    """根据资料与部署记录构造各场馆状态。"""
    schools = {row["id"]: row for row in materials("schools")}
    venues = [
        VenueState(row["id"], row["entity"], row["callback"], row["schools"], row["scope"],
                   schools)
        for row in materials("venues")
    ]
    stops, overlaps = load_stops_and_overlaps()

    for venue in venues:
        for package in packages_by_filename.values():
            venue.ingest(package)

    for row in sorted(materials("deployments"), key=lambda item: (item["at"], item["id"])):
        venue = next(v for v in venues if v.venue_id == row["venue"])
        venue.apply_deployment(
            row["channel"], row["serial"], row["at"], row["action"],
            lambda moment: stops_active_at(stops, moment))

    return World(schools, venues, stops, overlaps, packages_by_filename, at)


class World:
    def __init__(self, schools, venues, stops, overlaps, packages, at=None):
        self.schools = schools
        self.venues = {v.venue_id: v for v in venues}
        self.stops = stops
        self.overlaps = overlaps
        self.packages = packages
        self.at = at

    def stops_at(self, moment):
        return stops_active_at(self.stops, moment)

    def overlaps_at(self, moment):
        return overlaps_active_at(self.overlaps, moment)

    def school_by_entity(self, entity):
        return next((row for row in self.schools.values() if row["entity"] == entity), None)

    def is_key_stopped(self, key_label, school_id, moment):
        return is_stopped(self.stops_at(moment), key_label, school_id)

    def has_overlap_permission(self, key_label, school_id, moment):
        return any(o.key_label == key_label and o.school_id in ("", school_id)
                   for o in self.overlaps_at(moment))
