"""元数据包核验：发行签章、登记范围、全量/补遗与序号。

规则（演练约定）：
- 包必须有明确 ID、完整且签名覆盖元数据根节点；
- 发行渠道的签章凭据以 wire/publishers.json 的登记为准，包内 KeyInfo 不能自行建立信任；
- 登记规则同时限定该渠道可为哪些 entityID 发资料，范围外的实体即使签名真实也不建立信任；
- 全量包（full）是发布者的全量替代；补遗（patch）只增改、不删除；
- 新旧资料由发行渠道的序号与有效期区分。
"""
from dataclasses import dataclass, field

from signxml import XMLVerifier

from .wire import (
    NS,
    cert_fingerprint,
    cert_label,
    embedded_cert,
    load_cert_file,
    load_fingerprint_labels,
    load_publishers,
    parse_utc,
    parse_xml,
    utc_to_local_minutes,
)

# 演练当前时刻（UTC）：营业分钟 640 对应 2026-11-27T02:40Z
DRILL_NOW_UTC = parse_utc("2026-11-27T02:40:00Z")


class MetadataError(ValueError):
    """元数据结构不满足演练支持的 SAML 子集。"""


@dataclass
class EntityEntry:
    entity: str
    key_labels: list[str] = field(default_factory=list)
    key_fingerprints: list[str] = field(default_factory=list)


@dataclass
class MetadataPackage:
    filename: str
    channel: str
    serial: int
    kind: str
    valid_until_utc: str
    valid_until_minutes: int
    signing_cert_label: str | None
    signature_ok: bool
    channel_registered: bool
    expired: bool = False
    # 登记允许、可为本渠道学校建立信任的实体
    entities: dict[str, EntityEntry] = field(default_factory=dict)
    # 签名真实但不在该渠道登记范围内的实体（只证明来处，不建立信任）
    out_of_scope: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def key(self):
        return (self.channel, self.serial)

    @property
    def trusted(self):
        return self.channel_registered and self.signature_ok and not self.expired


def _verify_envelope(root):
    if root.tag != f"{{{NS['md']}}}EntitiesDescriptor":
        raise MetadataError("根节点必须是 md:EntitiesDescriptor")
    if not root.get("ID"):
        raise MetadataError("元数据根节点缺少明确 ID")
    publication = root.find("md:Extensions/ext:Publication", NS)
    if publication is None:
        raise MetadataError("缺少 ext:Publication 序号与类型")
    kind = publication.get("kind")
    if kind not in ("full", "patch"):
        raise MetadataError(f"不支持的发布类型: {kind!r}")
    try:
        serial = int(publication.get("serial"))
    except (TypeError, ValueError):
        raise MetadataError("发行序号必须是整数")
    valid_until = root.get("validUntil")
    if not valid_until:
        raise MetadataError("缺少 validUntil 有效期")
    parse_utc(valid_until)  # 格式校验
    return root.get("Name"), serial, kind, valid_until


def parse_package(filename, publishers=None, labels=None):
    """解析并核验一个元数据包，结论落在 signature_ok / trusted 上。

    labels 为“指纹 -> 简称”的反向索引。
    """
    publishers = publishers or load_publishers()
    labels = labels or load_fingerprint_labels()
    root = parse_xml(filename)
    channel, serial, kind, valid_until = _verify_envelope(root)

    signing_label = None
    signature_ok = False
    expired = DRILL_NOW_UTC >= parse_utc(valid_until)
    registered = channel in publishers
    if registered:
        channel_cert = load_cert_file(publishers[channel]["certificate"])
        signing_label = cert_label(channel_cert, labels)
        if not (channel_cert.not_valid_before_utc <= DRILL_NOW_UTC
                < channel_cert.not_valid_after_utc):
            expired = True
        try:
            XMLVerifier().verify(root, x509_cert=channel_cert, validate_schema=False)
            signature_ok = True
        except Exception:
            signature_ok = False

    entries = {}
    out_of_scope = []
    allowed = set(publishers[channel]["entities"]) if registered else set()
    for descriptor in root.findall("md:EntityDescriptor", NS):
        entity_id = descriptor.get("entityID")
        key_labels, fingerprints = [], []
        for key_info in descriptor.iter(f"{{{NS['ds']}}}X509Certificate"):
            key_cert = embedded_cert(key_info)
            fingerprint = cert_fingerprint(key_cert)
            fingerprints.append(fingerprint)
            key_labels.append(cert_label(key_cert, labels) or fingerprint[:16])
        entry = EntityEntry(entity_id, key_labels=key_labels, key_fingerprints=fingerprints)
        if entity_id in allowed:
            entries[entity_id] = entry
        else:
            out_of_scope.append(entity_id)

    notes = []
    if not registered:
        notes.append(f"渠道 {channel} 未登记，整包不建立信任")
    elif not signature_ok:
        notes.append("发行签章核验失败，整包不建立信任")
    if expired:
        notes.append("资料或发行凭据已过有效期，不建立信任")
    if out_of_scope:
        notes.append("范围外实体不建立信任: " + ", ".join(out_of_scope))

    return MetadataPackage(
        filename=filename,
        channel=channel,
        serial=serial,
        kind=kind,
        valid_until_utc=valid_until,
        valid_until_minutes=utc_to_local_minutes(valid_until),
        signing_cert_label=signing_label,
        signature_ok=signature_ok,
        channel_registered=registered,
        expired=expired,
        entities=entries,
        out_of_scope=out_of_scope,
        notes=notes,
    )
