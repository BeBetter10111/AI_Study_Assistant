"""An Ollama server that answers at once with fixed content (standard library only), so the end-to-end test does not
depend on a model. The content follows the schema asked for; class tests get sums the app can check."""
import itertools
import json
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ANSWER = "Hai phân số bằng nhau khi hai tích nhân chéo bằng nhau. [1]"
_seed = itertools.count(1)


def structured(name: str, prompt: str) -> dict:
    if name == "BlueprintProposal":
        return {"rows": [{"outcome": "T1.SO.09", "level": "M1", "count": 5},
                         {"outcome": "T1.SO.08", "level": "M2", "count": 3},
                         {"outcome": "T1.SO.10", "level": "M3", "count": 2}]}
    if name == "ReviewBatch":
        return {"reviews": [{"no": int(n), "matches_requirement": True, "level_ok": True, "clear": True,
                             "answer_correct": True} for n in re.findall(r"^- Câu (\d+) ", prompt, re.M)]}
    asked = re.search(r"Viết (\d+) câu", prompt)
    if not asked:
        return {"topic": "Phân số", "questions": [{
            "question": "Phân số nào bằng 3/5?", "options": ["9/15", "9/5", "3/15", "5/3"], "correct_index": 0,
            "explanation": "3 × 15 = 5 × 9."}]}
    count, a = int(asked.group(1)), 20 + next(_seed) * 7 % 40
    if name == "WordBatch":
        make = lambda n: {"question": f"Lan có {n} cái kẹo, mẹ cho thêm 11 cái. Hỏi Lan có tất cả bao nhiêu cái kẹo?",  # noqa: E731
                          "expression": f"{n} + 11", "explanation": "Thêm vào thì làm phép cộng."}
    elif name == "MCQBatch":
        make = lambda n: {"question": f"Tính: {n} + 1 = ?", "options": [str(n + 1), "5", "9"], "answer_index": 0,  # noqa: E731
                          "explanation": "Cộng thêm 1."}
    elif name == "NumberBatch":
        make = lambda n: {"question": f"{n} + 2 = ?", "answer": n + 2, "explanation": "Cộng thêm 2."}  # noqa: E731
    else:
        make = lambda n: {"question": f"Đúng ghi Đ, sai ghi S (bộ {n}):",  # noqa: E731
                          "statements": [f"{n} + 1 = {n + 1}", f"{n + 40} < {n}", "50 > 5", "3 = 4"],
                          "answers": [True, False, True, False]}
    return {"questions": [make(a + i) for i in range(count)]}


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        prompt = "\n".join(m["content"] for m in body["messages"])
        schema = body.get("format")
        text = json.dumps(structured(schema.get("title", ""), prompt), ensure_ascii=False) if schema else ANSWER
        parts = re.findall(r"\S+\s*", text) if body.get("stream") else [text]
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson")
        self.end_headers()
        for part in parts:
            self.wfile.write(json.dumps({"message": {"role": "assistant", "content": part}, "done": False}).encode() + b"\n")
        if body.get("stream"):
            self.wfile.write(b'{"message":{"content":""},"done":true}\n')

    def log_message(self, *_):
        pass


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 11434), Handler).serve_forever()
