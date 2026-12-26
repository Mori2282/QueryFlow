"""Run three certificate checks on the agreed SQL Server QA loopback endpoint."""

import argparse
import hashlib
import socket
import ssl
from pathlib import Path


def check(
    name: str,
    hostname: str,
    issuer: str | None,
    leaf_digest: bytes,
    rejection: int | None,
) -> None:
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.set_alpn_protocols(["tds/8.0"])
    if issuer is not None:
        context.load_verify_locations(cadata=issuer)
    try:
        with (
            socket.create_connection(("127.0.0.1", 14330), timeout=4) as tcp,
            context.wrap_socket(tcp, server_hostname=hostname) as tls,
        ):
            if rejection is not None:
                raise RuntimeError(f"{name} unexpectedly passed")
            if tls.selected_alpn_protocol() != "tds/8.0":
                raise RuntimeError("The agreed endpoint did not negotiate TDS 8.0")
            presented = tls.getpeercert(binary_form=True)
            if presented is None or hashlib.sha256(presented).digest() != leaf_digest:
                raise RuntimeError("The presented certificate differs from the QA leaf")
            print(f"{name} passed with {tls.version()} and TDS 8.0")
    except ssl.SSLCertVerificationError as error:
        if error.verify_code != rejection:
            raise
        print(f"{name} rejected with verification code {error.verify_code}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--issuer", required=True, type=Path, help="Public QA issuer DER"
    )
    parser.add_argument("--leaf", required=True, type=Path, help="Public QA leaf DER")
    args = parser.parse_args()
    issuer = ssl.DER_cert_to_PEM_cert(args.issuer.read_bytes())
    leaf_digest = hashlib.sha256(args.leaf.read_bytes()).digest()
    check("Expected endpoint", "127.0.0.1", issuer, leaf_digest, None)
    check("Untrusted issuer", "127.0.0.1", None, leaf_digest, 20)
    check(
        "Unexpected hostname", "queryflow-qa-test-name.invalid", issuer, leaf_digest, 62
    )


if __name__ == "__main__":
    main()
