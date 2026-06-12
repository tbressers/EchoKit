#!/usr/bin/env python3
"""
MCP HTTP Streamable server met Tavily internet search + Dutch news RSS feeds.
"""

import json
import os
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from html.parser import HTMLParser

TAVILY_API_KEY = os.environ.get("TAVILY_API_KEY", "")

NEWS_SOURCES = {
    "nu.nl":            "https://www.nu.nl/rss/algemeen",
    "nos.nl":           "https://feeds.nos.nl/nosnieuwsalgemeen",
    "omroepbrabant.nl": "https://www.omroepbrabant.nl/rss",
}

TOOLS = [
    {
        "name": "zoek_internet",
        "description": (
            "Zoek actuele informatie op internet via Tavily. "
            "Gebruik dit voor elke vraag waarbij actuele, feitelijke of specifieke informatie nodig is: "
            "nieuws, weer, sport, personen, bedrijven, evenementen, recepten, definities, etc. "
            "Gebruik dit breed — bij twijfel, zoek gewoon."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "De zoekopdracht in het Nederlands of Engels.",
                }
            },
            "required": ["query"],
        },
    },
    {
        "name": "get_nieuws",
        "description": (
            "Haal de laatste nieuwskoppen op van nu.nl, nos.nl en omroepbrabant.nl via RSS. "
            "Gebruik dit als de gebruiker expliciet vraagt naar 'het laatste nieuws' of nieuws van een specifieke bron."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "source": {
                    "type": "string",
                    "description": "Bron: 'nu.nl', 'nos.nl', 'omroepbrabant.nl', of 'alle'.",
                    "enum": ["nu.nl", "nos.nl", "omroepbrabant.nl", "alle"],
                }
            },
            "required": [],
        },
    },
]


# --- Tavily search ---

def tavily_search(query, max_results=5):
    payload = json.dumps({
        "api_key": TAVILY_API_KEY,
        "query": query,
        "max_results": max_results,
        "search_depth": "basic",
        "include_answer": True,
    }).encode()
    req = urllib.request.Request(
        "https://api.tavily.com/search",
        data=payload,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode())
    except Exception as e:
        return f"Zoekfout: {e}"

    parts = []
    if data.get("answer"):
        parts.append(f"Samenvatting: {data['answer']}")
    for r in data.get("results", [])[:max_results]:
        title = r.get("title", "")
        content = r.get("content", "")[:200].strip()
        url = r.get("url", "")
        parts.append(f"- {title}: {content} ({url})")

    return "\n".join(parts) if parts else "Geen resultaten gevonden."


# --- RSS parser ---

class RSSParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.items = []
        self._in_item = False
        self._in_title = False
        self._current_title = ""

    def handle_starttag(self, tag, attrs):
        if tag == "item":
            self._in_item = True
        if tag == "title" and self._in_item:
            self._in_title = True
            self._current_title = ""

    def handle_endtag(self, tag):
        if tag == "item":
            self._in_item = False
        if tag == "title" and self._in_item:
            self._in_title = False
            title = self._current_title.strip().replace("<![CDATA[", "").replace("]]>", "").strip()
            if title:
                self.items.append(title)

    def handle_data(self, data):
        if self._in_title and self._in_item:
            self._current_title += data

    def handle_entityref(self, name):
        entities = {"amp": "&", "lt": "<", "gt": ">", "quot": '"', "apos": "'"}
        if self._in_title and self._in_item:
            self._current_title += entities.get(name, "")

    def handle_charref(self, name):
        if self._in_title and self._in_item:
            try:
                char = chr(int(name[1:], 16) if name.startswith("x") else int(name))
                self._current_title += char
            except Exception:
                pass


def fetch_headlines(source_name, max_items=4):
    url = NEWS_SOURCES[source_name]
    req = urllib.request.Request(url, headers={"User-Agent": "EchoKit-News/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            content = resp.read().decode("utf-8", errors="replace")
    except Exception as e:
        return f"Fout bij ophalen {source_name}: {e}"
    parser = RSSParser()
    parser.feed(content)
    headlines = parser.items[:max_items]
    if not headlines:
        return f"Geen koppen gevonden van {source_name}."
    return "\n".join(f"- {h}" for h in headlines)


def handle_get_nieuws(arguments):
    source = arguments.get("source", "alle") or "alle"
    sources = list(NEWS_SOURCES.keys()) if source == "alle" else [source]
    parts = [f"{s}:\n{fetch_headlines(s)}" for s in sources]
    return "\n\n".join(parts)


# --- MCP protocol ---

def make_jsonrpc(id_, result=None, error=None):
    resp = {"jsonrpc": "2.0", "id": id_}
    if error:
        resp["error"] = error
    else:
        resp["result"] = result
    return resp


class MCPHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.end_headers()
        self.wfile.write(b"EchoKit MCP server\n")

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(length)

        try:
            msg = json.loads(body)
        except Exception:
            self._send_sse({"error": "invalid json"})
            return

        method = msg.get("method", "")
        id_ = msg.get("id")
        params = msg.get("params", {})

        if method.startswith("notifications/"):
            self.send_response(202)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        if method == "initialize":
            result = {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "echokit-mcp", "version": "2.0.0"},
            }
        elif method == "tools/list":
            result = {"tools": TOOLS}
        elif method == "tools/call":
            name = params.get("name")
            arguments = params.get("arguments", {})
            if name == "zoek_internet":
                text = tavily_search(arguments.get("query", ""))
            elif name == "get_nieuws":
                text = handle_get_nieuws(arguments)
            else:
                self._send_sse(make_jsonrpc(id_, error={"code": -32601, "message": f"Unknown tool: {name}"}))
                return
            result = {"content": [{"type": "text", "text": text}], "isError": False}
        else:
            result = {}

        self._send_sse(make_jsonrpc(id_, result=result))

    def _send_sse(self, data):
        body = f"data: {json.dumps(data)}\n\n".encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


if __name__ == "__main__":
    if not TAVILY_API_KEY:
        print("WARNING: TAVILY_API_KEY not set", flush=True)
    server = HTTPServer(("0.0.0.0", 8001), MCPHandler)
    print("EchoKit MCP server listening on :8001", flush=True)
    server.serve_forever()
