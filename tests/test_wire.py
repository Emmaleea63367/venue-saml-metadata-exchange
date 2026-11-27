"""检查两种合成签名文件可由公开证书验证。"""
from pathlib import Path
import unittest

from signxml import XMLVerifier


WIRE = Path(__file__).resolve().parents[1] / "wire"


class WireTests(unittest.TestCase):
    def test_metadata_signature_and_assertion_signature(self):
        specimens = (("metadata-18.xml", "registry-a.crt"), ("response-east-new.xml", "school-new.crt"))
        for filename, cert in specimens:
            with self.subTest(filename=filename):
                signature = XMLVerifier().verify((WIRE / filename).read_bytes(),
                                                 x509_cert=(WIRE / cert).read_bytes(), validate_schema=False)
                self.assertIsNotNone(signature.signed_xml)
