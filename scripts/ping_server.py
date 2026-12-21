import asyncio
import logging
from pathlib import Path

from overlay.config import load_config
from overlay.identity import load_or_create_identity
from overlay.protocol.frame import Frame, IS_RESPONSE
from overlay.tls import generate_ca, generate_node_cert, load_ca, make_server_ssl_context
from overlay.transport.server import Server

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")


async def handle_ping(conn, frame: Frame):
    print(f"Server got frame type=0x{frame.type:02x}, payload={frame.payload}")
    response = Frame(
        version=frame.version,
        type=0x02,
        flags=IS_RESPONSE,
        request_id=frame.request_id,
        payload=b"PONG",
    )
    await conn.send_frame(response)


async def main():
    cfg = load_config("configs/node_a.yaml")
    ident = load_or_create_identity(cfg.node.state_dir)
    base = Path("data")
    ca_cert = base / "ca.pem"
    ca_key = base / "ca_key.pem"
    if not ca_cert.exists():
        generate_ca(ca_cert, ca_key)
    cert_c, key_c = load_ca(ca_cert, ca_key)
    cert = cfg.node.state_dir / "cert.pem"
    key = cfg.node.state_dir / "key.pem"
    if not cert.exists():
        generate_node_cert(ident.node_id, cert_c, key_c, cert, key)
    ssl_ctx = make_server_ssl_context(cert, key, ca_cert)

    server = Server(
        max_frame_payload=cfg.protocol.max_frame_payload,
        on_frame=handle_ping,
        ssl_context=ssl_ctx,
    )
    await server.start(cfg.node.host, cfg.node.port)
    await asyncio.Event().wait()


if __name__ == "__main__":
    asyncio.run(main())
