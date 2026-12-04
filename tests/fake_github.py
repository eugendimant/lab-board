"""A small in-process imitation of the GitHub endpoints GitHubStore uses, including sha conflicts."""
import base64, hashlib, json, threading, urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class Fake:
    def __init__(self):
        self.branches = {"main": {}}
        self.lock = threading.Lock()
        self.writes = 0
        self.fail_next = 0
        self.down = False  # True: every request answers 503 (an outage)
        srv = ThreadingHTTPServer(("127.0.0.1", 0), self.handler())
        self.url = f"http://127.0.0.1:{srv.server_address[1]}"
        threading.Thread(target=srv.serve_forever, daemon=True).start()

    def handler(self):
        F = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def send(self, code, obj=None):
                b = json.dumps(obj or {}).encode()
                self.send_response(code); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

            def do_GET(self):
                if F.down:
                    return self.send(503, {"message": "down"})
                u = urllib.parse.urlparse(self.path); parts = u.path.split("/")[4:]
                with F.lock:
                    if not parts:
                        return self.send(200, {"default_branch": "main"})
                    if parts[:3] == ["git", "ref", "heads"]:
                        b = "/".join(parts[3:])
                        return self.send(200, {"object": {"sha": "c" + b}}) if b in F.branches else self.send(404)
                    if parts[:2] == ["git", "trees"]:
                        ref = urllib.parse.unquote(parts[2]); br, _, root = ref.partition(":")
                        files = F.branches.get(br)
                        if files is None:
                            return self.send(404)
                        sub = {p[len(root) + 1:]: v for p, v in files.items() if p.startswith(root + "/")}
                        if not sub:
                            return self.send(404)
                        return self.send(200, {"tree": [{"path": p, "type": "blob", "sha": v[0]} for p, v in sub.items()]})
                    if parts[:2] == ["git", "blobs"]:
                        for files in F.branches.values():
                            for sha, c in files.values():
                                if sha == parts[2]:
                                    return self.send(200, {"content": base64.b64encode(c).decode()})
                        return self.send(404)
                    if parts[0] == "contents":
                        path = "/".join(parts[1:]); br = urllib.parse.parse_qs(u.query).get("ref", ["main"])[0]
                        v = F.branches.get(br, {}).get(path)
                        return self.send(200, {"sha": v[0]}) if v else self.send(404)
                self.send(404)

            def do_POST(self):
                if F.down:
                    return self.send(503, {"message": "down"})
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                with F.lock:
                    F.branches[body["ref"].split("/", 2)[2]] = dict(F.branches["main"])
                self.send(201, {})

            def do_PUT(self):
                if F.down:
                    return self.send(503, {"message": "down"})
                parts = urllib.parse.urlparse(self.path).path.split("/")[4:]
                path = "/".join(parts[1:])
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                with F.lock:
                    if F.fail_next:
                        F.fail_next -= 1
                        return self.send(409, {"message": "conflict"})
                    files = F.branches[body["branch"]]
                    cur = files.get(path)
                    if (cur and body.get("sha") != cur[0]) or (not cur and body.get("sha")):
                        return self.send(409, {"message": "sha mismatch"})
                    c = base64.b64decode(body["content"]); sha = hashlib.sha1(c).hexdigest()
                    files[path] = (sha, c); F.writes += 1
                return self.send(200, {"content": {"sha": sha}})
        return H
