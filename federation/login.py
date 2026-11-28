"""SAML Response 登录往返核验（演练支持的受限子集）。

必须实际核验：签名、学校（发行者）、场馆接收方（Destination/Recipient/Audience）、
请求关联（InResponseTo 与 SubjectConfirmationData）、有效时间与主体范围（scope）。
签名覆盖整个 Response，单断言，RSA-SHA256 + 排他规范化。
"""
from dataclasses import dataclass, field

from signxml import XMLVerifier

from .venues import World
from .wire import (NS, cert_fingerprint, embedded_cert,
                   parse_utc, parse_xml, utc_to_local_minutes)


class LoginError(ValueError):
    """登录声明不被接受。"""


@dataclass
class LoginResult:
    accepted: bool
    response_name: str
    venue_id: str
    school_id: str
    subject: str
    scope: str
    key_label: str
    moment: int
    request_id: str
    reason: str = ""
    checks: list[str] = field(default_factory=list)


def _text(parent, path):
    node = parent.find(path, NS)
    return None if node is None else node.text


def parse_response(data):
    root = parse_xml(data)
    if root.tag != f"{{{NS['samlp']}}}Response":
        raise LoginError("根节点必须是 samlp:Response")
    assertion = root.find("saml:Assertion", NS)
    if assertion is None:
        raise LoginError("缺少单断言")
    signature = root.find("ds:Signature", NS)
    if signature is None:
        raise LoginError("Response 缺少覆盖整个响应的签名")
    key_info = signature.find("ds:KeyInfo/ds:X509Data/ds:X509Certificate", NS)
    if key_info is None:
        raise LoginError("签名 KeyInfo 缺少 X509 证书")
    signing_cert = embedded_cert(key_info)

    issuer = _text(root, "saml:Issuer")
    assertion_issuer = _text(assertion, "saml:Issuer")
    if issuer != assertion_issuer:
        raise LoginError("Response 与 Assertion 的 Issuer 不一致")

    subject = assertion.find("saml:Subject", NS)
    confirmation = subject.find(
        "saml:SubjectConfirmation[@Method='urn:oasis:names:tc:SAML:2.0:cm:bearer']", NS)
    confirmation_data = confirmation.find("saml:SubjectConfirmationData", NS)
    audience = _text(assertion, "saml:Conditions/saml:AudienceRestriction/saml:Audience")
    scope_node = assertion.find(
        "saml:AttributeStatement/saml:Attribute[@Name='scope']/saml:AttributeValue", NS)

    return {
        "root": root,
        "assertion": assertion,
        "signing_cert": signing_cert,
        "fingerprint": cert_fingerprint(signing_cert),
        "issuer": issuer,
        "destination": root.get("Destination"),
        "in_response_to": root.get("InResponseTo"),
        "issue_instant": root.get("IssueInstant"),
        "subject": _text(assertion, "saml:Subject/saml:NameID"),
        "confirmation_recipient": confirmation_data.get("Recipient"),
        "confirmation_request": confirmation_data.get("InResponseTo"),
        "not_on_or_after": confirmation_data.get("NotOnOrAfter"),
        "not_before": assertion.find("saml:Conditions", NS).get("NotBefore"),
        "conditions_expiry": assertion.find("saml:Conditions", NS).get("NotOnOrAfter"),
        "audience": audience,
        "scope": None if scope_node is None else scope_node.text,
    }


def verify_response(data, request_record, venue_state, world: World, labels):
    """核验一个通过表单 SAMLResponse 到达场馆的登录声明。"""
    info = parse_response(data)
    moment = utc_to_local_minutes(info["issue_instant"])
    checks = []

    school = world.school_by_entity(info["issuer"])
    if school is None:
        raise LoginError(f"发行学校未登记: {info['issuer']}")
    checks.append(f"学校登记通过: {school['id']}")
    if school["id"] not in venue_state.trusted_schools:
        raise LoginError(f"场馆 {venue_state.venue_id} 不信任学校 {school['id']}")
    checks.append("场馆接受该学校")

    # 1. 签名：必须用声明发出时刻场馆实际生效的键验签，包内 KeyInfo 不自带信任
    key_label = labels.get(info["fingerprint"], info["fingerprint"][:16])
    snapshot_at_login, active_serial = venue_state.state_at(
        moment, world.stops_at)
    accepted_keys = snapshot_at_login.get(info["issuer"], {})
    if info["fingerprint"] not in accepted_keys:
        raise LoginError(
            f"签名键 {key_label} 不在场馆 {venue_state.venue_id} "
            f"于 {moment} 时刻生效的配置中（生效序号 {active_serial}）")
    try:
        XMLVerifier().verify(info["root"], x509_cert=info["signing_cert"],
                             validate_schema=False)
    except Exception:
        raise LoginError("XML 签名核验失败")
    cert = info["signing_cert"]
    issue_moment = parse_utc(info["issue_instant"])
    if not (cert.not_valid_before_utc <= issue_moment < cert.not_valid_after_utc):
        raise LoginError(f"签名证书 {key_label} 在声明发出时刻不在有效期内")
    checks.append(f"签名核验通过（{key_label}，为该时刻生效配置选中的键）")

    # 2. 紧急停用：立即生效，旧资料不能把键带回
    if world.is_key_stopped(key_label, school["id"], moment):
        raise LoginError(f"键 {key_label} 已对学校 {school['id']} 紧急停用")
    checks.append("未命中紧急停用")

    # 3. 兼容期：旧键只有存在明确许可且仍处有效期时才可用于新登录
    if world.has_overlap_permission(key_label, school["id"], moment):
        checks.append("处于登记的 plan_overlap 兼容许可窗口内")

    # 4. 场馆接收方
    if info["destination"] != venue_state.callback:
        raise LoginError("Destination 不是本场馆 ACS")
    if info["confirmation_recipient"] != venue_state.callback:
        raise LoginError("SubjectConfirmation Recipient 不是本场馆 ACS")
    if info["audience"] != venue_state.entity:
        raise LoginError("Audience 不是本场馆实体")
    checks.append("接收方（Destination/Recipient/Audience）一致")

    # 5. 请求关联
    if request_record["ID"] != info["in_response_to"]:
        raise LoginError("InResponseTo 与场馆请求不关联")
    if request_record["ID"] != info["confirmation_request"]:
        raise LoginError("SubjectConfirmationData 与场馆请求不关联")
    if request_record["issuer"] != venue_state.entity:
        raise LoginError("请求记录不属于本场馆")
    checks.append("请求关联通过")

    # 6. 有效时间：窗口含起点、不含到期点
    if not (utc_to_local_minutes(info["not_before"]) <= moment
            < utc_to_local_minutes(info["not_on_or_after"])):
        raise LoginError("断言有效时间窗口不含当前时刻")
    if utc_to_local_minutes(info["conditions_expiry"]) <= moment:
        raise LoginError("Conditions 已到期")
    checks.append("有效时间通过")

    # 7. 主体范围
    if info["scope"] != venue_state.scope:
        raise LoginError(f"主体范围 {info['scope']!r} 不被场馆接受（需 {venue_state.scope!r}）")
    if info["scope"] != school["allowed_scope"]:
        raise LoginError("主体范围超出学校登记的 allowed_scope")
    checks.append(f"主体范围通过（{info['scope']}）")

    return LoginResult(
        accepted=True,
        response_name="",
        venue_id=venue_state.venue_id,
        school_id=school["id"],
        subject=info["subject"],
        scope=info["scope"],
        key_label=key_label,
        moment=moment,
        request_id=request_record["ID"],
        checks=checks,
    )
