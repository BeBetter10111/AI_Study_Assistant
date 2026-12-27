"""A mail server that prints every message as one line of JSON (standard library only)."""
import email
import email.policy
import json
import socketserver


class Session(socketserver.StreamRequestHandler):
    def reply(self, text: str) -> None:
        self.wfile.write(f"{text}\r\n".encode())

    def handle(self) -> None:
        self.reply("220 fake")
        while line := self.rfile.readline():
            verb = line.strip().upper()
            if verb == b"DATA":
                self.reply("354 go on")
                lines = []
                while (line := self.rfile.readline()) not in (b".\r\n", b""):
                    lines.append(line[1:] if line.startswith(b"..") else line)
                message = email.message_from_bytes(b"".join(lines), policy=email.policy.default)
                print(json.dumps({"to": message["To"], "subject": message["Subject"], "text": message.get_content()}),
                      flush=True)
            self.reply("221 bye" if verb == b"QUIT" else "250 ok")
            if verb == b"QUIT":
                return


if __name__ == "__main__":
    socketserver.ThreadingTCPServer.allow_reuse_address = True
    socketserver.ThreadingTCPServer(("", 1025), Session).serve_forever()
