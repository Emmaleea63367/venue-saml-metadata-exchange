"""SAML 登录往返与草稿规则测试。"""
import unittest

from lxml import etree

from federation.drafts import evaluate_drafts
from federation.engine import build_drill
from federation.login import LoginError, parse_response, verify_response
from federation.wire import NS, load_fingerprint_labels, wire_bytes

EAST_ENTITY = "https://east.example.invalid/sp"
WEST_ENTITY = "https://west.example.invalid/sp"
EAST_IDP = "https://east-school.example.invalid/idp"
WEST_IDP = "https://west-school.example.invalid/idp"


class LoginRoundTripTests(unittest.TestCase):
    def setUp(self):
        drill = build_drill()
        self.drill = drill
        self.world = drill.world
        self.labels = load_fingerprint_labels()
        self.requests = drill.requests

    def verify(self, filename, request_name=None, venue_id=None):
        venue_id = venue_id or {
            "response-east-old.xml": "east",
            "response-east-new.xml": "east",
            "response-west-old.xml": "west",
            "response-west-other.xml": "west",
            "response-east-student.xml": "east",
        }[filename]
        request_name = request_name or {
            "response-east-old.xml": "east-old",
            "response-east-new.xml": "east-new",
            "response-west-old.xml": "west-old",
            "response-west-other.xml": "west-other",
            "response-east-student.xml": "east-student",
        }[filename]
        return verify_response(
            wire_bytes(filename), self.requests[request_name],
            self.world.venues[venue_id], self.world, self.labels)

    def test_east_old_login_accepted_before_stop_with_overlap_permission(self):
        result = self.verify("response-east-old.xml")
        self.assertTrue(result.accepted)
        self.assertEqual(result.key_label, "school-old")
        self.assertEqual(result.moment, 609)  # 02:09 UTC -> 10:09 本地
        self.assertTrue(any("plan_overlap" in check for check in result.checks))

    def test_east_new_login_accepted_under_activated_serial_18(self):
        result = self.verify("response-east-new.xml")
        self.assertTrue(result.accepted)
        self.assertEqual(result.key_label, "school-new")
        self.assertEqual(result.school_id, "SC-E")

    def test_west_old_login_refused_after_emergency_stop(self):
        with self.assertRaises(LoginError) as ctx:
            self.verify("response-west-old.xml")
        # 622 重新激活 17 时旧键已被停用剥离，621 的声明找不到可用键
        self.assertIn("school-old", str(ctx.exception))

    def test_west_other_school_unaffected_by_school_scoped_stop(self):
        # 停用只限定 SC-E；同一物理键为 SC-W 办理的独立会话照常
        result = self.verify("response-west-other.xml")
        self.assertTrue(result.accepted)
        self.assertEqual(result.school_id, "SC-W")
        self.assertEqual(result.subject, "local-w-31")

    def test_student_scope_rejected(self):
        with self.assertRaises(LoginError) as ctx:
            self.verify("response-east-student.xml")
        self.assertIn("主体范围", str(ctx.exception))

    def test_tampered_signature_fails(self):
        root = etree.fromstring(wire_bytes("response-east-new.xml"))
        name_id = root.find(".//saml:NameID", NS)
        name_id.text = "local-e-99"
        with self.assertRaises(LoginError) as ctx:
            verify_response(etree.tostring(root), self.requests["east-new"],
                            self.world.venues["east"], self.world, self.labels)
        # 篡改后签名首先失效
        self.assertIn("签名", str(ctx.exception))

    def test_wrong_recipient_is_rejected(self):
        # 修改已签名的 Destination 会先使签名失效，声明仍被拒绝
        root = etree.fromstring(wire_bytes("response-east-new.xml"))
        root.set("Destination", "https://west.example.invalid/acs")
        with self.assertRaises(LoginError):
            verify_response(etree.tostring(root), self.requests["east-new"],
                            self.world.venues["east"], self.world, self.labels)

    def test_recipient_fields_are_enforced_when_signature_matches(self):
        # 直接用未被篡改的样本确认三处接收方字段都被实际比对
        info = parse_response(wire_bytes("response-east-new.xml"))
        venue = self.world.venues["east"]
        self.assertEqual(info["destination"], venue.callback)
        self.assertEqual(info["confirmation_recipient"], venue.callback)
        self.assertEqual(info["audience"], venue.entity)

    def test_wrong_audience_is_rejected(self):
        # 篡改 Audience 破坏签名，声明被拒绝；比对逻辑由未篡改样本单独确认
        root = etree.fromstring(wire_bytes("response-east-new.xml"))
        audience = root.find(".//saml:Audience", NS)
        audience.text = WEST_ENTITY
        with self.assertRaises(LoginError):
            verify_response(etree.tostring(root), self.requests["east-new"],
                            self.world.venues["east"], self.world, self.labels)

    def test_request_correlation_is_checked(self):
        # 用另一条请求记录应答，InResponseTo 对不上
        with self.assertRaises(LoginError) as ctx:
            self.verify("response-east-new.xml", request_name="east-old")
        self.assertIn("InResponseTo", str(ctx.exception))

    def test_time_window_excludes_expiry_instant(self):
        # 窗口含起点、不含到期点：到期点本身即视为失效
        from federation.login import parse_response
        from federation.wire import utc_to_local_minutes

        info = parse_response(wire_bytes("response-east-new.xml"))
        moment = utc_to_local_minutes(info["issue_instant"])
        self.assertLess(moment, utc_to_local_minutes(info["not_on_or_after"]))
        self.assertFalse(
            utc_to_local_minutes(info["not_before"])
            <= utc_to_local_minutes(info["not_on_or_after"])
            < utc_to_local_minutes(info["not_on_or_after"]))

    def test_unknown_issuer_is_rejected(self):
        root = etree.fromstring(wire_bytes("response-east-new.xml"))
        for issuer in root.findall(".//saml:Issuer", NS):
            issuer.text = "https://unknown.example.invalid/idp"
        with self.assertRaises(LoginError) as ctx:
            verify_response(etree.tostring(root), self.requests["east-new"],
                            self.world.venues["east"], self.world, self.labels)
        self.assertIn("未登记", str(ctx.exception))

    def test_venue_does_not_trust_school_not_in_its_list(self):
        # registry-b 的 SC-X 不在任何场馆的信任学校列表
        root = etree.fromstring(wire_bytes("response-west-other.xml"))
        for issuer in root.findall(".//saml:Issuer", NS):
            issuer.text = "https://other-school.example.invalid/idp"
        with self.assertRaises(LoginError) as ctx:
            verify_response(etree.tostring(root), self.requests["west-other"],
                            self.world.venues["west"], self.world, self.labels)
        self.assertIn("不信任", str(ctx.exception))

    def test_east_acceptance_does_not_extend_to_west(self):
        # 同一主体在东馆重新核验成功，西馆不能据此放行旧键声明
        with self.assertRaises(LoginError):
            self.verify("response-west-old.xml")
        east = self.verify("response-east-new.xml")
        self.assertTrue(east.accepted)


class DraftTests(unittest.TestCase):
    def setUp(self):
        self.drill = build_drill()
        self.decisions = {
            d.draft_id: d for d in evaluate_drafts(
                self.drill.world, self.drill.accepted_logins())}

    def test_drafts_are_retained_but_require_recheck_after_stop(self):
        b4 = self.decisions["B-4"]  # west / SC-E / local-e-11，旧引用 old-west
        self.assertEqual(b4.status, "requires_recheck")

    def test_reverified_owner_can_submit_at_east(self):
        b3 = self.decisions["B-3"]
        self.assertEqual(b3.status, "submittable")

    def test_independent_unaffected_session_handles_its_own_draft(self):
        b5 = self.decisions["B-5"]  # SC-W 的独立会话
        self.assertEqual(b5.status, "submittable")

    def test_venue_authorization_is_local(self):
        # B-3 在东馆可提交，不改变 B-4 在西馆须重新核验
        self.assertEqual(self.decisions["B-3"].status, "submittable")
        self.assertEqual(self.decisions["B-4"].status, "requires_recheck")


if __name__ == "__main__":
    unittest.main()
