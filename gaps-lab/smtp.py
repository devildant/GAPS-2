from offline import loopback_only

loopback_only()
import socketserver
import threading
from unittest.mock import patch

from app.services.notification_service import NotificationService, config_store

received = []
commands = []


class LocalSink(socketserver.StreamRequestHandler):
    def handle(self):
        self.connection.settimeout(4)

        def send(x):
            self.wfile.write(x + b"\r\n")

        send(b"220 localhost")
        while line := self.rfile.readline():
            action = line.upper().split()[0]
            commands.append(action)
            if action == b"QUIT":
                send(b"221 end")
                break
            elif action == b"DATA":
                send(b"354 go")
                lines = []
                while (d := self.rfile.readline()) not in (b".\r\n", b""):
                    lines.append(d)
                received.append(b"".join(lines))
                send(b"250 ok")
            elif action in [b"EHLO", b"HELO", b"MAIL", b"RCPT"]:
                send(b"250 localhost")
            else:
                send(b"500 unsupported")


with socketserver.TCPServer(("127.0.0.1", 0), LocalSink) as server:
    threading.Thread(target=server.serve_forever, daemon=True).start()
    host, port = server.server_address
    config = {
        "enabled": True,
        "smtp_host": host,
        "smtp_port": port,
        "smtp_security": "none",
        "username": "",
        "password": "",
        "from_addr": "sender@example.invalid",
        "to_addr": "local@example.invalid",
    }
    store = {}
    with (
        patch.object(config_store, "get", side_effect=store.get),
        patch.object(config_store, "put", side_effect=store.__setitem__),
    ):
        n = NotificationService()
        n.save_config("email", config)
        assert n.test("email")[0]
        n.notify_scan_results(2, 1, "Films, Films animés")
        assert len(received) == 2 and b"AUTH" not in commands
        print("Relay deliveries, test + scan OK:", len(received), commands)
        n.save_config("email", {**config, "smtp_security": "starttls"})
        result = n.test("email")
        assert not result[0] and len(received) == 2
        print("No fallback:", result)
    server.shutdown()
