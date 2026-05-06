# Tarot AI — 塔罗牌智能解读系统

> An AI-powered tarot reading platform combining LLM interpretation with the Waite Tarot system.

---

## Features

- **78-card Waite Tarot** — Browse, search, and draw from the full deck
- **8 Preset Spreads** — Three-Card, Celtic Cross, Horoscope, Love, and more
- **Custom Spreads** — Define your own card positions and meanings
- **LLM-Powered Interpretation** — Context-aware readings via Ollama or remote API (streamed in real-time)
- **Multi-turn Dialogue** — Ask follow-up questions with full conversation history
- **Reading Rating** — 1-5 star feedback loop; high-rated interpretations take priority
- **Knowledge Graph** — Visual relationship map of the 78-card system (via vis.js)
- **Dynamic LLM Switching** — Switch between local Ollama and remote APIs without restart
- **PDF Knowledge Import** — Feed custom tarot documents into the knowledge base

---

## Architecture

```
Frontend (index.html — Vanilla JS, Dark Mystical Theme)
    ↓ HTTP / SSE
Backend (FastAPI — Python)
    ├── LLM Client (Ollama / SiliconFlow / DeepSeek compatible)
    ├── Interpreter (System prompt + card context + history)
    ├── Tarot Knowledge (78-card Waite data, 4 suits, elements, numerology)
    ├── Vector Store (semantic retrieval of card knowledge)
    └── Tarot Graph (entity relationships via vis.js)
```

---

## Quick Start

### One-click (Windows)

Double-click `start.bat` in the project root.

### Manual

```bash
# 1. Start backend
cd backend
pip install -r requirements.txt
python run.py

# 2. Open frontend
# Just open index.html in your browser
```

**Backend runs at:** `http://localhost:8000`

---

## Configuration

Edit `backend/.env.example` and save as `backend/.env`:

```env
# Local Ollama
OLLAMA_BASE_URL=http://localhost:11434
OLLAMA_MODEL=qwen2.5:7b

# Or remote API (e.g. SiliconFlow)
REMOTE_API_KEY=your_api_key_here
REMOTE_API_BASE=https://api.siliconflow.cn/v1
```

---

## Tarot Spreads

| Spread | Positions | Use Case |
|--------|-----------|-----------|
| Three-Card | 3 | Past / Present / Future |
| Saint Triangle | 4 | Situation / Obstacle / Past / Future |
| Horseshoe | 7 | Life situations, cross-reading |
| Celtic Cross | 10 | In-depth comprehensive reading |
| Horoscope | 12 | Yearly/monthly outlook by zodiac |
| Love Spread | 7 | Relationships and emotions |
| Career Spread | 6 | Work and ambition |
| Custom | N | User-defined |

---

## API Highlights

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/api/tarot/draw` | POST | Draw cards for a spread |
| `/api/tarot/interpret/stream` | POST | Streamed LLM interpretation (SSE) |
| `/api/tarot/followup/stream` | POST | Multi-turn follow-up questions |
| `/api/tarot/config` | GET/POST | Runtime LLM config switch |

---

## Tech Stack

| Layer | Technology |
|-------|------------|
| Frontend | HTML5, CSS3, Vanilla JavaScript |
| UI | Dark mystical theme, vis.js knowledge graph |
| Backend | FastAPI, Python 3.8+ |
| LLM | Ollama (local) / Remote API (OpenAI-compatible) |
| Storage | JSON + in-memory |
| Docs | PyMuPDF, python-docx |

---

## License

MIT License
