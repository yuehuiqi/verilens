"""降级演练用的假上游：模拟知乎接口限流（30001）与大模型故障，走真实的重试、熔断、降级代码，不消耗真实额度。
用法：python scripts/fault_server.py 9911
  ZHIHU_BASE=http://127.0.0.1:9911/quota   搜索一律返回 30001
  LLM2_BASE_URL=http://127.0.0.1:9911/down 模型一律返回 HTTP 500"""
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class H(BaseHTTPRequestHandler):
    def _send(self, code, obj):
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def _any(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n:
            self.rfile.read(n)
        if self.path.startswith("/down"):
            return self._send(500, {"error": "upstream down"})
        return self._send(200, {"Code": 30001, "Message": "rate limited"})

    do_GET = do_POST = _any

    def log_message(self, *a):
        pass


ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), H).serve_forever()
