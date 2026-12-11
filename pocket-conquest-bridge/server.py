#!/usr/bin/env python3
"""pocket-conquest-bridge — an agent endpoint for the Pocket Conquest page.

POST /pocket-conquest-move  {"position": {...}, "moves": ["...", ...]}
     ->  {"move": "M B5 B4 3"}          a legal move from the page's list
     ->  HTTP 400/429/500 {"error": ...}  anything else, so the page falls back
                                          to its built-in computer

The opponent is DeepSeek (deepseek-flash by default), the same key and model
Hermes uses for his own work. Because the model has never seen this game, every
prompt carries the full rules, the board, gold and armies, and the numbered list
of legal moves. The answer is validated against the rules engine before it is
returned; an answer that is not in the list is retried and then refused.

The DeepSeek key is read from the environment (DEEPSEEK_API_KEY) and is never
written to a file, logged, or echoed in a response.

Hardening (inherited from the reviewed chess bridge):
  * upstream URL scheme allowlist — the bearer key never travels over cleartext
    unless the target is loopback;
  * a global token bucket and a bounded worker pool, so an unauthenticated
    caller cannot run up the API bill or exhaust threads;
  * one deadline for the whole handler, and every model attempt draws from it;
  * a bounded header block and body, a socket read timeout, and one journal line
    per request;
  * opaque 500s (the detail stays in the journal) and a fail-closed answer: if
    the model cannot produce a legal move the endpoint returns 500, which the
    page already treats as "use the built-in computer".
"""

import json
import ipaddress
import os
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import agent_core
import game_state as gs
import pocket_conquest as pc


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Refuse every redirect: a 30x can otherwise carry the bearer token to a
    cleartext or foreign host, defeating the startup scheme allowlist."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


OPENER = urllib.request.build_opener(_NoRedirect)

BIND = "127.0.0.1"
PORT = int(os.environ.get("PC_BRIDGE_PORT", "8767"))

DEEPSEEK_URL = os.environ.get("PC_BRIDGE_URL", "https://api.deepseek.com/v1/chat/completions")
MODEL = os.environ.get("PC_BRIDGE_MODEL", "deepseek-flash")

MODEL_TIMEOUT = 3.2          # per HTTP attempt, seconds
MODEL_MAX_TOKENS = 32        # a move string is a handful of tokens
MODEL_TEMPERATURE = 0.0
RETRY_MIN_REMAINING = 1.0    # keep the retry only when this much time is left

HANDLER_BUDGET = 5.5         # whole request; the page's own client timeout is 6 s

MAX_BODY = 16384
MAX_MOVES = 400
MAX_MOVE_LEN = 48

MAX_CONCURRENCY = int(os.environ.get("PC_BRIDGE_MAX_CONCURRENCY", "4"))
SLOTS = threading.BoundedSemaphore(MAX_CONCURRENCY)
SLOT_WAIT = 0.25

# 0392 PR2 (PC-06): SLOTS bounds requests that are already being served; it does
# not bound *connections*. ThreadingHTTPServer spawns a thread per accepted
# socket, so a caller that opens sockets and sends nothing (or slowly) can hold
# threads and memory without ever reaching the slot gate. This cap refuses the
# connection outright past MAX_CONNECTIONS with a 503 and a close, and
# Handler.timeout below drops an idle/keep-alive socket.
MAX_CONNECTIONS = int(os.environ.get("PC_BRIDGE_MAX_CONNECTIONS", "32"))
# Handler.timeout (HEADER_TIMEOUT) is the idle/keep-alive bound: socketserver applies
# it to every accepted socket, so a connection that goes quiet is closed by it.

# 0392 PR2 (PC-06 / "AI budget cap"): the /games move path spends money on every
# call. Per-request bounds (MAX_BODY, MAX_LEGAL_FOR_PROMPT, MODEL_MAX_TOKENS)
# bound one call's size; these bound the number of calls, so a public endpoint
# cannot run up an unbounded bill even when every call is legal and small.
# Both windows are rolling and the counters live in memory: a restart resets
# them, which is the conservative direction for a spend brake (it can only
# under-count, never over-count).
AI_CALLS_PER_HOUR = int(os.environ.get("PC_BRIDGE_AI_CALLS_PER_HOUR", "120"))
AI_CALLS_PER_DAY = int(os.environ.get("PC_BRIDGE_AI_CALLS_PER_DAY", "2000"))
AI_BUDGET_ENABLED = os.environ.get("PC_BRIDGE_AI_BUDGET", "1").strip() not in ("0", "off", "no")

RATE_LIMIT_PER_MIN = int(os.environ.get("PC_BRIDGE_RATE_PER_MIN", "60"))
RATE_BURST = int(os.environ.get("PC_BRIDGE_RATE_BURST", "10"))

HEADER_TIMEOUT = 5.0
MAX_HEADER_BYTES = 8192

# The page's own origin is not fixed (it is an artifact page), so an allowlist is
# optional: with no PC_BRIDGE_ALLOWED_ORIGINS set, any origin is granted a CORS
# read (the endpoint carries no credentials and no cookies, and the token bucket
# is the spend bound). Set the variable to pin it to known origins.
# 0392 PC-08: an unset PC_BRIDGE_ALLOWED_ORIGINS used to mean "echo any origin".
# The endpoint now carries credentials (per-seat tokens), so the fallback is a
# concrete allowlist instead: the public page's own origins plus loopback for
# local work. Set the variable to pin a different set.
DEFAULT_ORIGINS_ALLOWED = True   # matched by _default_origin_ok() below
SEAT_HEADER = "X-Seat-Token"

def _default_origin_ok(origin):
    """The built-in allowlist used when PC_BRIDGE_ALLOWED_ORIGINS is unset."""
    if not origin:
        # A same-origin or non-browser caller (curl, a proxy that strips
        # Origin) sends no Origin header. No CORS grant is needed for it, and
        # refusing it would break the bridge's own health checks.
        return True
    parsed = urllib.parse.urlparse(origin)
    host = (parsed.hostname or "").lower()
    if parsed.scheme in ("http", "https") and host in ("127.0.0.1", "::1", "localhost"):
        return True
    return origin.rstrip("/") in (
        "https://nordtronics.io",
        "https://www.nordtronics.io",
        "https://home.tail2bff3f.ts.net",
    )


ALLOWED_ORIGINS = tuple(
    o.strip() for o in os.environ.get("PC_BRIDGE_ALLOWED_ORIGINS", "").split(",") if o.strip()
)

# Tailscale Serve with --set-path keeps the prefix in the forwarded path (proven on
# the chess bridge, /chese-move), so under the mount `/pocket-conquest` the page's
# POST arrives as either `/pocket-conquest` (mount root), `/pocket-conquest/` or
# `/pocket-conquest/pocket-conquest-move`. All three are accepted, plus the bare
# path when the service is called directly over localhost.
PATHS = (
    "/pocket-conquest-move",
    "/pocket-conquest",
    "/pocket-conquest/",
    "/pocket-conquest/pocket-conquest-move",
    "/",
)
HEALTH_PATHS = ("/health", "/pocket-conquest/health")
# The page's Juno mode (index.html) calls three more routes on this same base
# URL: POST /games, POST /games/{id}/move, GET /games/{id}. Under the Serve
# mount they arrive prefixed, so the mount prefix is stripped before routing.
# A preview instance can sit under its own Serve path (/pocket-conquest-preview),
# so the mount prefix is a list: the longest matching prefix is stripped first,
# which keeps /pocket-conquest-preview/games from being read as a nested path.
MOUNT_PREFIX = "/pocket-conquest"
# The live mount and the v1.1 preview mount are both accepted; PC_BRIDGE_MOUNT_PREFIXES
# narrows or extends the list (comma-separated, longest prefix stripped first).
MOUNT_PREFIXES = tuple(sorted(
    {p.strip() for p in os.environ.get(
        "PC_BRIDGE_MOUNT_PREFIXES", "/pocket-conquest,/pocket-conquest-preview"
    ).split(",") if p.strip()},
    key=len, reverse=True,
))
GAME_MOVE_BUDGET = 20.0      # the page's own client allows 30 s for this call
MAX_LEGAL_FOR_PROMPT = 240   # bound the prompt (and so the model spend) by input size
def _state_file():
    """Where this instance keeps its games across restarts (0328).

    PC_BRIDGE_STATE_FILE wins; otherwise the systemd StateDirectory (systemd
    exports STATE_DIRECTORY when the unit sets StateDirectory=), otherwise
    ~/.local/state/pocket-conquest-bridge. The live and preview units name
    different StateDirectory values, so neither can read the other's games.
    """
    explicit = os.environ.get("PC_BRIDGE_STATE_FILE", "").strip()
    if explicit:
        return explicit
    directory = os.environ.get("STATE_DIRECTORY", "").strip().split(":")[0]
    if not directory:
        directory = os.path.join(os.path.expanduser("~"), ".local", "state",
                                 "pocket-conquest-bridge")
    return os.path.join(directory, "games.json")


GAMES = gs.GameStore(state_path=_state_file())


def _ply(position):
    """The page's ply for an engine position (nord's turn is odd)."""
    return 2 * position["turn"] - (1 if position["side"] == "S" else 0)


def bounded_legal(legal):
    """Cap the legal-move list that reaches the model.

    The caller supplies the position, so the list length is attacker-influenced:
    a maximal board yields thousands of `M ... n` strings. Every entry is a legal
    move, so a deterministic prefix-free subset keeps the opponent sane while
    bounding prompt tokens and model time. Ordering is preserved (the engine
    lists builds, then moves, then END), and END is always kept last.
    """
    if len(legal) <= MAX_LEGAL_FOR_PROMPT:
        return legal
    if "END" in legal:
        head = [m for m in legal if m != "END"][:MAX_LEGAL_FOR_PROMPT - 1]
        return head + ["END"]
    return legal[:MAX_LEGAL_FOR_PROMPT]


def _strip_mount(path):
    """Drop the Serve mount prefix; return the service-relative path."""
    for prefix in MOUNT_PREFIXES:
        if path == prefix:
            return "/"
        if path.startswith(prefix + "/"):
            return path[len(prefix):]
    return path


def route(path):
    """Map a request path to (kind, game_id) or (None, None).

    kind is one of: move (the legacy single-move endpoint), health, games
    (collection), game (one game), game_move (submit a turn).
    """
    rel = _strip_mount(path)
    if rel in ("/", "/pocket-conquest-move"):
        return "move", None
    if rel == "/health":
        return "health", None
    if rel == "/games":
        return "games", None
    # 0340: friend sessions. POST /friends mints one, GET /friends/{id} reads it
    # and POST /friends/{id}/move submits a turn; the store keeps the turn and
    # the tokens, the route only validates the id's shape.
    if rel == "/friends":
        return "friends", None
    if rel.startswith("/friends/"):
        rest = rel[len("/friends/"):]
        if rest.endswith("/move"):
            gid = rest[:-len("/move")]
            return ("friend_move", gid) if gs.valid_game_id(gid) else (None, None)
        if rest.endswith("/join"):
            gid = rest[:-len("/join")]
            return ("friend_join", gid) if gs.valid_game_id(gid) else (None, None)
        return (("friend", rest) if gs.valid_game_id(rest) else (None, None))
    if rel.startswith("/games/"):
        rest = rel[len("/games/"):]
        if rest.endswith("/move"):
            gid = rest[:-len("/move")]
            return ("game_move", gid) if gs.valid_game_id(gid) else (None, None)
        return ("game", rest) if gs.valid_game_id(rest) else (None, None)
    return None, None

SYSTEM_PROMPT = (
    "You are a cautious commander in a small turn-based strategy game. "
    "Choose exactly one move from the numbered list of legal moves and reply with "
    "that move and nothing else. Any other text is discarded."
)


def check_upstream_url(url):
    """Allowlist the scheme: the key may only leave the box over TLS.

    Plain http is accepted only for a loopback target (a local proxy or stub),
    so an env override cannot ship the bearer token in cleartext off-box.
    """
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme == "https":
        return
    host = (parsed.hostname or "").lower()
    if parsed.scheme == "http" and host in ("127.0.0.1", "::1", "localhost"):
        return
    raise SystemExit("pocket-conquest-bridge: refusing PC_BRIDGE_URL=%r: it must be https, "
                     "or http to a loopback host" % url)


class RateLimiter:
    """Global token bucket: RATE_BURST immediate, RATE_LIMIT_PER_MIN sustained."""

    def __init__(self, per_min, burst):
        self.rate = per_min / 60.0
        self.capacity = float(burst)
        self.tokens = float(burst)
        self.stamp = time.monotonic()
        self.lock = threading.Lock()

    def allow(self):
        with self.lock:
            now = time.monotonic()
            self.tokens = min(self.capacity, self.tokens + (now - self.stamp) * self.rate)
            self.stamp = now
            if self.tokens < 1.0:
                return False
            self.tokens -= 1.0
            return True


LIMITER = RateLimiter(RATE_LIMIT_PER_MIN, RATE_BURST)
# Game creation gets its own, tighter bucket: a created game occupies one of the
# MAX_GAMES slots, so without this a tailnet peer could churn the table and evict
# live games (review pass 2, finding 1). Moves and polls share the global bucket.
CREATE_PER_MIN = int(os.environ.get("PC_BRIDGE_CREATE_PER_MIN", "20"))
CREATE_BURST = int(os.environ.get("PC_BRIDGE_CREATE_BURST", "5"))
CREATE_LIMITER = RateLimiter(CREATE_PER_MIN, CREATE_BURST)


class KeyedLimiter:
    """Per-key token buckets, bounded (0392 PC-05).

    The global buckets let one caller spend everyone's budget and leave GET
    unlimited. A per-IP bucket for reads, plus a per-game bucket, keeps one
    poller from crowding out the rest. The table is capped so a spray of source
    addresses cannot grow it without bound; the oldest idle bucket is evicted.
    """

    def __init__(self, per_min, burst, max_keys=2048, idle=600.0):
        self.per_min = per_min
        self.burst = burst
        self.max_keys = max_keys
        self.idle = idle
        self.buckets = {}
        self.lock = threading.Lock()

    def allow(self, key):
        now = time.monotonic()
        key = key or "-"
        with self.lock:
            bucket = self.buckets.get(key)
            if bucket is None:
                if len(self.buckets) >= self.max_keys:
                    self._evict_locked(now, force=True)
                bucket = self.buckets[key] = [float(self.burst), now]
            tokens, stamp = bucket
            tokens = min(float(self.burst), tokens + (now - stamp) * (self.per_min / 60.0))
            bucket[1] = now
            if tokens < 1.0:
                bucket[0] = tokens
                return False
            bucket[0] = tokens - 1.0
            return True

    def _evict_locked(self, now, force=False):
        stale = [k for k, (_, stamp) in self.buckets.items() if now - stamp > self.idle]
        for key in stale:
            self.buckets.pop(key, None)
        if force and len(self.buckets) >= self.max_keys:
            oldest = sorted(self.buckets.items(), key=lambda kv: kv[1][1])
            for key, _ in oldest[: max(1, self.max_keys // 8)]:
                self.buckets.pop(key, None)


class CallBudget:
    """Rolling-window cap on model calls (0392 PR2, AI budget cap).

    Not a token counter: one call's prompt and reply are already bounded by
    MAX_LEGAL_FOR_PROMPT and MODEL_MAX_TOKENS, so bounding the CALL COUNT bounds
    the spend without needing the provider's billing API. Two windows (hour and
    day) are kept; a call needs room in both. Only successful reservations are
    recorded, and nothing else about the caller is kept.
    """

    def __init__(self, per_hour, per_day, clock=time.monotonic):
        self.per_hour = max(0, int(per_hour))
        self.per_day = max(0, int(per_day))
        self.clock = clock
        self.calls = []           # monotonic timestamps, oldest first
        self._hour = []
        self.lock = threading.Lock()

    def _prune_locked(self, now):
        horizon = now - 86400.0
        if len(self.calls) > self.per_day + 64:
            self.calls = [t for t in self.calls if t > horizon]
        hour_ago = now - 3600.0
        while self.calls and self.calls[0] <= horizon:
            self.calls.pop(0)
        self._hour = [t for t in self.calls if t > hour_ago]

    def take(self):
        """Reserve one call. False means the budget is spent."""
        if not AI_BUDGET_ENABLED:
            return True
        with self.lock:
            now = self.clock()
            self._prune_locked(now)
            if self.per_day and len(self.calls) >= self.per_day:
                return False
            if self.per_hour and len(self._hour) >= self.per_hour:
                return False
            self.calls.append(now)
            self._hour.append(now)
            return True

    def has_room(self):
        """Peek without reserving: True when another call would be allowed."""
        if not AI_BUDGET_ENABLED:
            return True
        with self.lock:
            now = self.clock()
            self._prune_locked(now)
            if self.per_day and len(self.calls) >= self.per_day:
                return False
            return not (self.per_hour and len(self._hour) >= self.per_hour)

    def state(self):
        """(used_last_hour, used_last_day) — for logs and the health probe."""
        with self.lock:
            now = self.clock()
            self._prune_locked(now)
            return len(self._hour), len(self.calls)


AI_BUDGET = CallBudget(AI_CALLS_PER_HOUR, AI_CALLS_PER_DAY)


class BudgetExhausted(Exception):
    """No model call may be made: the hourly/daily call budget is spent."""


GET_PER_MIN_PER_IP = int(os.environ.get("PC_BRIDGE_GET_PER_MIN", "120"))
GET_BURST_PER_IP = int(os.environ.get("PC_BRIDGE_GET_BURST", "30"))
GET_LIMITER = KeyedLimiter(GET_PER_MIN_PER_IP, GET_BURST_PER_IP)
GAME_PER_MIN = int(os.environ.get("PC_BRIDGE_GAME_PER_MIN", "60"))
GAME_BURST = int(os.environ.get("PC_BRIDGE_GAME_BURST", "15"))
GAME_LIMITER = KeyedLimiter(GAME_PER_MIN, GAME_BURST)
# 0392 review fix: the only peers whose X-Forwarded-For is proxy-observed.
LOOPBACK_PEERS = {"127.0.0.1", "::1"}


def valid_ip(value):
    """True for an IPv4/IPv6 literal, so a header cannot key a bucket by junk."""
    try:
        ipaddress.ip_address(value)
        return True
    except ValueError:
        return False


class BadRequest(Exception):
    pass


class Unauthorised(Exception):
    """The seat token did not name a seat of this game (0392 PC-01)."""


class StaleGame(Exception):
    """The caller's rev is behind the stored game (0392 PC-07)."""


def log(method, path, status, source, started, extra=""):
    ms = int((time.monotonic() - started) * 1000)
    sys.stderr.write("pocket-conquest-move method=%s path=%s status=%s source=%s elapsed_ms=%d%s\n"
                     % (method, path, status, source, ms, extra))
    sys.stderr.flush()


def cors_headers(origin):
    """ACAO for an allowlisted origin (pinned, or the built-in list).

    0392 PC-08: the endpoint carries a per-seat credential now, so echoing an
    arbitrary origin is no longer safe. With PC_BRIDGE_ALLOWED_ORIGINS unset the
    built-in list applies (the public page plus loopback); a foreign origin gets
    no grant at all.
    """
    allowed = origin_allowed(origin)
    if not allowed:
        return {"Vary": "Origin"}
    headers = {
        "Access-Control-Allow-Origin": origin or "*",
        "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
        "Access-Control-Allow-Headers": "content-type, %s" % SEAT_HEADER.lower(),
        "Access-Control-Max-Age": "600",
        "Vary": "Origin",
    }
    if origin:
        # Chrome's Private/Local Network Access: a page on a public origin
        # fetching a private address is blocked before the request is sent
        # unless the preflight carries this header. It only makes sense for a
        # real browser origin, so it is not granted to an Origin-less caller.
        headers["Access-Control-Allow-Private-Network"] = "true"
    return headers


def origin_allowed(origin):
    """True when this request may call the bridge.

    0392: a request with NO Origin header is allowed even when the allowlist is
    pinned. Browsers omit Origin on same-origin GETs and non-browser callers
    (curl, a proxy, the health check) never send one; refusing those made the
    page's own 5 s poll answer 403 on the deployed instance, which pins
    PC_BRIDGE_ALLOWED_ORIGINS. A cross-site browser request always carries
    Origin on POST and any non-simple GET, so the CSRF surface is still the
    checked one, and every state-changing call still needs a seat token.
    """
    if not origin:
        return True
    if ALLOWED_ORIGINS:
        return origin in ALLOWED_ORIGINS
    return _default_origin_ok(origin)


def ask_model(prompt, deadline, prior_error=None):
    """One DeepSeek attempt. Returns (text, error, usage)."""
    key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    if not key:
        return None, "no DEEPSEEK_API_KEY in the service environment", None
    # 0392 PR2: reserve a call before spending one. Refused here (not after the
    # reply) so an exhausted budget costs nothing and cannot be raced past by
    # parallel requests -- take() is atomic under the budget's own lock.
    if not AI_BUDGET.take():
        raise BudgetExhausted(
            "model call budget spent (%d/hour, %d/day)" % (AI_CALLS_PER_HOUR, AI_CALLS_PER_DAY))
    remaining = deadline - time.monotonic()
    if remaining <= 0.3:
        return None, "no time left for the model call", None
    user = prompt
    if prior_error:
        user += "\n\nYour previous answer was rejected: %s. Answer with exactly one move from the list." % prior_error
    payload = {
        "model": MODEL,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user},
        ],
        "temperature": MODEL_TEMPERATURE,
        "max_tokens": MODEL_MAX_TOKENS,
        # deepseek-flash is a reasoning model: without this the whole token
        # budget is spent on hidden reasoning and `content` comes back empty.
        # The task forbids long reasoning anyway, and a move needs no chain.
        "thinking": {"type": "disabled"},
        "stream": False,
    }
    data = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(DEEPSEEK_URL, data=data, method="POST")
    request.add_header("Content-Type", "application/json")
    request.add_header("Authorization", "Bearer " + key)
    timeout = max(0.3, min(MODEL_TIMEOUT, remaining - 0.1))
    try:
        with OPENER.open(request, timeout=timeout) as response:
            raw = response.read(65536)
        doc = json.loads(raw.decode("utf-8"))
        text = doc["choices"][0]["message"]["content"]
        usage = doc.get("usage") or None
        if not isinstance(text, str):
            return None, "model reply had no text", usage
        return text, None, usage
    except urllib.error.HTTPError as exc:
        return None, "upstream HTTP %s" % exc.code, None
    except Exception as exc:
        return None, "upstream error: %s" % type(exc).__name__, None


def parse_request(raw):
    """Validate the wire document and return (position, page_moves, legal)."""
    try:
        doc = json.loads(raw.decode("utf-8"))
    except Exception:
        raise BadRequest("body is not JSON")
    if not isinstance(doc, dict):
        raise BadRequest("body must be a JSON object")
    if "position" not in doc:
        raise BadRequest("body must carry a position object")
    try:
        position = pc.normalise_position(doc["position"])
    except ValueError as exc:
        raise BadRequest("position: %s" % exc)
    except Exception:
        raise BadRequest("position is not a valid position")
    page_moves = doc.get("moves", [])
    if page_moves is None:
        page_moves = []
    if not isinstance(page_moves, list) or len(page_moves) > MAX_MOVES:
        raise BadRequest("moves must be a list of at most %d entries" % MAX_MOVES)
    clean = []
    for item in page_moves:
        if not isinstance(item, str) or not item or len(item) > MAX_MOVE_LEN:
            raise BadRequest("every move must be a short string")
        clean.append(item.strip())
    legal = pc.legal_moves(position)
    if not legal:
        raise BadRequest("the position has no legal moves")
    chosen_set = [m for m in clean if m in set(legal)] if clean else list(legal)
    if not chosen_set:
        # The page's list and the engine disagree: trust the engine (it is the
        # rules authority) but say so in the journal rather than guessing.
        sys.stderr.write("pocket-conquest-bridge: page listed %d moves, none legal; "
                         "using the engine's %d\n" % (len(clean), len(legal)))
        chosen_set = list(legal)
    return position, clean, chosen_set


def pick_move(position, legal, started):
    """Ask the model for one legal move. Returns (move, usage, error, attempts)."""
    deadline = started + HANDLER_BUDGET
    prompt = agent_core.build_prompt(position, legal)
    attempts = []
    usage = None
    prior_error = None
    for attempt in range(2):
        text, err, usage_now = ask_model(prompt, deadline, prior_error)
        usage = usage_now or usage
        if text is None:
            attempts.append({"attempt": attempt + 1, "error": err})
            prior_error = err
        else:
            move = agent_core.parse_reply(text, legal)
            if move is not None:
                attempts.append({"attempt": attempt + 1, "ok": True})
                return move, usage, None, attempts
            attempts.append({"attempt": attempt + 1, "error": "reply was not a legal move"})
            prior_error = "not one of the listed moves"
        if deadline - time.monotonic() < RETRY_MIN_REMAINING:
            break
    return None, usage, prior_error or "no legal move from the model", attempts


class HeaderTooLarge(Exception):
    pass


class BoundedReader:
    """Counts bytes while the request line and headers are read."""

    def __init__(self, stream, limit):
        self.stream = stream
        self.left = limit
        self.enforcing = True

    def readline(self, size=-1):
        line = self.stream.readline(size)
        if self.enforcing:
            self.left -= len(line)
            if self.left < 0:
                raise HeaderTooLarge()
        return line

    def read(self, n=-1):
        # Deliberately unmetered: only the *header* block goes through
        # readline(), and the body is read later under an explicit
        # Content-Length cap. Anything that starts calling read() during header
        # parsing would bypass the header cap, so keep this assumption in mind.
        return self.stream.read(n)

    def __getattr__(self, name):
        return getattr(self.stream, name)


class BoundedThreadingHTTPServer(ThreadingHTTPServer):
    """ThreadingHTTPServer with a hard cap on live connections (0392 PR2, PC-06).

    ThreadingHTTPServer spawns a thread per accepted socket with no ceiling, so
    an unauthenticated caller can hold sockets (and threads) open without ever
    sending a request that the slot/rate gates see. This caps that at
    MAX_CONNECTIONS and refuses the excess with a 503 before a thread exists.
    A slot is released in process_request_thread's finally, i.e. exactly once
    per connection that was admitted; a refused connection never gets one.
    """

    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, *args, **kwargs):
        self.max_connections = max(1, MAX_CONNECTIONS)
        self._connection_slots = threading.BoundedSemaphore(self.max_connections)
        self._refused = 0
        self._refused_lock = threading.Lock()
        ThreadingHTTPServer.__init__(self, *args, **kwargs)

    def process_request(self, request, client_address):
        if not self._connection_slots.acquire(blocking=False):
            with self._refused_lock:
                self._refused += 1
                refused = self._refused
            try:
                sendall = getattr(request, "sendall", None)
                if sendall is not None:
                    sendall(b"HTTP/1.1 503 Service Unavailable\r\n"
                            b"Retry-After: 1\r\nContent-Length: 0\r\n"
                            b"Connection: close\r\n\r\n")
            except OSError:
                pass
            finally:
                self.shutdown_request(request)
            if refused == 1 or refused % 100 == 0:
                sys.stderr.write("pocket-conquest-bridge: refused connection "
                                 "(max %d live, %d refused so far)\n"
                                 % (self.max_connections, refused))
            return
        try:
            ThreadingHTTPServer.process_request(self, request, client_address)
        except Exception:
            self._connection_slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            ThreadingHTTPServer.process_request_thread(self, request, client_address)
        finally:
            self._connection_slots.release()

    def refused_count(self):
        with self._refused_lock:
            return self._refused


class Handler(BaseHTTPRequestHandler):
    server_version = "pocket-conquest-bridge/1.0"
    protocol_version = "HTTP/1.1"
    timeout = HEADER_TIMEOUT

    def setup(self):
        BaseHTTPRequestHandler.setup(self)
        self.rfile = BoundedReader(self.rfile, MAX_HEADER_BYTES)

    def handle_one_request(self):
        try:
            BaseHTTPRequestHandler.handle_one_request(self)
        except HeaderTooLarge:
            started = time.monotonic()
            self.close_connection = True
            self.requestline = getattr(self, "requestline", "")
            self.request_version = "HTTP/1.1"
            if getattr(self, "headers", None) is None:
                self.headers = self.MessageClass()
            self.command = getattr(self, "command", None) or "?"
            self.path = getattr(self, "path", None) or "?"
            try:
                self._send(431, {"error": "request headers too large"}, self._origin(), drain=True)
            except Exception as exc:
                sys.stderr.write("pocket-conquest-bridge: 431 write failed: %r\n" % exc)
            log(self.command, self.path, 431, "none", started)

    def send_error(self, code, message=None, explain=None):
        try:
            log(getattr(self, "command", "?") or "?", getattr(self, "path", "?") or "?",
                code, "none", getattr(self, "_started", time.monotonic()))
        finally:
            BaseHTTPRequestHandler.send_error(self, code, message, explain)

    def _origin(self):
        headers = getattr(self, "headers", None)
        return (headers.get("Origin", "") if headers is not None else "")

    def _client_ip(self):
        """The caller's address, for per-IP buckets (0392 PC-05).

        The service binds loopback behind nginx, so the TCP peer is the proxy
        for every request: keying a bucket on it would give every public caller
        the same bucket. A forwarded address is therefore trusted ONLY when the
        peer itself is loopback (the deployed shape), and only its LAST hop is
        read: nginx appends what it observed via $proxy_add_x_forwarded_for, so
        the last entry is proxy-observed while earlier entries are
        caller-supplied and are never used. A non-loopback peer keeps its own
        socket address, so the header cannot mint a fresh bucket.
        """
        addr = getattr(self, "client_address", None)
        peer = addr[0] if addr else "-"
        headers = getattr(self, "headers", None)
        if headers is not None and peer in LOOPBACK_PEERS:
            forwarded = headers.get("X-Forwarded-For", "")
            hops = [h.strip() for h in forwarded.split(",") if h.strip()]
            if hops and valid_ip(hops[-1]):
                return hops[-1]
        return peer

    def _drain(self):
        try:
            self.connection.settimeout(0.2)
            for _ in range(16):
                if not self.connection.recv(8192):
                    break
        except Exception:
            pass

    def _send(self, status, payload, origin, extra=None, drain=False):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if self.close_connection:
            # Say so explicitly. Under Tailscale Serve the upstream connection is
            # pooled, and a socket closed without this header makes the proxy
            # answer 502 for the request it had already pipelined (measured:
            # a burst of POST /games through Serve produced 502s on the close).
            self.send_header("Connection", "close")
        for key, value in cors_headers(origin).items():
            self.send_header(key, value)
        if extra:
            for key, value in extra.items():
                self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)
        if drain:
            self._drain()

    def parse_request(self):
        if not BaseHTTPRequestHandler.parse_request(self):
            return False
        if hasattr(self.rfile, "enforcing"):
            self.rfile.enforcing = False
        size = sum(len(k) + len(v) for k, v in self.headers.items())
        if size > MAX_HEADER_BYTES:
            self.close_connection = True
            self._send(431, {"error": "request headers too large"}, self._origin(), drain=True)
            log(self.command or "?", self.path or "?", 431, "none", time.monotonic())
            return False
        return True

    def _path(self):
        return self.path.split("?")[0]

    def do_OPTIONS(self):
        started = time.monotonic()
        origin = self._origin()
        if route(self._path())[0] is None:
            self.close_connection = True
            self._send(404, {"error": "not found"}, origin, drain=True)
            log("OPTIONS", self._path(), 404, "none", started)
            return
        if not origin_allowed(origin):
            self.close_connection = True
            self._send(403, {"error": "origin not allowed"}, origin, drain=True)
            log("OPTIONS", self._path(), 403, "none", started)
            return
        self.send_response(204)
        for key, value in cors_headers(origin).items():
            self.send_header(key, value)
        self.send_header("Content-Length", "0")
        self.end_headers()
        log("OPTIONS", self._path(), 204, "none", started)

    def do_GET(self):
        started = time.monotonic()
        origin = self._origin()
        path = self._path()
        kind, gid = route(path)
        if kind == "health":
            self._send(200, {"ok": True, "version": "1.1"}, origin)
            log("GET", path, 200, "none", started)
            return
        if kind == "game":
            if not origin_allowed(origin):
                self.close_connection = True
                self._send(403, {"error": "origin not allowed"}, origin, drain=True)
                log("GET", path, 403, "none", started)
                return
            if not GET_LIMITER.allow(self._client_ip()) or not GAME_LIMITER.allow(gid):
                self.close_connection = True
                self._send(429, {"error": "too many requests"}, origin,
                           {"Retry-After": "1"}, drain=True)
                log("GET", path, 429, "none", started, " event=poll game=%s" % gid)
                return
            # 0392 PC-01: the seat token is the credential, not the id. An
            # unknown id, a wrong token and a pre-0392 adopted game all answer
            # the same 401, so the reply is not an id oracle.
            seat = GAMES.verify_seat(gid, self.headers.get(SEAT_HEADER))
            if seat is None:
                self.close_connection = True
                self._send(401, {"error": "not authorised for this game"}, origin, drain=True)
                log("GET", path, 401, "none", started, " event=poll")
                return
            position = GAMES.get(gid)
            if position is None:
                self.close_connection = True
                self._send(404, {"error": "no such game"}, origin, drain=True)
                log("GET", path, 404, "none", started)
                return
            # PC-04: the poll returns that seat's own view of the board.
            self._send(200, {"id": gid, "game": "pocket-conquest", "you": seat,
                             "rev": GAMES.rev(gid),
                             "state": gs.page_state_from_engine(position, seat=seat)}, origin)
            log("GET", path, 200, "engine", started, " event=poll game=%s seat=%s" % (gid, seat))
            return
        if kind == "friend":
            if not origin_allowed(origin):
                self.close_connection = True
                self._send(403, {"error": "origin not allowed"}, origin, drain=True)
                log("GET", path, 403, "none", started)
                return
            # 0392 review fix (PC-04/PC-05): the friend poll is neither public
            # nor unlimited. A friend poll is a per-seat read now: the caller
            # must present its own play token, the reply carries that seat's
            # fogged view only, and the same per-IP/per-game buckets the Juno
            # poll uses now cover this path too. An unknown id, a wrong token
            # and a non-friend game all answer the same 401, so the reply is
            # not an id oracle.
            if not GET_LIMITER.allow(self._client_ip()) or not GAME_LIMITER.allow(gid):
                self.close_connection = True
                self._send(429, {"error": "too many requests"}, origin,
                           {"Retry-After": "1"}, drain=True)
                log("GET", path, 429, "none", started, " event=friend_poll game=%s" % gid)
                return
            position, meta = GAMES.friend_state(gid)
            seat = gs.friend_side_for_token(meta, self.headers.get(SEAT_HEADER)) if isinstance(meta, dict) else None
            if seat is None:
                self.close_connection = True
                self._send(401, {"error": "not authorised for this game"}, origin, drain=True)
                log("GET", path, 401, "none", started, " event=friend_poll")
                return
            self._send(200, {"id": gid, "game": "pocket-conquest", "kind": "friend",
                             "you": seat,
                             "ply": int(meta.get("ply", 1)),
                             "side_to_move": meta.get("side_to_move"),
                             "state": gs.page_state_from_engine(position, seat=seat)}, origin)
            log("GET", path, 200, "friend", started, " event=friend_poll game=%s ply=%d seat=%s"
                % (gid, int(meta.get("ply", 1)), seat))
            return
        self._send(404, {"error": "not found"}, origin)
        log("GET", path, 404, "none", started)

    def do_POST(self):
        started = time.monotonic()
        origin = self._origin()
        path = self._path()
        kind, gid = route(path)
        if kind not in ("move", "games", "game_move", "friends", "friend_move", "friend_join"):
            # The body has not been read: close, or HTTP/1.1 keep-alive would
            # parse it back as the next request line on this socket.
            self.close_connection = True
            self._send(404, {"error": "not found"}, origin, drain=True)
            log("POST", path, 404, "none", started)
            return
        if not origin_allowed(origin):
            self.close_connection = True
            self._send(403, {"error": "origin not allowed"}, origin, drain=True)
            log("POST", path, 403, "none", started)
            return
        if not LIMITER.allow():
            self.close_connection = True
            self._send(429, {"error": "too many requests"}, origin, drain=True)
            log("POST", path, 429, "none", started)
            return
        if kind in ("games", "friends") and not CREATE_LIMITER.allow():
            self.close_connection = True
            self._send(429, {"error": "too many games"}, origin, drain=True)
            log("POST", path, 429, "none", started)
            return
        # http.server does not decode chunked bodies, so a chunked request would
        # be read as raw framing bytes and could also slip past the size cap.
        if self.headers.get("Transfer-Encoding"):
            self.close_connection = True
            self._send(400, {"error": "chunked bodies are not accepted"}, origin, drain=True)
            log("POST", path, 400, "none", started)
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        if length <= 0 or length > MAX_BODY:
            self.close_connection = True
            self._send(400, {"error": "missing or oversized body"}, origin, drain=True)
            log("POST", path, 400, "none", started)
            return
        if not SLOTS.acquire(timeout=SLOT_WAIT):
            self.close_connection = True
            self._send(503, {"error": "busy"}, origin, {"Retry-After": "1"}, drain=True)
            log("POST", path, 503, "none", started)
            return
        try:
            if kind == "move":
                raw = self.rfile.read(length)
                position, page_moves, legal = parse_request(raw)
                if not AI_BUDGET.has_room():
                    raise BudgetExhausted("model call budget spent")
                move, usage, note, attempts = pick_move(position, legal, started)
            elif kind == "games":
                body = self._json_body(length)
                # Freeze the capital map at creation, when a capital's owner IS
                # its original side: after a capture it cannot be recovered.
                capitals = self._game_capitals(body)
                position = self._game_position(body, "S", capitals)
                new_id = GAMES.create(position, capitals)
                seats = GAMES.seats(new_id) or {}
                # The creator is Nord and is handed both tokens: the ember one
                # is the invite secret that goes into a join link, so it must
                # cross the wire exactly once, here (0392 PC-01).
                self._send(200, {"id": new_id, "game": "pocket-conquest",
                                 "you": "nord", "rev": GAMES.rev(new_id),
                                 "seatToken": seats.get("nord"),
                                 "inviteToken": seats.get("ember"),
                                 "state": gs.page_state_from_engine(position, seat="nord")},
                           origin)
                log("POST", path, 200, "engine", started, " event=create game=%s" % new_id)
                return
            elif kind == "friends":
                body = self._json_body(length)
                capitals = self._game_capitals(body)
                position = self._game_position(body, "S", capitals)
                new_id, creator_token, invite = GAMES.create_friend(position, capitals)
                # Only the creator's own token comes back here; the opponent's is
                # issued at /join from the single-use invite (Copilot 0340 f1).
                self._send(201, {"id": new_id, "game": "pocket-conquest", "kind": "friend",
                                 "ply": 1, "side_to_move": gs.FRIEND_SIDES[0],
                                 "tokens": {gs.FRIEND_SIDES[0]: creator_token}, "invite": invite,
                                 "state": gs.page_state_from_engine(position, seat=gs.FRIEND_SIDES[0])}, origin)
                log("POST", path, 201, "friend", started, " event=friend_create game=%s" % new_id)
                return
            elif kind == "friend_join":
                body = self._json_body(length)
                side, token, meta = GAMES.friend_join(gid, body.get("invite"))
                position, _meta = GAMES.friend_state(gid)
                # 0392 review fix: the joiner's view is fogged, and capital fog
                # hides the foe capital, but the joiner's client must build the
                # board's two capitals to run the game. The creation-time capital
                # map goes only in this invite-authenticated reply (the joiner is
                # the opponent, not a public reader); polls stay fully filtered.
                capmap = {gs.ENGINE_OWNER_TO_PAGE[s]: t
                          for t, s in (GAMES.get_capitals(gid) or {}).items()
                          if s in gs.ENGINE_OWNER_TO_PAGE}
                self._send(200, {"id": gid, "game": "pocket-conquest", "kind": "friend",
                                 "side": side, "token": token,
                                 "capitals": capmap,
                                 "ply": int(meta.get("ply", 1)),
                                 "side_to_move": meta.get("side_to_move"),
                                 "state": gs.page_state_from_engine(position, seat=side) if position else None}, origin)
                log("POST", path, 200, "friend", started, " event=friend_join game=%s side=%s" % (gid, side))
                return
            elif kind == "friend_move":
                body = self._json_body(length)
                position, meta = GAMES.friend_state(gid)
                if position is None:
                    raise gs.FriendError(404, "no such game")
                side = gs.friend_side_for_token(meta, body.get("token"))
                if side is None:
                    raise gs.FriendError(403, "that token does not belong to this game")
                if side != meta.get("side_to_move"):
                    raise gs.FriendError(409, "it is not that side's turn")
                ply = body.get("ply")
                if not isinstance(ply, int) or isinstance(ply, bool):
                    raise BadRequest("body must carry the ply as an integer")
                if ply != int(meta.get("ply", 0)) + 1:
                    raise gs.FriendError(409, "expected ply %d" % (int(meta.get("ply", 0)) + 1))
                # The board the caller sent is validated against the same bounds the
                # page's decodeState enforces. The engine's `side` is the side that
                # is ABOUT TO ACT, and a friend post is always the end of the
                # poster's turn -- so it is the OTHER side, not the poster. (Passing
                # the poster made every polled state read "Nord to move, ply 1" even
                # though the meta ply had advanced.)
                engine_side = "R" if side == gs.FRIEND_SIDES[0] else "S"
                position_new = self._game_position(body, engine_side, GAMES.get_capitals(gid))
                # 0392 review fix: the seat echoes the fogged board it was sent,
                # so only tiles it has revealed may change the stored game.
                position_new = gs.merge_unseen_tiles(side, position, position_new)
                # PC-02: the turn's own orders, replayed on the server with the
                # shared dice stream. A board the dice cannot produce (a forged
                # tile, a lucky-dice edit, a board from another game) is refused
                # and the stored game is left exactly as it was.
                orders = body.get("moves")
                end_requested = False
                if orders is not None:
                    if not isinstance(orders, list) or not all(isinstance(m, str) for m in orders):
                        raise BadRequest("moves must be a list of move strings")
                    # 0392 iteration 8 (Stephen): the END phase is the server's.
                    # The page posts the board as it stood BEFORE end-of-turn and
                    # still lists END as the last order; reading it means "end my
                    # turn", not a claim about the phase's outcome. Reproduced
                    # here from the engine + shared dice, then applied below.
                    player_orders = list(orders)
                    if player_orders and player_orders[-1].strip().upper() == "END":
                        player_orders.pop()
                        end_requested = True
                    replay = position
                    try:
                        for order in player_orders:
                            replay = pc.apply_move(replay, order)
                    except ValueError as err:
                        raise gs.FriendError(422, "illegal order in submitted turn: %s" % err)
                    # PC-02: a tile the page marks `unknown` carries no claim --
                    # it was blanked when the online board was built and never
                    # adopted. The replay's value stands for it, and it is
                    # excluded from the comparison; treating the blank as a
                    # posted value refused legitimate turns (a hidden town's
                    # militia came back 0 against the replay's grown value).
                    unknown = gs.unknown_tiles(body.get("state"))
                    # The posted board is a seat's fogged view, so the tiles it
                    # has not revealed are not claims either: restore the stored
                    # contents before comparing, or a tile the page still holds
                    # from its own layout fails against the real board (seen as
                    # an invented neutral town against the opponent's garrison).
                    position_new = gs.merge_unseen_tiles(side, position, position_new, unknown)
                    replay_merged = gs.merge_unseen_tiles(side, position, replay, unknown)
                    gs.settle_unknown_tiles(replay_merged, replay, unknown)
                    diff = gs.board_diff(position_new, replay_merged, ignore=unknown)
                    accepted = not diff
                    if diff and end_requested and pc.winner(replay) is None:
                        # Transitional: a page older than this revision applied the
                        # END phase itself and posted the post-END board. Accept it
                        # only when the server's own END replay reproduces it
                        # exactly -- the result is still the engine's, never the
                        # caller's claim, so the legacy path cannot launder a
                        # tampered phase. Anything else is refused below.
                        legacy = pc.apply_move(replay, "END")
                        legacy_merged = gs.merge_unseen_tiles(side, position, legacy, unknown)
                        gs.settle_unknown_tiles(legacy_merged, legacy, unknown)
                        if not gs.board_diff(position_new, legacy_merged, ignore=unknown):
                            accepted = True
                            end_requested = False
                            position_new = legacy_merged
                    if not accepted:
                        raise gs.FriendError(
                            422,
                            "submitted board does not match the server replay: " + "; ".join(diff),
                        )
                    if end_requested:
                        # The posted board is the pre-END one: the engine's replay
                        # of the turn's orders stands, and the END phase is
                        # computed here (income, militia regrowth, town growth,
                        # barbarians) -- no part of it is the caller's claim.
                        position_new = replay_merged
                        if pc.winner(position_new) is None:
                            position_new = pc.apply_move(position_new, "END")
                next_side = GAMES.friend_move(gid, body.get("token"), ply, position_new)
                self._send(200, {"id": gid, "game": "pocket-conquest", "kind": "friend",
                                 "ply": ply, "side_to_move": next_side,
                                 "state": gs.page_state_from_engine(position_new, seat=side)}, origin)
                log("POST", path, 200, "friend", started,
                    " event=friend_move game=%s ply=%d side=%s" % (gid, ply, side))
                return
            else:
                # 0392 PC-01/PC-03/PC-07: the id alone no longer authorises a
                # turn, and an unknown id is never created from the caller's
                # payload (the old adopt path was the id-is-the-credential
                # hole, and it bypassed the create bucket and MAX_GAMES).
                seat = GAMES.verify_seat(gid, self.headers.get(SEAT_HEADER))
                stored = GAMES.get(gid) if seat is not None else None
                if seat is None or stored is None:
                    raise Unauthorised()
                body = self._json_body(length)
                # Compare-and-swap: the caller quotes the rev it read, so two
                # seats submitting from the same ply cannot both win silently.
                expected_rev = body.get("rev")
                if expected_rev is None:
                    expected_rev = self.headers.get("If-Match")
                if expected_rev is None:
                    raise BadRequest("body must carry the rev it was read at")
                try:
                    expected_rev = int(expected_rev)
                except (TypeError, ValueError):
                    raise BadRequest("rev must be an integer")
                if expected_rev != GAMES.rev(gid):
                    raise StaleGame()
                # Resolve capitals through the map stored at creation, so a
                # randomised board works; an adopted id has none and falls back
                # to the default board (pre-0283 games).
                position = self._game_position(body, "R", GAMES.get_capitals(gid))
                if _ply(position) < _ply(stored):
                    # The page is authoritative for the board, but a state that
                    # rewinds the stored game is refused (review pass 3, LOW):
                    # the id alone must not let a caller replay an earlier ply.
                    raise BadRequest("state is older than the stored game")
                legal = pc.legal_moves(position)
                if not legal:
                    raise BadRequest("the position has no legal moves")
                # 0392 PR2: refuse before touching the model, so an exhausted
                # budget costs nothing and the caller gets 503 + Retry-After
                # instead of a 500 that looks like a broken bridge.
                if not AI_BUDGET.has_room():
                    raise BudgetExhausted("model call budget spent")
                move, usage, note, attempts = self._juno_turn(
                    position, bounded_legal(legal), started)
                if move is None:
                    self.close_connection = True
                    self._send(500, {"error": "no legal move from the opponent"},
                               origin, drain=True)
                    log("POST", path, 500, "model", started,
                        " event=game_move game=%s detail=%s attempts=%s"
                        % (gid, str(note)[:160], json.dumps(attempts)))
                    return
                updated = pc.apply_move(position, move)
                updated = pc.apply_move(updated, "END")
                GAMES.put(gid, updated, expected_rev=expected_rev)
                self._send(200, {"id": gid, "move": move, "you": seat,
                                 "rev": GAMES.rev(gid),
                                 "state": gs.page_state_from_engine(updated, seat=seat)}, origin)
                extra = " event=game_move game=%s seat=%s move=%s" % (
                    gid, seat, move.replace(" ", "_"))
                if usage:
                    extra += " usage=%s" % json.dumps(usage)
                log("POST", path, 200, "model", started, extra)
                return
        except StaleGame:
            # 409, not 400: the caller's copy is valid, just behind. The page
            # re-polls and retries with the new rev.
            self.close_connection = True
            self._send(409, {"error": "that turn was already played"}, origin, drain=True)
            log("POST", path, 409, "none", started, " event=game_move game=%s" % gid)
            return
        except Unauthorised:
            self.close_connection = True
            self._send(401, {"error": "not authorised for this game"}, origin, drain=True)
            log("POST", path, 401, "none", started, " event=game_move")
            return
        except BudgetExhausted as exc:
            # 0392 PR2: the model spend brake. 503 (not 500) so the page's
            # documented "bridge cannot answer, play the computer" fallback is
            # what a client sees, and Retry-After says when to try again.
            self.close_connection = True
            self._send(503, {"error": "the opponent's model budget is spent"},
                       origin, {"Retry-After": "120"}, drain=True)
            log("POST", path, 503, "model", started,
                " event=budget_exhausted detail=%s" % str(exc)[:160])
            return
        except gs.StoreWriteError as exc:
            # Fail closed (Copilot 0328 pass 1): the move is not applied and the
            # caller is told to retry -- never a 200 for a game that exists only
            # in memory.
            self.close_connection = True
            self._send(503, {"error": "the game could not be saved"},
                       origin, {"Retry-After": "1"}, drain=True)
            log("POST", path, 503, "store", started, " detail=%s" % str(exc)[:160])
            return
        except gs.FriendError as exc:
            # A friend-rule violation: fail closed, state untouched, 4xx with the reason.
            self.close_connection = True
            self._send(exc.status, {"error": str(exc)}, origin, drain=True)
            log("POST", path, exc.status, "none", started, " event=friend_reject")
            return
        except BadRequest as exc:
            # Close and drain: with HTTP/1.1 keep-alive a pipelined request left
            # in the socket would otherwise be parsed as this one's continuation.
            self.close_connection = True
            self._send(400, {"error": str(exc)}, origin, drain=True)
            log("POST", path, 400, "none", started)
            return
        except Exception as exc:
            self.close_connection = True
            self._send(500, {"error": "internal error"}, origin, drain=True)
            log("POST", path, 500, "none", started, " detail=%s" % str(exc)[:200])
            return
        finally:
            SLOTS.release()
        if move is None:
            # Never answer an illegal or random move: let the page use its own
            # computer instead. Close, so a retrying client starts a fresh
            # connection instead of burning another slot on a dead one.
            self.close_connection = True
            self._send(500, {"error": "no legal move from the opponent"}, origin)
            log("POST", path, 500, "model", started,
                " detail=%s attempts=%s" % (str(note)[:160], json.dumps(attempts)))
            return
        self._send(200, {"move": move}, origin)
        extra = " moves_listed=%d legal=%d attempts=%d" % (len(page_moves), len(legal), len(attempts))
        if usage:
            extra += " usage=%s" % json.dumps(usage)
        log("POST", path, 200, "model", started, extra)

    def _json_body(self, length):
        raw = self.rfile.read(length)
        try:
            doc = json.loads(raw.decode("utf-8"))
        except Exception:
            raise BadRequest("body is not JSON")
        if not isinstance(doc, dict):
            raise BadRequest("body must be a JSON object")
        if doc.get("game") not in (None, "pocket-conquest"):
            raise BadRequest("only the pocket-conquest game is supported")
        return doc

    def _game_position(self, doc, side, capitals=None):
        """Validate the page's state and convert it into an engine position."""
        if "state" not in doc:
            raise BadRequest("body must carry a state object")
        try:
            return gs.engine_position_from_page(doc["state"], side, capitals)
        except gs.GameStateError as exc:
            raise BadRequest(str(exc)[:200])

    def _game_capitals(self, doc):
        """The creation-time capital map for a new game."""
        if "state" not in doc:
            raise BadRequest("body must carry a state object")
        try:
            return gs.capital_mapping_from_page(doc["state"])
        except gs.GameStateError as exc:
            raise BadRequest(str(exc)[:200])

    def _juno_turn(self, position, legal, started):
        """Let DeepSeek pick one legal move, and report its usage."""
        deadline = started + GAME_MOVE_BUDGET
        usage = {}

        def model_call(prompt):
            text, err, used = ask_model(prompt, deadline)
            if used:
                usage.update(used)
            if text is None:
                raise RuntimeError(err or "the model call failed")
            return text

        move, trace = agent_core.pick_legal(position, model_call, retries=1)
        if move is None and any("BudgetExhausted" in str(t.get("error", "")) for t in trace):
            # agent_core treats every model_call exception as a retryable
            # failure; a spent budget is not retryable, so re-raise it here
            # rather than letting it become an anonymous 500.
            raise BudgetExhausted("model call budget spent during the turn")
        return move, usage or None, trace, trace

    def log_message(self, fmt, *args):
        return


def main():
    check_upstream_url(DEEPSEEK_URL)
    # 0392: a public instance may be deployed to serve PvP (friend sessions)
    # only, with no model credential on that host -- the friend path never
    # calls the model. Without the key the Juno/bot move path answers 503 and
    # the page falls back to its built-in computer, which it already does for a
    # 500. PC_BRIDGE_REQUIRE_MODEL=1 restores the old fail-closed start for a
    # host that must serve the model path.
    if not os.environ.get("DEEPSEEK_API_KEY"):
        if os.environ.get("PC_BRIDGE_REQUIRE_MODEL", "").strip() in ("1", "yes", "true"):
            sys.stderr.write("pocket-conquest-bridge: fatal: DEEPSEEK_API_KEY is not set "
                             "and PC_BRIDGE_REQUIRE_MODEL is on\n")
            raise SystemExit(1)
        sys.stderr.write("pocket-conquest-bridge: running WITHOUT a model key: "
                         "friend sessions are served, /games moves answer 503\n")
    # Prove the engine imports and the initial position is self-consistent before
    # taking traffic.
    pc.legal_moves(pc.initial_position())
    server = BoundedThreadingHTTPServer((BIND, PORT), Handler)
    server.daemon_threads = True
    sys.stderr.write("pocket-conquest-bridge: listening on http://%s:%d (model=%s, "
                     "max_concurrency=%d, max_connections=%d, rate=%d/min burst=%d, "
                     "origins=%s, ai_budget=%s)\n"
                     % (BIND, PORT, MODEL, MAX_CONCURRENCY, MAX_CONNECTIONS,
                        RATE_LIMIT_PER_MIN, RATE_BURST,
                        ",".join(ALLOWED_ORIGINS) or "built-in",
                        ("%d/h %d/d" % (AI_CALLS_PER_HOUR, AI_CALLS_PER_DAY))
                        if AI_BUDGET_ENABLED else "off"))
    sys.stderr.flush()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
