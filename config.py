# ══════════════════════════════════════════════════════════════════════════════
#  AXON  ·  Personal AI Agent  ·  config.py
#  Edit this file to personalise Axon's behaviour.
# ══════════════════════════════════════════════════════════════════════════════

# ── Identity ──────────────────────────────────────────────────────────────────
AGENT_NAME  = "Axon"
USER_NAME   = "Arshdeep"

# ── Ollama (local LLM backend) ────────────────────────────────────────────────
OLLAMA_BASE_URL = "http://localhost:11434"
OLLAMA_API_CHAT = f"{OLLAMA_BASE_URL}/api/chat"

# Preferred model order — Axon auto-selects the best one available at runtime.
# Add or reorder to match what you have installed.
MODEL_PREFERENCES = [
    ("llama3.2:latest",  3.5),
    ("qwen3:8b",         7.0),
    ("llama3.1:8b",      7.0),
    ("phi3.5:latest",    3.0),
    ("phi3:latest",      3.0),
    ("tinyllama:latest", 2.0),
]
VISION_MODEL    = "moondream"   # ollama pull moondream
FALLBACK_MODEL  = "llama3.2"

# ── Window ────────────────────────────────────────────────────────────────────
WINDOW_W        = 420
WINDOW_H        = 620
WINDOW_X        = 40
WINDOW_Y        = 60
WINDOW_OPACITY  = 0.97
WINDOW_TOPMOST  = True

# ── Theme ─────────────────────────────────────────────────────────────────────
THEME = {
    # Backgrounds
    "bg":           "#0a0a0a",
    "bg_panel":     "#111111",
    "bg_input":     "#161616",
    "bg_hover":     "#1e1e1e",
    # Text
    "text":         "#e8e8e8",
    "text_dim":     "#555555",
    "text_muted":   "#333333",
    # Accent — electric blue
    "accent":       "#4fc3f7",
    "accent_dim":   "#1a4a60",
    # Status
    "ok":           "#4fc3f7",
    "warn":         "#ff5252",
    "success":      "#69f0ae",
    "pending":      "#ffb300",
    # Message colours
    "user_fg":      "#e8e8e8",
    "agent_fg":     "#4fc3f7",
    "system_fg":    "#444444",
    "action_fg":    "#69f0ae",
    "error_fg":     "#ff5252",
    # Borders / separators
    "border":       "#1e1e1e",
    # Fonts — (family, size [, style])
    "font_ui":      ("Segoe UI", 9),
    "font_ui_bold": ("Segoe UI", 9, "bold"),
    "font_mono":    ("Consolas", 9),
    "font_mono_sm": ("Consolas", 8),
    "font_title":   ("Segoe UI", 12, "bold"),
    "font_label":   ("Segoe UI", 8),
}

# ── Permission gates ──────────────────────────────────────────────────────────
# Any tool whose name contains one of these strings ALWAYS requires explicit
# user approval before execution. Case-insensitive substring match.
REQUIRE_APPROVAL = [
    "browser",      # opening URLs
    "cmd",          # running shell commands
    "file_delete",  # deleting files
    "email",        # sending mail
    "download",     # fetching remote files
    "whatsapp",     # messaging
    "payment",      # financial actions
]

# ── Search ────────────────────────────────────────────────────────────────────
SEARCH_MAX_RESULTS  = 6
SEARCH_FETCH_PAGES  = 2         # how many full pages to read per query
SEARCH_PAGE_CHARS   = 1500      # max chars extracted per page
RESEARCH_CTX_CHARS  = 6000      # max chars fed into the research prompt

# ── Agent loop ────────────────────────────────────────────────────────────────
MAX_HISTORY_TURNS   = 40        # prune conversation after this many user+agent turns
MAX_TOOL_ITERATIONS = 8         # safety cap: max tool calls per single user message
STREAM_RESPONSE     = True      # stream tokens to UI as they arrive

# ── Paths ─────────────────────────────────────────────────────────────────────
import os
DATA_DIR  = os.path.join(os.path.dirname(__file__), "data")
LOG_DIR   = os.path.join(os.path.dirname(__file__), "logs")
