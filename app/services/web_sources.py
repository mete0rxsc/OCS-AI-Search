"""Search provider wire formats. Only pass titles, links and short excerpts to the model."""

from __future__ import annotations

import html
import re
from urllib.parse import quote

import httpx

from app.core.config import Settings

SERPAPI_URL = "https://serpapi.com/search"
DDG_URL = "https://api.duckduckgo.com/"
TAVILY_URL = "https://api.tavily.com/search"
SERPER_URL = "https://google.serper.dev/search"
WIKI_URL = "https://zh.wikipedia.org/w/rest.php/v1/search/page"
CROSSREF_URL = "https://api.crossref.org/works"
USER_AGENT = "OCS-AI-Search/1.0 (https://www.xscnet.cn/)"
SEARCH_TRACE = {"trace_source": "网页搜索"}


def snippets(rows: list[dict]) -> list[str]:
    results = []
    seen = set()
    for row in rows:
        if not isinstance(row, dict):
            continue
        title = row.get("title") or ""
        link = row.get("url") or row.get("link") or ""
        text = next(
            (
                row.get(field)
                for field in ("summary", "snippet", "content", "description", "text")
                if isinstance(row.get(field), str) and row[field].strip()
            ),
            "",
        )
        if not text and not title:
            continue
        ref = f"{title}\n{link}\n{text}".strip()[:1200]
        identity = str(link or ref)
        if identity not in seen:
            seen.add(identity)
            results.append(ref)
    return results


def _plain(text: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", text))


def _instant_rows(data: dict) -> list[dict]:
    rows = []
    for field, link in (
        ("AbstractText", "AbstractURL"),
        ("Answer", ""),
        ("Definition", "DefinitionURL"),
    ):
        text = data.get(field)
        if text:
            rows.append(
                {"title": data.get("Heading"), "url": data.get(link), "snippet": _plain(text)}
            )
    for group in (data.get("Results") or []) + (data.get("RelatedTopics") or []):
        for item in group.get("Topics", [group]):
            if item.get("Text"):
                rows.append({"url": item.get("FirstURL"), "snippet": _plain(item["Text"])})
    return rows


def _wiki_rows(data: dict) -> list[dict]:
    return [
        {
            "title": page["title"],
            "url": "https://zh.wikipedia.org/wiki/" + quote(page["key"]),
            "snippet": _plain(page.get("excerpt") or page.get("description") or ""),
        }
        for page in data["pages"]
    ]


def _paper_rows(data: dict) -> list[dict]:
    return [
        {
            "title": _plain(row["title"][0]),
            "url": row.get("URL", ""),
            "snippet": _plain(row.get("abstract") or ""),
        }
        for row in data["message"]["items"]
        if row.get("title")
    ]


async def query_source(client: httpx.AsyncClient, settings: Settings, title: str) -> list[str]:
    provider = settings.search_provider
    count = settings.search_count
    headers = {}
    options = {}
    if provider == "ddg_instant":
        url = DDG_URL
        options["params"] = {
            "q": title,
            "format": "json",
            "t": "ocs-ai-search",
            "no_html": 1,
            "no_redirect": 1,
        }
    elif provider == "duckduckgo":
        url = SERPAPI_URL
        options["params"] = {
            "engine": "duckduckgo",
            "q": title,
            "m": min(11, count),
            "api_key": settings.serpapi_api_key,
            "output": "json",
        }
    elif provider == "tavily":
        url = TAVILY_URL
        headers["Authorization"] = f"Bearer {settings.tavily_api_key}"
        options["json"] = {"query": title, "search_depth": "basic", "max_results": min(count, 20)}
    elif provider == "wikipedia":
        url = WIKI_URL
        headers["User-Agent"] = USER_AGENT
        options["params"] = {"q": title, "limit": count}
    elif provider == "crossref":
        url = CROSSREF_URL
        options["params"] = {"query": title, "rows": count, "select": "title,URL,abstract"}
    elif provider == "serper":
        url = SERPER_URL
        headers["X-API-KEY"] = settings.serper_api_key
        options["json"] = {"q": title, "num": count}
    elif provider == "custom":
        url = settings.custom_search_url
        key = settings.custom_search_api_key
        fmt = settings.custom_search_format
        if fmt == "serper":
            if key:
                headers["X-API-KEY"] = key
            options["json"] = {"q": title, "num": count}
        else:
            if key:
                headers["Authorization"] = f"Bearer {key}"
            if fmt == "searxng":
                options["params"] = {"q": title, "format": "json"}
            else:
                options["json"] = {"query": title, "count": count}
    else:
        raise ValueError("Unsupported provider")
    method = "GET" if "params" in options else "POST"
    response = await client.request(
        method, url, headers=headers, extensions=SEARCH_TRACE, **options
    )
    response.raise_for_status()
    data = response.json()
    if provider == "ddg_instant":
        return snippets(_instant_rows(data))
    if provider == "wikipedia":
        return snippets(_wiki_rows(data))
    if provider == "crossref":
        return snippets(_paper_rows(data))
    if isinstance(data, dict):
        if data.get("error"):
            raise ValueError("Provider returned an error")
        for field in ("organic_results", "organic", "results"):
            if field in data:
                data = data[field]
                break
    if not isinstance(data, list):
        raise ValueError("Unexpected search response")
    return snippets(data)
