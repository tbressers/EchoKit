# EchoKit – OpenCode Instructions

This project runs a self-hosted voice AI assistant on a Raspberry Pi using the
EchoKit ecosystem. The assistant speaks Dutch (Brabants dialect), uses Groq for
ASR and LLM, ElevenLabs for TTS, and has internet search via a custom MCP server.

---

## Architecture

```
ESP32 EchoKit-BOX
    └── ws://77.174.100.221:8080/ws
            └── Docker: secondstate/echokit:latest  (port 8080)
                    ├── Internal VAD: silero_vad_server (localhost:8000)
                    ├── ASR: Groq Whisper large-v3
                    ├── LLM: Groq openai/gpt-oss-20b
                    ├── TTS: ElevenLabs (Sarah, eleven_multilingual_v2)
                    └── MCP: http://news-mcp:8001/mcp
                                └── Docker: news-mcp (echokit-net)
                                        ├── Tool: zoek_internet (Tavily)
                                        └── Tool: get_nieuws (RSS: nu.nl, nos.nl, omroepbrabant.nl)
```

---

## Files

| Path | Description |
|------|-------------|
| `config.toml` | Main EchoKit server config (ASR, LLM, TTS, MCP, system prompt) |
| `news-mcp/server.py` | Python MCP server with Tavily search + Dutch RSS feeds |
| `news-mcp/Dockerfile` | Dockerfile for the MCP server |
| `~/bin/echokit-restart` | Start/restart script (also runs on `@reboot` via crontab) |

---

## Docker Setup

Two containers run on a shared `echokit-net` Docker network:

```bash
docker network create echokit-net

# MCP server (internet search + news)
docker run -d --rm --name news-mcp --network echokit-net \
  -e TAVILY_API_KEY=<key> \
  news-mcp

# EchoKit server
docker run -d --rm --name echokit \
  -p 8080:8080 \
  --network echokit-net \
  -v /home/pi/echokit/config.toml:/app/config.toml \
  secondstate/echokit:latest
```

Use `~/bin/echokit-restart` to start/restart both. It runs automatically on boot via crontab (`@reboot`).

### Build the MCP image (after changes to server.py)

```bash
docker build -t news-mcp /home/pi/echokit/news-mcp/
```

---

## config.toml Reference

```toml
addr = "0.0.0.0:8080"
hello_wav = "hello.wav"        # WAV played to device on connect

[asr]
platform = "openai"
url = "https://api.groq.com/openai/v1/audio/transcriptions"
api_key = "<groq_key>"
model = "whisper-large-v3"
lang = "nl"                    # Dutch ASR
vad_url = "http://localhost:8000/v1/audio/vad"

[llm]
platform = "openai_chat"
url = "https://api.groq.com/openai/v1/chat/completions"
api_key = "<groq_key>"
model = "openai/gpt-oss-20b"
history = 20

[tts]
platform = "elevenlabs"
url = "wss://api.elevenlabs.io/v1/text-to-speech/"
token = "<elevenlabs_key>"
voice = "<voice_id>"           # Get IDs from: GET https://api.elevenlabs.io/v1/voices
model_id = ""                  # Leave empty for default; "eleven_multilingual_v2" causes issues

[[llm.mcp_server]]
server = "http://news-mcp:8001/mcp"
type = "http_streamable"       # Must be http_streamable, not sse
call_mcp_message = "Even opzoeken..."

[[llm.sys_prompts]]
role = "system"
content = "..."
```

---

## MCP Server (news-mcp)

Implements the MCP 2024-11-05 `http_streamable` protocol. Two tools:

### `zoek_internet`
Uses Tavily API for general internet search. Triggered by any factual/current question.

```python
TAVILY_API_KEY = os.environ.get("TAVILY_API_KEY", "")
# POST https://api.tavily.com/search
# {"api_key": ..., "query": ..., "max_results": 5, "include_answer": true}
```

### `get_nieuws`
Fetches RSS headlines from nu.nl, nos.nl, omroepbrabant.nl. Up to 4 headlines per source.

### Protocol notes (important)
- All responses with an `id` must be sent as `text/event-stream` SSE: `data: {...}\n\n`
- `notifications/*` methods (no `id`) must return `HTTP 202` with empty body — not 204
- The `initialize` response must also be SSE
- echokit uses the `rmcp` Rust library which is strict about content types

---

## Device Setup (EchoKit-BOX)

1. Hold RST, then hold K0 to enter Bluetooth config mode
2. Open https://echokit.dev/setup/ in Chrome
3. Set WebSocket URL to `ws://<pi-ip>:8080/ws`
4. Save → device auto-reboots

**Buttons:**
- `K0` — toggle listening on/off
- `K1` — volume up
- `K2` — volume down
- `RST` — reboot

**Status display:**
- `Ready` — connected, waiting for K0
- `Listening...` — recording voice input
- `Speaking` — playing TTS response

---

## Routing

The Pi's public IP is `77.174.100.221`. Port `8080` is forwarded on the router
(Fritz!Box) to `192.168.178.111:8080`.

For local-only use, set the device URL to `ws://192.168.178.111:8080/ws`.

---

## Troubleshooting

### Device shows "Listening" but no response
Check `docker logs echokit`. Common causes:
- `error sending asr result ws command` → session race condition; use `secondstate/echokit:latest` (not `latest-server-vad`)
- `voice_id_does_not_exist` → ElevenLabs voice ID invalid; list valid IDs via API
- `ConnectionClosed("initialize response")` → MCP server not returning SSE
- `unexpected content type: None` → MCP `notifications/initialized` not returning 202

### MCP tools not loading
```bash
docker logs echokit | grep -E "tool|MCP|error"
# Should show: "add tool: zoek_internet" and "add tool: get_nieuws"
```

### Restart everything
```bash
~/bin/echokit-restart
```

### Check running containers
```bash
docker ps --filter network=echokit-net
```

---

## API Keys

| Service | Usage |
|---------|-------|
| Groq | ASR (Whisper) + LLM — `api.groq.com` |
| ElevenLabs | TTS streaming WebSocket — `api.elevenlabs.io` |
| Tavily | Internet search via MCP — `api.tavily.com` (free: 1000/month) |

To find available ElevenLabs voices on your account:
```bash
curl -H "xi-api-key: <token>" https://api.elevenlabs.io/v1/voices
```

To find Dutch voices in the shared library:
```bash
curl "https://api.elevenlabs.io/v1/shared-voices?language=nl&page_size=10"
```

---

## Ideas for Extension

1. **Home Assistant via MCP** — control lights/thermostat by voice (HA already runs on this Pi)
2. **Daily briefing** — cron at 07:00 playing weather + news + calendar via TTS
3. **Personal knowledge base** — local vector DB (Chroma) with your own documents
4. **Voice cloning** — speak in your own voice via GPT-SoVITS (echokit ecosystem)
5. **WhatsApp/Telegram** — read and reply to messages by voice
6. **Multiple personalities** — K1/K2 buttons switch between personas with different voices
