import asyncio
import logging
from pathlib import Path

from overlay.config import load_config
from overlay.identity import load_or_create_identity
from overlay.tls import generate_ca, generate_node_cert, load_ca, make_client_ssl_context
from overlay.transport.connection import Connection
from overlay.transport.rpc import RpcClient

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")


async def main():
    cfg = load_config("configs/node_b.yaml")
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
    ssl_ctx = make_client_ssl_context(cert, key, ca_cert)

    reader, writer = await asyncio.open_connection(
        "127.0.0.1", 9001, ssl=ssl_ctx, server_hostname=None
    )
    conn = Connection(reader, writer, max_frame_payload=cfg.protocol.max_frame_payload)
    rpc = RpcClient(conn)
    conn.on_frame = rpc.handle_frame
    read_task = asyncio.create_task(conn.run())

    try:
        for i in range(5):
            print(f"Sending PING {i+1}...")
            response_payload = await rpc.call(msg_type=0x01, payload=b"PING", timeout=2.0)
            print(f"Got response: {response_payload.decode()}")
            await asyncio.sleep(1)
    finally:
        read_task.cancel()
        try:
            await read_task
        except asyncio.CancelledError:
            pass
        await conn.close()


if __name__ == "__main__":
    asyncio.run(main())
