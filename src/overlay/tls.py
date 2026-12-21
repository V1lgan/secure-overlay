from __future__ import annotations

import datetime
import ipaddress
import os
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
import ssl


def _make_name(cn: str) -> x509.Name:
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])


def generate_ca(ca_cert_path, ca_key_path):
    key = ec.generate_private_key(ec.SECP256R1())
    name = _make_name("overlay-ca")
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(minutes=1))
        .not_valid_after(now + datetime.timedelta(days=3650))
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )
    Path(ca_cert_path).parent.mkdir(parents=True, exist_ok=True)
    Path(ca_cert_path).write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    Path(ca_key_path).write_bytes(
        key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        )
    )
    os.chmod(ca_key_path, 0o600)
    return cert, key


def load_ca(ca_cert_path, ca_key_path):
    cert = x509.load_pem_x509_certificate(Path(ca_cert_path).read_bytes())
    key = serialization.load_pem_private_key(Path(ca_key_path).read_bytes(), password=None)
    return cert, key


def generate_node_cert(node_id: bytes, ca_cert, ca_key, cert_path, key_path):
    key = ec.generate_private_key(ec.SECP256R1())
    name = _make_name(node_id.hex())
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(ca_cert.subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(minutes=1))
        .not_valid_after(now + datetime.timedelta(days=365))
        .add_extension(
            x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]),
            critical=False,
        )
        .sign(ca_key, hashes.SHA256())
    )
    Path(cert_path).parent.mkdir(parents=True, exist_ok=True)
    Path(cert_path).write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    Path(key_path).write_bytes(
        key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        )
    )
    os.chmod(key_path, 0o600)


def generate_self_signed(node_id: bytes, cert_path, key_path, ca_path=None):
    if ca_path is not None:
        ca_cert_path = Path(ca_path).with_name("ca_key.pem")
        if ca_cert_path.exists():
            ca_cert = x509.load_pem_x509_certificate(Path(ca_path).read_bytes())
            ca_key = serialization.load_pem_private_key(ca_cert_path.read_bytes(), password=None)
            generate_node_cert(node_id, ca_cert, ca_key, cert_path, key_path)
            return
    ca_cert, ca_key = generate_ca(cert_path, key_path)
    generate_node_cert(node_id, ca_cert, ca_key, cert_path, key_path)


def make_server_ssl_context(cert_file, key_file, ca_file) -> ssl.SSLContext:
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    ctx.verify_mode = ssl.CERT_REQUIRED
    ctx.load_cert_chain(certfile=str(cert_file), keyfile=str(key_file))
    ctx.load_verify_locations(cafile=str(ca_file))
    return ctx


def make_client_ssl_context(cert_file, key_file, ca_file) -> ssl.SSLContext:
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    ctx.verify_mode = ssl.CERT_REQUIRED
    ctx.check_hostname = False
    ctx.load_cert_chain(certfile=str(cert_file), keyfile=str(key_file))
    ctx.load_verify_locations(cafile=str(ca_file))
    return ctx


def verify_peer_node_id(ssl_object, expected_node_id: bytes) -> bool:
    if ssl_object is None:
        return False
    cert = ssl_object.getpeercert()
    if not cert:
        return False
    for rdn in cert.get("subject", ()):
        for key, value in rdn:
            if key == "commonName":
                return value.lower() == expected_node_id.hex().lower()
    return False
