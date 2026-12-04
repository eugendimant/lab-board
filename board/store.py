"""Where posts live. GitHubStore writes one JSON file per team and meeting to a data branch of the private
teaching repo, so posts survive restarts and never redeploy the app. MemoryStore is the local and test store."""
from __future__ import annotations
import base64, json, threading, time, urllib.error, urllib.parse, urllib.request
from datetime import datetime, timezone

ROOT = "bds5880-678/lab-board-data"


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def path_for(meeting: int, slug: str) -> str:
    return f"{ROOT}/m{meeting:02d}/{slug}.json"


class MemoryStore:
    kind = "memory"

    def __init__(self):
        self.lock = threading.RLock()
        self.posts: dict[str, dict] = {}
        self.pending: dict[str, dict] = {}
        self.flock = threading.Lock()

    def all(self) -> dict[str, dict]:
        with self.lock:
            return {p: r for p, r in self.posts.items() if p.endswith(".json") and "/m" in p[len(ROOT):] and not r.get("hidden")}

    def get_file(self, name: str, default=None):
        with self.lock:
            return self.posts.get(f"{ROOT}/{name}", default)

    def put_file(self, name: str, obj) -> None:
        with self.lock:
            p = f"{ROOT}/{name}"
            self.posts[p] = obj
            self.pending[p] = obj
        self.flush()

    def set_hidden(self, path: str, hidden: bool) -> None:
        with self.lock:
            if path in self.posts:
                self.posts[path] = dict(self.posts[path], hidden=hidden)
                self.pending[path] = self.posts[path]
        self.flush()

    def everything(self) -> dict[str, dict]:
        with self.lock:
            return {p: r for p, r in self.posts.items() if "/m" in p[len(ROOT):]}

    def _write(self, path: str, rec: dict) -> None:
        pass

    def save(self, post: dict, source: str = "link") -> dict:
        import hashlib
        h = hashlib.sha256(json.dumps(post, sort_keys=True).encode()).hexdigest()[:16]
        with self.lock:
            p = path_for(post["meeting"], post["slug"])
            old = self.posts.get(p)
            if old and old.get("hash") == h and not old.get("hidden"):
                return old  # the same report posted twice (a reload or a second click)
            rec = dict(post=post, posted=now_iso(), first=(old or {}).get("first") or now_iso(),
                       version=(old or {}).get("version", 0) + 1, source=source, hash=h)
            self.posts[p] = rec
            self.pending[p] = rec
        self.flush_soon()
        return rec

    def flush(self, wait: bool = True) -> int:
        """Write posts not yet saved permanently. Returns how many are still waiting. Never raises.
        Network writes happen outside the main lock, so a slow or failing GitHub never blocks the board."""
        if not self.flock.acquire(blocking=wait):
            return len(self.pending)
        try:
            with self.lock:
                todo = list(self.pending.items())
            for p, rec in todo:
                try:
                    self._write(p, rec)
                    with self.lock:
                        if self.pending.get(p) is rec:
                            del self.pending[p]
                except Exception:
                    pass
            return len(self.pending)
        finally:
            self.flock.release()

    def flush_soon(self) -> None:
        threading.Thread(target=self.flush, kwargs=dict(wait=False), daemon=True).start()


class GitHubStore(MemoryStore):
    kind = "github"

    def __init__(self, token: str, repo: str = "eugendimant/teaching", branch: str = "lab-board-data",
                 api: str = "https://api.github.com"):
        super().__init__()
        self.token, self.repo, self.branch, self.base = token, repo, branch, api.rstrip("/")
        self.sha: dict[str, str] = {}
        self.loaded, self.error, self.next_try = False, "", 0.0
        self.ensure_loaded()

    def ensure_loaded(self) -> bool:
        """Load the saved posts once. A failed load is retried on later flushes (at most every 15 s), and posts
        that arrived in the meantime stay pending in memory, so nothing is lost while GitHub is unreachable."""
        if self.loaded:
            return True
        if time.time() < self.next_try:
            return False
        try:
            saved, sha = self._load()
        except Exception as e:
            self.error = f"GitHub storage unavailable ({type(e).__name__}). Posts are kept in memory and saved when it returns."
            self.next_try = time.time() + 15
            return False
        with self.lock:
            for p, rec in saved.items():
                self.posts.setdefault(p, rec)  # a post that arrived during the outage is newer than the saved one
            self.sha.update(sha)
            self.loaded, self.error = True, ""
        return True

    def _req(self, method: str, url: str, body: dict | None = None):
        r = urllib.request.Request(url, method=method, data=json.dumps(body).encode() if body else None)
        r.add_header("Authorization", f"Bearer {self.token}")
        r.add_header("Accept", "application/vnd.github+json")
        r.add_header("X-GitHub-Api-Version", "2022-11-28")
        with urllib.request.urlopen(r, timeout=20) as f:
            return json.loads(f.read().decode() or "null")

    def _load(self) -> tuple[dict, dict]:
        saved: dict[str, dict] = {}
        sha: dict[str, str] = {}
        api = f"{self.base}/repos/{self.repo}"
        try:
            self._req("GET", f"{api}/git/ref/heads/{self.branch}")
        except urllib.error.HTTPError as e:
            if e.code != 404:
                raise
            # first run: create the data branch from the default branch
            default = self._req("GET", api)["default_branch"]
            head = self._req("GET", f"{api}/git/ref/heads/{default}")["object"]["sha"]
            self._req("POST", f"{api}/git/refs", dict(ref=f"refs/heads/{self.branch}", sha=head))
        try:
            tree = self._req("GET", f"{api}/git/trees/{urllib.parse.quote(self.branch + ':' + ROOT, safe='')}?recursive=1")
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return saved, sha  # no posts yet
            raise
        for t in tree.get("tree", []):
            p = f"{ROOT}/{t.get('path', '')}"
            if t.get("type") == "blob" and p.endswith(".json"):
                try:
                    b = self._req("GET", f"{api}/git/blobs/{t['sha']}")
                    saved[p] = json.loads(base64.b64decode(b["content"]).decode())
                    sha[p] = t["sha"]
                except Exception:
                    continue
        return saved, sha

    def _write(self, path: str, rec: dict) -> None:
        if not self.ensure_loaded():
            raise RuntimeError("GitHub storage not loaded yet")  # keeps the post pending for the next flush
        api = f"{self.base}/repos/{self.repo}/contents/{path}"
        content = base64.b64encode(json.dumps(rec, ensure_ascii=False, indent=1).encode()).decode()
        for attempt in range(5):
            body = dict(message=f"Lab post {path.split('/')[-2]} {path.split('/')[-1][:-5]}", content=content,
                        branch=self.branch)
            if path in self.sha:
                body["sha"] = self.sha[path]
            try:
                res = self._req("PUT", api, body)
                self.sha[path] = res["content"]["sha"]
                return
            except urllib.error.HTTPError as e:
                if e.code in (409, 422) and attempt < 4:  # stale sha or branch moved: refresh and retry
                    try:
                        cur = self._req("GET", f"{api}?ref={self.branch}")
                        self.sha[path] = cur["sha"]
                    except urllib.error.HTTPError as g:
                        if g.code == 404:
                            self.sha.pop(path, None)
                    time.sleep(0.4 * (attempt + 1))
                    continue
                if e.code >= 500 and attempt < 4:
                    time.sleep(1.0 * (attempt + 1))
                    continue
                raise
            except urllib.error.URLError:
                if attempt < 4:
                    time.sleep(1.0 * (attempt + 1))
                    continue
                raise
