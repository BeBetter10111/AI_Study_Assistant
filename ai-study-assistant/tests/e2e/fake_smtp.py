"""A mail server that prints every message as one line of JSON (standard library only)."""
import email
import email.policy
import json
import socketserver


class Session(socketserver.StreamRequestHandler):
    def reply(self, text: str) -> None:
        self.wfile.write(f"{text}\r\n".encode())

