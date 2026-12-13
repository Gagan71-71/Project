"""Loopback-only authenticated Ollama triage gateway."""
import hmac
import json
import logging
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

LOCK = threading.BoundedSemaphore(1)

def validate_event_id(value):
    return isinstance(value, str) and value.startswith("Gagan71-71/Project:")

class Handler(BaseHTTPRequestHandler):
    server_version = "ProjectOllamaGateway/1"
    def log_message(self, fmt, *args):
        logging.info("gateway_http method=%s path=%s", self.command, self.path)
    def authorized(self):
        token = os.environ.get("OLLAMA_GATEWAY_TOKEN", "")
        header = self.headers.get("Authorization", "")
        return bool(token and header.startswith("Bearer ") and hmac.compare_digest(header[7:], token))
    def send_json(self, status, payload):
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def do_GET(self):
        if self.path != "/healthz":
            self.send_json(404, {"error": "not_found"})
        elif not self.authorized():
            self.send_json(401, {"error": "unauthorized"})
        else:
            self.send_json(200, {"status": "ok"})

def main():
    if len(os.environ.get("OLLAMA_GATEWAY_TOKEN", "")) < 32:
        raise SystemExit("OLLAMA_GATEWAY_TOKEN must contain at least 32 characters")
    server = ThreadingHTTPServer(("127.0.0.1", int(os.environ.get("OLLAMA_GATEWAY_PORT", "11435"))), Handler)
    server.serve_forever()

if __name__ == "__main__":
    main()
