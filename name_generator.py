"""Behind the Name request adapter and serialized identity-name job queue."""
from __future__ import annotations

from html.parser import HTMLParser
import queue
import threading
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

BASE_URL = "https://www.behindthename.com/random/random.php"
MIN_INTERVAL = 3.0

CATEGORY_USAGE = {
    "Western European": ("eng", "fre", "ger", "dut"),
    "Eastern European": ("rus", "pol", "ukr", "cze", "hun", "rum", "bul", "srb"),
    "Mediterranean": ("ita", "spa", "por", "gre"),
    "Nordic": ("swe", "nor", "dan", "ice", "fin"),
    "Black — African": ("afr",),
    "Afro-American": ("usa-b", "usa"),
    "Latina": ("spa",),
    "Afro-Latina": ("spa", "usa-b", "usa"),
    "Afro-Middle Eastern": ("usa-b", "usa", "ara"),
    "East Asian": ("chi", "kor", "jap"),
    "Southeast Asian": ("vie", "tha", "tag"),
    "South Asian": ("hin", "tel", "kan", "ben", "tam"),
    "Middle Eastern": ("ara", "per", "tur"),
    "African mixed race": ("afr", "eng"),
    "Middle Eastern mixed race": ("ara", "eng"),
    "Asian mixed race": ("chi", "kor", "jap", "eng"),
    "European mixed race": ("eng", "fre", "ger", "ita", "spa"),
    "Mixed-race": ("eng", "afr", "spa", "ara"),
}


class _ResultsParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.depth = 0
        self.parts = []

    def handle_starttag(self, tag, attrs):
        classes = dict(attrs).get("class", "").split()
        if self.depth and tag == "div":
            self.depth += 1
        elif not self.depth and tag == "div" and "random-results" in classes:
            self.depth = 1

    def handle_endtag(self, tag):
        if self.depth and tag == "div":
            self.depth -= 1

    def handle_data(self, data):
        if self.depth:
            self.parts.append(data)


def parse_generated_name(html):
    parser = _ResultsParser()
    parser.feed(html)
    result = " ".join(" ".join(parser.parts).split())
    return result or None


def request_name(category, opener=urlopen):
    usages = CATEGORY_USAGE.get(category)
    if not usages:
        raise ValueError(f"Unsupported name category: {category}")
    params = {"gender": "f", "number": "1", "sets": "1", "surname": "", "randomsurname": "yes"}
    params.update({f"usage_{code}": "1" for code in usages})
    url = BASE_URL + "?" + urlencode(params)
    request = Request(url, headers={"User-Agent": "ConventionIdentityName/1.0", "Accept": "text/html"})
    try:
        with opener(request, timeout=25) as response:
            if response.status != 200:
                raise RuntimeError(f"Name source returned HTTP {response.status}")
            html = response.read().decode("utf-8", errors="replace")
    except HTTPError as exc:
        if exc.code == 429:
            raise RuntimeError("Name source rate limited the request; retry later") from exc
        raise RuntimeError(f"Name source returned HTTP {exc.code}") from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise RuntimeError(f"Could not reach name source: {exc}") from exc
    result = parse_generated_name(html)
    if not result:
        raise RuntimeError("No generated full name found in the response")
    return result


class NameGenerationQueue:
    """One background worker; network latency never blocks the app request thread."""
    def __init__(self, registry, generator=request_name):
        self.registry = registry
        self.generator = generator
        self.jobs = queue.Queue()
        self.queued = set()
        self.lock = threading.Lock()
        self.last_request = 0.0
        self.thread = threading.Thread(target=self._run, name="identity-name-generator", daemon=True)
        self.thread.start()

    def submit(self, identity_id):
        row = self.registry.identity_naming(identity_id)
        if not row or not row['race_category'] or row['name'] or row['name_status'] not in ('queued', 'generating'):
            return False
        with self.lock:
            if identity_id in self.queued:
                return False
            self.queued.add(identity_id)
        self.jobs.put((identity_id, row['race_category']))
        return True

    def _run(self):
        while True:
            identity_id, category = self.jobs.get()
            try:
                self.registry.set_name_generation_status(identity_id, "generating")
                for attempt in range(5):
                    remaining = MIN_INTERVAL - (time.monotonic() - self.last_request)
                    if remaining > 0:
                        time.sleep(remaining)
                    self.last_request = time.monotonic()
                    candidate = self.generator(category)
                    outcome = self.registry.commit_generated_name(identity_id, category, candidate)
                    if outcome != "duplicate":
                        break
                else:
                    raise RuntimeError("Could not find an unused name after five attempts")
                if outcome == "stale":
                    continue
                if outcome == "already_named":
                    continue
                if outcome != "saved":
                    raise RuntimeError("Generated name could not be reserved")
            except Exception as exc:
                self.registry.set_name_generation_status(identity_id, "error", str(exc))
            finally:
                with self.lock:
                    self.queued.discard(identity_id)
                self.jobs.task_done()
