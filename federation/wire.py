"""读取本地合成资料、证书标签与时间换算。

资料时间分两套：
- materials/*.json 的分钟数：当地营业日零点起算的分钟（含起点、不含到期点）；
- XML 的 UTC 时间：演练时钟比 UTC 快八小时。
"""
import base64
import json
from datetime import datetime, timezone
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes
from lxml import etree

ROOT = Path(__file__).resolve().parents[1]
MATERIALS = ROOT / "materials"
WIRE = ROOT / "wire"

# 演练时钟（本地）= UTC + 8 小时
LOCAL_OFFSET_MINUTES = 8 * 60

NS = {
    "md": "urn:oasis:names:tc:SAML:2.0:metadata",
    "ext": "urn:venue:registry",
    "ds": "http://www.w3.org/2000/09/xmldsig#",
    "saml": "urn:oasis:names:tc:SAML:2.0:assertion",
    "samlp": "urn:oasis:names:tc:SAML:2.0:protocol",
}


def load_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def materials(name):
    return load_json(MATERIALS / f"{name}.json")


def wire_bytes(name):
    return (WIRE / name).read_bytes()


def load_publishers():
    """登记渠道 -> 签章凭据文件名与可发布 entityID。"""
    return {row["channel"]: row for row in load_json(WIRE / "publishers.json")}


def load_cert_labels():
    """证书简称 -> SHA-256 指纹（十六进制）。"""
    return load_json(WIRE / "certificate_labels.json")


def load_fingerprint_labels():
    """SHA-256 指纹（十六进制） -> 证书简称。"""
    return {fp: label for label, fp in load_cert_labels().items()}


def label_for_fingerprint(fingerprint_hex, labels=None):
    inverse = load_fingerprint_labels() if labels is None else labels
    return inverse.get(fingerprint_hex)


def cert_fingerprint(cert):
    return cert.fingerprint(hashes.SHA256()).hex()


def cert_label(cert, labels=None):
    return label_for_fingerprint(cert_fingerprint(cert), labels)


def load_cert_file(filename):
    return x509.load_pem_x509_certificate((WIRE / filename).read_bytes())


def embedded_cert(x509_certificate_element):
    der = base64.b64decode("".join(x509_certificate_element.text.split()))
    return x509.load_der_x509_certificate(der)


def parse_utc(value):
    return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def utc_to_local_minutes(value):
    """XML 的 UTC 时间 -> 营业分钟（本地零点起算）。"""
    moment = parse_utc(value) if isinstance(value, str) else value
    midnight_utc = datetime(moment.year, moment.month, moment.day, tzinfo=timezone.utc)
    elapsed = int((moment - midnight_utc).total_seconds() // 60)
    return elapsed + LOCAL_OFFSET_MINUTES


def local_minutes_to_clock(value):
    """营业分钟 -> 本地时钟字符串，便于值班视图展示。"""
    hour, minute = divmod(int(value), 60)
    return f"{hour:02d}:{minute:02d}"


def parse_xml(name_or_bytes):
    if isinstance(name_or_bytes, (bytes, bytearray)):
        return etree.fromstring(bytes(name_or_bytes))
    return etree.fromstring(wire_bytes(name_or_bytes))
