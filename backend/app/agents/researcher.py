"""Multi-source resource research module for RecallDesk.

Gathers concise, grounded reference material across authoritative public knowledge
sources (Wikipedia, DuckDuckGo Instant Answers, Stack Overflow accepted answers,
and MDN Web Docs) while degrading gracefully when offline or rate-limited.
"""

from __future__ import annotations

import asyncio
import re
import time
from datetime import datetime, timezone
from html import unescape
from typing import Any, List
from urllib.parse import parse_qs, quote, unquote, urlparse

import httpx
from pydantic import BaseModel, Field

from app.core.config import Settings, get_settings
from app.core.logging import get_logger

logger = get_logger("recalldesk.agents.researcher")

_OFFICIAL_DOMAINS = (
    "apple.com", "store.google.com", "samsung.com", "microsoft.com",
    "oneplus.in", "oneplus.com", "mi.com", "sony.co.in", "dell.com", "lenovo.com",
)
_AUTHORIZED_RETAILERS_IN = (
    "amazon.in", "flipkart.com", "croma.com", "reliancedigital.in",
    "vijaysales.com", "imagineonline.store", "aptronixindia.com", "tatacliq.com",
)
_PRICE_IN_SNIPPET_RE = re.compile(r"(?:₹|Rs\.?|INR)\s*[\d,]{3,9}(?:\.\d{1,2})?", re.IGNORECASE)

_USER_AGENT = "RecallDesk-SupportAgent/1.0 (+https://recalldesk.local)"
_STOP_WORDS = {
    "a", "am", "an", "and", "are", "as", "at", "be", "but", "by", "can", "could",
    "do", "does", "doing", "explain", "feel", "feeling", "for", "from", "give", "good",
    "great", "hello", "help", "hey", "heyy", "hi", "hii", "hiii", "how", "i", "im",
    "in", "is", "it", "just", "let", "lets", "me", "morning", "my", "need", "nice",
    "of", "on", "or", "please", "question", "questions", "ready", "show", "start",
    "step", "tell", "thank", "thanks", "that", "the", "this", "to", "today", "try",
    "understand", "up", "want", "wanted", "way", "what", "whats", "when", "where",
    "which", "who", "why", "with", "work", "working", "would", "you", "your",
}
_TECH_HINTS = {
    "api", "auth", "authentication", "backend", "bug", "code", "cors", "css",
    "database", "debug", "docker", "error", "fastapi", "frontend", "git", "http",
    "https", "javascript", "json", "jwt", "kubernetes", "linux", "login", "node",
    "nodejs", "oauth", "oauth2", "pkce", "postgres", "postgresql", "python",
    "react", "redis", "rest", "sdk", "server", "sql", "sqlite", "ssl", "tls",
    "token", "typescript", "vite", "webhook", "websocket",
}
_WEB_HINTS = {
    "browser", "cache", "cookie", "cookies", "cors", "css", "dom", "fetch", "html",
    "http", "https", "javascript", "js", "oauth", "oauth2", "pkce", "react",
    "redirect", "session", "storage", "typescript", "web", "websocket",
}


def _strip_html(raw: str) -> str:
    if not raw:
        return ""
    cleaned = re.sub(r"<[^>]+>", " ", unescape(raw))
    return " ".join(cleaned.split())


def _extract_search_query(message: str, max_terms: int = 8) -> str:
    from app.agents.issue_classifier import _TENGLISH_WORDS, extract_bilingual_search_terms

    raw = message or ""
    tokens = re.findall(r"[A-Za-z0-9_.\-+/#]{2,}", raw)
    bilingual_terms = extract_bilingual_search_terms(raw, max_terms=max_terms)
    meaningful: list[str] = []
    seen: set[str] = set()
    for tok in [*tokens, *bilingual_terms]:
        low = tok.lower().strip(".,?!:;()[]{}\"'")
        if not low or low in _STOP_WORDS or low in _TENGLISH_WORDS or low in seen:
            continue
        seen.add(low)
        meaningful.append(tok.strip(".,?!:;()[]{}\"'"))
        if len(meaningful) >= max_terms:
            break
    if not meaningful:
        telugu_stops = {
            "మరియు", "కానీ", "ఉంది", "లేదు", "అంటే", "ఏమిటి", "ఏంటి", "ఎలా",
            "ఎందుకు", "చెప్పండి", "చెప్పు", "నాకు", "హలో", "హాయ్", "నమస్కారం",
            "నమస్తే", "ధన్యవాదాలు",
        }
        for tok in re.findall(r"[\u0C00-\u0C7F]{2,}", raw):
            if tok not in telugu_stops and tok not in seen:
                seen.add(tok)
                meaningful.append(tok)
                if len(meaningful) >= max_terms:
                    break
    if not meaningful:
        return ""
    return " ".join(meaningful)


_GREETING_RE = re.compile(
    r"^(?:hi+|he+y+|he+l+o+|good\s+(?:morning|afternoon|evening|night)|how\s+are\s+you+|"
    r"what'?s\s+up|thanks?(?:\s+you)?|ok(?:ay)?|bye+|cool|nice|great|"
    r"namaskaram|namaste|dhanyavadalu|హలో|హాయ్|నమస్కారం|నమస్తే|ధన్యవాదాలు)[!.,?\s]*$",
    re.IGNORECASE,
)
_CONVERSATIONAL_OPENER_RE = re.compile(
    r"^(?:today\s+i\s+(?:want|wanted)|i\s+(?:want|wanted)\s+to\s+(?:work|practice|learn|study)|let'?s\s+(?:work|practice|start))\b",
    re.IGNORECASE,
)


def _should_skip_research(message: str, extracted_query: str) -> bool:
    low = (message or "").strip().lower()
    if not extracted_query:
        return True
    if _GREETING_RE.match(low):
        return True
    # Short casual greeting with punctuation like "hii, how are you"
    alpha_words = re.findall(r"[a-z]+", low)
    if alpha_words and len(alpha_words) <= 6 and all(w in _STOP_WORDS for w in alpha_words) and not re.search(r"[\u0C00-\u0C7F]", low):
        return True
    if _CONVERSATIONAL_OPENER_RE.match(low) and len(alpha_words) <= 10:
        return True
    return len(extracted_query) < 2


def _is_technical_query(message: str, issue_category: str) -> bool:
    if issue_category in {"authentication", "technical_error", "payment"}:
        return True
    from app.agents.issue_classifier import extract_bilingual_search_terms

    expanded = f"{message or ''} {' '.join(extract_bilingual_search_terms(message))}".lower()
    words = set(re.findall(r"[a-z0-9_+-]+", expanded))
    return bool(words & _TECH_HINTS)


def _is_web_query(message: str) -> bool:
    from app.agents.issue_classifier import extract_bilingual_search_terms

    expanded = f"{message or ''} {' '.join(extract_bilingual_search_terms(message))}".lower()
    words = set(re.findall(r"[a-z0-9_+-]+", expanded))
    return bool(words & _WEB_HINTS)


class ResearchedResource(BaseModel):
    source: str
    title: str
    snippet: str
    url: str | None = None
    resource_type: str = "reference"
    authority: str = "reference"  # official_manufacturer | authorized_retailer | encyclopedia | tech_news | community
    retrieved_at: str | None = None
    observed_prices: List[str] = Field(default_factory=list)
    availability_signal: str | None = None


class ResearchBundle(BaseModel):
    query: str = ""
    resources: List[ResearchedResource] = Field(default_factory=list)
    external_attempted: bool = False
    live_product_verified: bool = False
    retrieved_at: str | None = None
    sources_checked: List[str] = Field(default_factory=list)
    errors: List[str] = Field(default_factory=list)

    def to_prompt_context(self) -> str:
        if not self.resources:
            if self.external_attempted:
                return (
                    f"LIVE SEARCH STATUS: Executed at {self.retrieved_at or 'now'} checking {', '.join(self.sources_checked) or 'external sources'}, "
                    "but NO live India price or purchase listing could be verified right now. "
                    "Do NOT invent any price, stock status, or order URL; explain clearly what could not be verified "
                    "(including distinguishing unannounced/unreleased products from unavailable items)."
                )
            return "No external live search was executed for this message. Do NOT pretend live research happened or invent prices/URLs."

        lines: list[str] = [f"RETRIEVED AT (UTC): {self.retrieved_at or 'just now'}"]
        q_tokens = [t.lower() for t in re.findall(r"[A-Za-z0-9]{2,}", self.query or "") if t.lower() not in {"india", "price", "official", "store", "buy"}]
        combined_text = " ".join(f"{r.title} {r.snippet}".lower() for r in self.resources)
        missing_tokens = [t for t in q_tokens if t.isdigit() and t not in combined_text]
        if missing_tokens:
            lines.append(
                f"STATUS NOTE: Retrieved web/official sources do NOT confirm an announced or released product matching '{self.query}' "
                f"(identifier(s) {', '.join(missing_tokens)} absent from live listings). "
                "Do NOT describe the model as already released, available, or currently sold; clearly distinguish unannounced/unreleased vs unavailable."
            )
        for idx, res in enumerate(self.resources, start=1):
            url_part = f" | URL: {res.url}" if res.url else ""
            price_part = f" | Observed Prices: {', '.join(res.observed_prices)}" if res.observed_prices else ""
            avail_part = f" | Status Signal: {res.availability_signal}" if res.availability_signal else ""
            lines.append(
                f"{idx}. [{res.source} | {res.authority} | {res.resource_type}] {res.title}{url_part}{price_part}{avail_part}\n"
                f"   Summary: {res.snippet}"
            )
        return "\n".join(lines)


class ResourceResearcher:
    """Fetches and normalizes multi-source reference context with tight timeouts and short TTL caching."""

    def __init__(self, settings: Settings | None = None, cache_ttl_seconds: float = 300.0):
        self._settings = settings or get_settings()
        self._cache_ttl_seconds = cache_ttl_seconds
        self._cache: dict[tuple[str, bool, bool], tuple[float, ResearchBundle]] = {}

    def _get_cached(self, key: tuple[str, bool, bool]) -> ResearchBundle | None:
        hit = self._cache.get(key)
        if not hit:
            return None
        expires_at, bundle = hit
        if time.monotonic() > expires_at:
            self._cache.pop(key, None)
            return None
        return bundle

    def _set_cached(self, key: tuple[str, bool, bool], bundle: ResearchBundle) -> None:
        if len(self._cache) >= 128:
            oldest = next(iter(self._cache))
            self._cache.pop(oldest, None)
        self._cache[key] = (time.monotonic() + self._cache_ttl_seconds, bundle)

    @staticmethod
    def _parse_wikipedia_search(payload: dict[str, Any]) -> list[ResearchedResource]:
        items = payload.get("query", {}).get("search", []) or []
        out: list[ResearchedResource] = []
        for item in items[:2]:
            title = str(item.get("title") or "").strip()
            snippet = _strip_html(str(item.get("snippet") or ""))
            if not title or not snippet:
                continue
            out.append(
                ResearchedResource(
                    source="Wikipedia",
                    title=title,
                    snippet=snippet[:360],
                    url=f"https://en.wikipedia.org/wiki/{quote(title.replace(' ', '_'))}",
                    resource_type="encyclopedia",
                )
            )
        return out

    @staticmethod
    def _parse_duckduckgo(payload: dict[str, Any], query: str) -> list[ResearchedResource]:
        out: list[ResearchedResource] = []
        abstract = _strip_html(str(payload.get("AbstractText") or ""))
        heading = str(payload.get("Heading") or "").strip() or query
        abstract_url = str(payload.get("AbstractURL") or "").strip() or None
        if abstract:
            out.append(
                ResearchedResource(
                    source="DuckDuckGo Instant Answer",
                    title=heading,
                    snippet=abstract[:380],
                    url=abstract_url,
                    resource_type="knowledge_graph",
                )
            )
        for topic in (payload.get("RelatedTopics") or [])[:2]:
            if isinstance(topic, dict) and topic.get("Text"):
                text = _strip_html(str(topic.get("Text") or ""))
                first_url = str(topic.get("FirstURL") or "").strip() or None
                if text:
                    out.append(
                        ResearchedResource(
                            source="DuckDuckGo Related",
                            title=text.split(" - ")[0][:90],
                            snippet=text[:300],
                            url=first_url,
                            resource_type="related_topic",
                        )
                    )
        return out[:2]

    @staticmethod
    def _parse_stackoverflow(payload: dict[str, Any]) -> list[ResearchedResource]:
        items = payload.get("items", []) or []
        out: list[ResearchedResource] = []
        for item in items[:2]:
            title = _strip_html(str(item.get("title") or ""))
            link = str(item.get("link") or "").strip() or None
            tags = ", ".join(str(t) for t in (item.get("tags") or [])[:4])
            score = item.get("score", 0)
            answers = item.get("answer_count", 0)
            if not title:
                continue
            out.append(
                ResearchedResource(
                    source="Stack Overflow",
                    title=title,
                    snippet=f"Accepted Q&A (score: {score}, answers: {answers}, tags: {tags or 'general'}).",
                    url=link,
                    resource_type="developer_qa",
                )
            )
        return out

    @staticmethod
    def _parse_mdn(payload: dict[str, Any]) -> list[ResearchedResource]:
        docs = payload.get("documents", []) or []
        out: list[ResearchedResource] = []
        for doc in docs[:2]:
            title = str(doc.get("title") or "").strip()
            summary = _strip_html(str(doc.get("summary") or ""))
            mdn_url = str(doc.get("mdn_url") or "").strip()
            if not title or not summary:
                continue
            full_url = f"https://developer.mozilla.org{mdn_url}" if mdn_url.startswith("/") else (mdn_url or None)
            out.append(
                ResearchedResource(
                    source="MDN Web Docs",
                    title=title,
                    snippet=summary[:340],
                    url=full_url,
                    resource_type="official_docs",
                )
            )
        return out

    @staticmethod
    def _deduplicate(resources: list[ResearchedResource], limit: int = 6) -> list[ResearchedResource]:
        seen: set[str] = set()
        unique: list[ResearchedResource] = []
        for res in resources:
            key = (res.url or f"{res.source}:{res.title}").lower()
            if key in seen:
                continue
            seen.add(key)
            unique.append(res)
            if len(unique) >= limit:
                break
        return unique

    @staticmethod
    def _classify_domain_authority(url: str | None) -> str:
        if not url:
            return "reference"
        host = urlparse(url).netloc.lower()
        if any(dom in host for dom in _OFFICIAL_DOMAINS):
            return "official_manufacturer"
        if any(dom in host for dom in _AUTHORIZED_RETAILERS_IN):
            return "authorized_retailer"
        if any(dom in host for dom in ("wikipedia.org", "developer.mozilla.org")):
            return "encyclopedia"
        return "tech_or_retail_web"

    @staticmethod
    def _extract_availability_signal(text: str) -> str | None:
        low = (text or "").lower()
        if any(k in low for k in ("rumor", "rumour", "not yet announced", "unannounced", "expected launch", "leaks")):
            return "unannounced_or_rumored"
        if any(k in low for k in ("discontinued", "no longer available", "end of life")):
            return "discontinued"
        if any(k in low for k in ("out of stock", "currently unavailable", "sold out")):
            return "currently_unavailable"
        if any(k in low for k in ("pre-order", "preorder", "coming soon")):
            return "coming_soon_or_preorder"
        if any(k in low for k in ("in stock", "buy now", "add to bag", "order now")):
            return "listed_for_purchase"
        return None

    @classmethod
    def _parse_ddg_html(cls, html_text: str, retrieved_at: str) -> list[ResearchedResource]:
        out: list[ResearchedResource] = []
        blocks = re.findall(
            r'<a[^>]+class="[^"]*result__a[^"]*"[^>]+href="([^"]+)"[^>]*>(.*?)</a>.*?'
            r'(?:<a[^>]+class="[^"]*result__snippet[^"]*"[^>]*>(.*?)</a>|<div[^>]+class="[^"]*result__snippet[^"]*"[^>]*>(.*?)</div>)',
            html_text or "",
            re.DOTALL | re.IGNORECASE,
        )
        for raw_href, raw_title, s1, s2 in blocks[:6]:
            href = unescape(raw_href).strip()
            if "uddg=" in href:
                parsed = parse_qs(urlparse(href).query)
                if parsed.get("uddg"):
                    href = unquote(parsed["uddg"][0])
            if href.startswith("//"):
                href = "https:" + href
            if not href.startswith("http"):
                continue
            title = _strip_html(raw_title)
            snippet = _strip_html(s1 or s2)
            if not title:
                continue
            authority = cls._classify_domain_authority(href)
            combined = f"{title} {snippet}"
            prices = list(dict.fromkeys(_PRICE_IN_SNIPPET_RE.findall(combined)))[:3]
            avail = cls._extract_availability_signal(combined)
            out.append(
                ResearchedResource(
                    source="Live Web Search",
                    title=title[:120],
                    snippet=snippet[:360] or title,
                    url=href,
                    resource_type="live_product_search" if authority in {"official_manufacturer", "authorized_retailer"} else "web_result",
                    authority=authority,
                    retrieved_at=retrieved_at,
                    observed_prices=prices,
                    availability_signal=avail,
                )
            )
        # Rank official manufacturer & authorized India retailers first
        rank = {"official_manufacturer": 0, "authorized_retailer": 1, "tech_or_retail_web": 2, "encyclopedia": 3}
        out.sort(key=lambda r: rank.get(r.authority, 4))
        return out[:4]

    def _plan_sources(
        self,
        message: str,
        issue_category: str,
        search_query: str,
        *,
        search_mode: str = "general_reference",
    ) -> list[tuple[str, str, dict[str, Any]]]:
        specs: list[tuple[str, str, dict[str, Any]]] = []
        if search_mode == "product_live":
            live_q = search_query if "india" in search_query.lower() else f"{search_query} India price official store"
            specs.append(("Live Web Search", "https://html.duckduckgo.com/html/", {"q": live_q}))
        specs.extend([
            (
                "Wikipedia",
                "https://en.wikipedia.org/w/api.php",
                {
                    "action": "query",
                    "list": "search",
                    "srsearch": search_query,
                    "srlimit": 2,
                    "format": "json",
                    "utf8": 1,
                },
            ),
            (
                "DuckDuckGo",
                "https://api.duckduckgo.com/",
                {
                    "q": search_query,
                    "format": "json",
                    "no_html": 1,
                    "skip_disambig": 1,
                },
            ),
        ])
        if _is_technical_query(message, issue_category):
            specs.append(
                (
                    "Stack Overflow",
                    "https://api.stackexchange.com/2.3/search/advanced",
                    {
                        "order": "desc",
                        "sort": "relevance",
                        "site": "stackoverflow",
                        "accepted": "True",
                        "pagesize": 2,
                        "q": search_query,
                    },
                )
            )
        if _is_web_query(message):
            specs.append(
                (
                    "MDN Web Docs",
                    "https://developer.mozilla.org/api/v1/search",
                    {"q": search_query, "locale": "en-US"},
                )
            )
        return specs

    def _parse_response(
        self, source_name: str, payload: dict[str, Any] | str, query: str, retrieved_at: str
    ) -> list[ResearchedResource]:
        if source_name == "Live Web Search" and isinstance(payload, str):
            return self._parse_ddg_html(payload, retrieved_at)
        if isinstance(payload, dict):
            if source_name == "Wikipedia":
                return self._parse_wikipedia_search(payload)
            if source_name == "DuckDuckGo":
                return self._parse_duckduckgo(payload, query)
            if source_name == "Stack Overflow":
                return self._parse_stackoverflow(payload)
            if source_name == "MDN Web Docs":
                return self._parse_mdn(payload)
        return []

    async def aresearch(
        self,
        *,
        message: str,
        issue_category: str = "general_inquiry",
        search_mode: str = "general_reference",
        search_query_override: str | None = None,
    ) -> ResearchBundle:
        search_query = (search_query_override or "").strip() or _extract_search_query(message)
        now_iso = datetime.now(timezone.utc).isoformat()
        if not self._settings.enable_external_research or (
            not search_query_override and _should_skip_research(message, search_query)
        ):
            return ResearchBundle(query=search_query, external_attempted=False, retrieved_at=now_iso)

        cache_key = (f"{search_mode}:{search_query.lower()}", _is_technical_query(message, issue_category), _is_web_query(message))
        cached = self._get_cached(cache_key)
        if cached is not None:
            return cached

        specs = self._plan_sources(message, issue_category, search_query, search_mode=search_mode)
        timeout = httpx.Timeout(self._settings.research_timeout_seconds)
        resources: list[ResearchedResource] = []
        errors: list[str] = []
        sources_checked = [name for name, _, _ in specs]

        async def _fetch_one(client: httpx.AsyncClient, name: str, url: str, params: dict[str, Any]) -> list[ResearchedResource]:
            hdrs = (
                {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) RecallDesk/1.0", "Accept": "text/html"}
                if name == "Live Web Search"
                else {"User-Agent": _USER_AGENT, "Accept": "application/json"}
            )
            resp = await client.get(url, params=params, headers=hdrs)
            resp.raise_for_status()
            if name == "Live Web Search":
                return self._parse_response(name, resp.text, search_query, now_iso)
            data = resp.json()
            if not isinstance(data, dict):
                return []
            return self._parse_response(name, data, search_query, now_iso)

        try:
            async with httpx.AsyncClient(
                timeout=timeout,
                headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) RecallDesk/1.0", "Accept": "application/json,text/html"},
                follow_redirects=True,
            ) as client:
                results = await asyncio.gather(
                    *(_fetch_one(client, name, url, params) for name, url, params in specs),
                    return_exceptions=True,
                )
                for (name, _, _), res in zip(specs, results):
                    if isinstance(res, Exception):
                        errors.append(f"{name}: {res.__class__.__name__}")
                    else:
                        resources.extend(res)
        except Exception as exc:
            errors.append(f"research_client: {exc.__class__.__name__}")
            logger.warning(
                "External resource research unavailable",
                extra={"extra_fields": {"error": str(exc)}},
            )

        deduped = self._deduplicate(resources)
        live_verified = any(r.source == "Live Web Search" for r in deduped)
        bundle = ResearchBundle(
            query=search_query,
            resources=deduped,
            external_attempted=True,
            live_product_verified=live_verified,
            retrieved_at=now_iso,
            sources_checked=sources_checked,
            errors=errors,
        )
        if bundle.resources:
            self._set_cached(cache_key, bundle)
        return bundle

    def research_sync(
        self,
        *,
        message: str,
        issue_category: str = "general_inquiry",
        search_mode: str = "general_reference",
        search_query_override: str | None = None,
    ) -> ResearchBundle:
        search_query = (search_query_override or "").strip() or _extract_search_query(message)
        now_iso = datetime.now(timezone.utc).isoformat()
        if not self._settings.enable_external_research or (
            not search_query_override and _should_skip_research(message, search_query)
        ):
            return ResearchBundle(query=search_query, external_attempted=False, retrieved_at=now_iso)

        cache_key = (f"{search_mode}:{search_query.lower()}", _is_technical_query(message, issue_category), _is_web_query(message))
        cached = self._get_cached(cache_key)
        if cached is not None:
            return cached

        specs = self._plan_sources(message, issue_category, search_query, search_mode=search_mode)
        timeout = httpx.Timeout(self._settings.research_timeout_seconds)
        resources: list[ResearchedResource] = []
        errors: list[str] = []
        sources_checked = [name for name, _, _ in specs]

        try:
            with httpx.Client(
                timeout=timeout,
                follow_redirects=True,
            ) as client:
                for name, url, params in specs:
                    try:
                        hdrs = (
                            {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) RecallDesk/1.0", "Accept": "text/html"}
                            if name == "Live Web Search"
                            else {"User-Agent": _USER_AGENT, "Accept": "application/json"}
                        )
                        resp = client.get(url, params=params, headers=hdrs)
                        resp.raise_for_status()
                        if name == "Live Web Search":
                            resources.extend(self._parse_response(name, resp.text, search_query, now_iso))
                        else:
                            data = resp.json()
                            if isinstance(data, dict):
                                resources.extend(self._parse_response(name, data, search_query, now_iso))
                    except Exception as exc:
                        errors.append(f"{name}: {exc.__class__.__name__}")
        except Exception as exc:
            errors.append(f"research_client: {exc.__class__.__name__}")
            logger.warning(
                "External sync resource research unavailable",
                extra={"extra_fields": {"error": str(exc)}},
            )

        deduped = self._deduplicate(resources)
        live_verified = any(r.source == "Live Web Search" for r in deduped)
        bundle = ResearchBundle(
            query=search_query,
            resources=deduped,
            external_attempted=True,
            live_product_verified=live_verified,
            retrieved_at=now_iso,
            sources_checked=sources_checked,
            errors=errors,
        )
        if bundle.resources:
            self._set_cached(cache_key, bundle)
        return bundle
