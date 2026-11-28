"""联邦元数据规则测试：签章信任、登记范围、全量/补遗、序号演进。"""
import unittest

from federation.engine import build_drill
from federation.metadata import MetadataError, parse_package
from federation.wire import load_fingerprint_labels, load_publishers


class MetadataPackageTests(unittest.TestCase):
    def setUp(self):
        self.labels = load_fingerprint_labels()
        self.publishers = load_publishers()

    def package(self, name):
        return parse_package(name, self.publishers, self.labels)

    def test_registered_packages_verify_with_channel_certificates(self):
        for name in ("metadata-12.xml", "metadata-17.xml", "metadata-18.xml",
                     "metadata-19.xml"):
            with self.subTest(name=name):
                package = self.package(name)
                self.assertTrue(package.signature_ok)
                self.assertTrue(package.trusted)

    def test_package_signed_by_unregistered_channel_cannot_bootstrap_trust(self):
        package = self.package("metadata-20.xml")
        self.assertFalse(package.channel_registered)
        self.assertFalse(package.trusted)
        # 即使包内自称携带新签章凭据，已发布元数据也不能给自己增加信任权
        self.assertIn("registry-a-next", " ".join(package.notes))
        self.assertEqual(package.entities, {})

    def test_out_of_scope_entity_does_not_create_trust(self):
        # registry-a 只能为 east/west 两校发资料；patch 里夹带 other-school
        package = self.package("metadata-19.xml")
        self.assertEqual(package.kind, "patch")
        self.assertIn("https://other-school.example.invalid/idp", package.out_of_scope)
        self.assertNotIn("https://other-school.example.invalid/idp", package.entities)

    def test_full_vs_patch_publication_markers(self):
        self.assertEqual(self.package("metadata-18.xml").kind, "full")
        self.assertEqual(self.package("metadata-19.xml").kind, "patch")

    def test_envelope_requires_root_id_and_publication(self):
        from lxml import etree

        from federation.metadata import _verify_envelope
        from federation.wire import wire_bytes

        root = etree.fromstring(wire_bytes("metadata-18.xml"))
        root.attrib.pop("ID")
        with self.assertRaises(MetadataError):
            _verify_envelope(root)

    def test_serials_and_validity_distinguish_revisions(self):
        serials = {self.package(name).serial
                   for name in ("metadata-17.xml", "metadata-18.xml",
                                "metadata-19.xml", "metadata-20.xml")}
        self.assertEqual(serials, {17, 18, 19, 20})

    def test_expired_package_cannot_build_trust(self):
        from federation import metadata as metadata_module

        original = metadata_module.DRILL_NOW_UTC
        try:
            # 所有样本 validUntil 均为 2026-11-28T00:00Z，跳到其后即过期
            metadata_module.DRILL_NOW_UTC = metadata_module.parse_utc(
                "2026-11-28T01:00:00Z")
            package = metadata_module.parse_package(
                "metadata-18.xml", self.publishers, self.labels)
            self.assertTrue(package.signature_ok)
            self.assertTrue(package.expired)
            self.assertFalse(package.trusted)
        finally:
            metadata_module.DRILL_NOW_UTC = original


class VenueStateTests(unittest.TestCase):
    def setUp(self):
        self.drill = build_drill()
        self.world = self.drill.world

    def test_received_is_not_activation(self):
        west = self.world.venues["west"]
        serial18 = next(r for r in west.inbox if r.serial == 18)
        self.assertIsNotNone(serial18.received_at)
        self.assertIsNone(serial18.activated_at)
        self.assertEqual(west.active_serial["registry-a"], 17)

    def test_activation_selects_certificates_per_venue(self):
        east = self.world.venues["east"]
        self.assertEqual(east.active_serial["registry-a"], 18)
        self.assertEqual(
            east.snapshot["https://east-school.example.invalid/idp"],
            {self._fp("school-new"): "school-new"})
        west = self.world.venues["west"]
        # 西馆仍停在 17 版，SC-E 用的还是旧键视角
        self.assertEqual(west.active_serial["registry-a"], 17)

    def test_emergency_stop_blocks_reactivation_of_old_key(self):
        west = self.world.venues["west"]
        # D-6 在 622 再次 active 17，但 stop 在 620 已生效，旧键不能被带回
        sc_e = "https://east-school.example.invalid/idp"
        self.assertEqual(west.snapshot[sc_e], {})
        record17 = next(r for r in west.inbox if r.serial == 17)
        self.assertTrue(any("school-old" in item for item in record17.blocked))

    def test_full_replacement_removes_entities_but_patch_does_not(self):
        # 直接用状态机的合并逻辑验证：full 删除消失实体，patch 不删除
        from federation.metadata import EntityEntry, MetadataPackage
        from federation.venues import VenueState

        schools = self.world.schools
        venue = VenueState("t", "https://t/sp", "https://t/acs", ["SC-E", "SC-W"],
                           "teacher", schools)
        full17 = self.drill.packages["metadata-17.xml"]
        venue._apply_package(full17, 600, [])
        self.assertIn("https://east-school.example.invalid/idp", venue.snapshot)
        self.assertIn("https://west-school.example.invalid/idp", venue.snapshot)

        # 构造只含东校的全量替代：西校必须消失
        full_only_east = MetadataPackage(
            "synthetic.xml", "registry-a", 99, "full",
            full17.valid_until_utc, full17.valid_until_minutes,
            "registry-a", True, True,
            entities={"https://east-school.example.invalid/idp":
                      EntityEntry("https://east-school.example.invalid/idp",
                                  ["school-new"], [self._fp("school-new")])})
        venue._apply_package(full_only_east, 610, [])
        self.assertIn("https://east-school.example.invalid/idp", venue.snapshot)
        self.assertNotIn("https://west-school.example.invalid/idp", venue.snapshot)

        # 补遗不删除：再加一个只含西校的 patch，东校仍保留
        patch_west = MetadataPackage(
            "synthetic-patch.xml", "registry-a", 100, "patch",
            full17.valid_until_utc, full17.valid_until_minutes,
            "registry-a", True, True,
            entities={"https://west-school.example.invalid/idp":
                      EntityEntry("https://west-school.example.invalid/idp",
                                  ["school-old"], [self._fp("school-old")])})
        venue._apply_package(patch_west, 612, [])
        self.assertIn("https://east-school.example.invalid/idp", venue.snapshot)
        self.assertIn("https://west-school.example.invalid/idp", venue.snapshot)

    def test_untrusted_package_is_never_activated(self):
        for venue in self.world.venues.values():
            record20 = next(r for r in venue.inbox if r.serial == 20)
            self.assertFalse(record20.trusted)
            self.assertIsNone(record20.activated_at)

    def test_downloaded_but_inactive_material_cannot_restore_stopped_key(self):
        from federation.venues import VenueState, stops_active_at

        west = self.world.venues["west"]
        serial18 = next(r for r in west.inbox if r.serial == 18)
        # 序号 18 已下载（received）但从未 active
        self.assertIsNotNone(serial18.received_at)
        self.assertIsNone(serial18.activated_at)
        sc_e = "https://east-school.example.invalid/idp"
        # 西馆当前生效视角下 SC-E 没有任何受认可键，下载动作本身未恢复旧键
        self.assertEqual(west.snapshot[sc_e], {})

        # 在独立实例上复现 D-6：停用后重新应用含旧键的 17 全量包，旧键必须被剥离
        probe = VenueState("probe", west.entity, west.callback, west.trusted_schools,
                           west.scope, self.world.schools)
        probe.ingest(self.drill.packages["metadata-17.xml"])
        probe._apply_package(self.drill.packages["metadata-17.xml"], 600, [])
        self.assertIn(self._fp("school-old"), probe.snapshot[sc_e])
        blocked = probe._apply_package(
            self.drill.packages["metadata-17.xml"], 622,
            stops_active_at(self.world.stops, 622))
        self.assertIn("school-old", blocked)
        self.assertEqual(probe.snapshot[sc_e], {})
        # 主实例状态未被测试污染
        self.assertEqual(west.snapshot[sc_e], {})

    def _fp(self, label):
        return next(fp for fp, name in load_fingerprint_labels().items() if name == label)


if __name__ == "__main__":
    unittest.main()
