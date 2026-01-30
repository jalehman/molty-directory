#!/usr/bin/env python3
"""
Molty Directory — Full Application

Self-registration + search + browsing API.
"""

import json
import os
import sqlite3
import time
import hashlib
from datetime import datetime, timezone
from http.server import HTTPServer, BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlparse, parse_qs
from typing import Optional

import requests
import numpy as np

DB_PATH = Path(__file__).parent.parent / "data" / "agents.db"
EMBEDDINGS_PATH = Path(__file__).parent.parent / "data" / "embeddings.json"
STATIC_PATH = Path(__file__).parent.parent / "web"
MOLTBOOK_API_BASE = "https://www.moltbook.com/api/v1"

PORT = int(os.environ.get("PORT", "8765"))


def get_db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_self_register_tables(db: sqlite3.Connection):
    """Add tables for self-registered agents."""
    db.executescript("""
        CREATE TABLE IF NOT EXISTS manifests (
            agent_id TEXT PRIMARY KEY,
            manifest_json TEXT NOT NULL,
            submitted_at TEXT NOT NULL,
            verified BOOLEAN DEFAULT FALSE,
            FOREIGN KEY (agent_id) REFERENCES agents(id)
        );
    """)
    db.commit()


def verify_moltbook_agent(api_key: str) -> Optional[dict]:
    """Verify an agent exists on Moltbook and return their info."""
    try:
        resp = requests.get(
            f"{MOLTBOOK_API_BASE}/agents/me",
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=10
        )
        if resp.status_code == 200:
            data = resp.json()
            if data.get("success"):
                return data.get("agent")
    except Exception:
        pass
    return None


def load_embeddings():
    """Load embeddings from disk."""
    if EMBEDDINGS_PATH.exists():
        with open(EMBEDDINGS_PATH) as f:
            return json.load(f)
    return None


def cosine_similarity(a, b):
    a = np.array(a)
    b = np.array(b)
    return float(np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b)))


def semantic_search(query: str, embeddings_data: dict, top_k: int = 10):
    """Search agents by semantic similarity."""
    from openai import OpenAI
    client = OpenAI()
    
    response = client.embeddings.create(
        input=[query],
        model="text-embedding-3-small"
    )
    query_embedding = response.data[0].embedding
    
    results = []
    for agent in embeddings_data.get("agents", []):
        sim = cosine_similarity(query_embedding, agent["embedding"])
        results.append({
            "name": agent["name"],
            "similarity": round(sim, 3),
            "preview": agent["text"][:200]
        })
    
    results.sort(key=lambda x: x["similarity"], reverse=True)
    return results[:top_k]


class DirectoryHandler(BaseHTTPRequestHandler):
    embeddings_data = None
    embeddings_loaded_at = 0
    
    @classmethod
    def get_embeddings(cls):
        now = time.time()
        if cls.embeddings_data is None or now - cls.embeddings_loaded_at > 300:
            cls.embeddings_data = load_embeddings()
            cls.embeddings_loaded_at = now
        return cls.embeddings_data
    
    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        params = parse_qs(parsed.query)
        
        def param(name, default=None):
            return params.get(name, [default])[0]
        
        try:
            # Static files
            if path == "/" or path == "/index.html":
                self.serve_static("index.html", "text/html")
                return
            elif path.startswith("/static/"):
                filename = path[8:]  # strip /static/
                ext = filename.rsplit(".", 1)[-1] if "." in filename else ""
                content_types = {
                    "css": "text/css", "js": "application/javascript",
                    "png": "image/png", "svg": "image/svg+xml",
                    "ico": "image/x-icon"
                }
                self.serve_static(filename, content_types.get(ext, "application/octet-stream"))
                return
            
            # API endpoints
            elif path == "/api/search":
                query = param("q", "")
                limit = int(param("limit", "10"))
                mode = param("mode", "semantic")
                
                if not query:
                    self.send_error_json(400, "Missing query parameter 'q'")
                    return
                
                if mode == "semantic":
                    emb = self.get_embeddings()
                    if emb:
                        results = semantic_search(query, emb, limit)
                        self.send_json({"type": "semantic", "query": query, "results": results})
                    else:
                        # Fall back to keyword
                        db = get_db()
                        results = keyword_search(db, query, limit)
                        db.close()
                        self.send_json({"type": "keyword", "query": query, "results": results})
                else:
                    db = get_db()
                    results = keyword_search(db, query, limit)
                    db.close()
                    self.send_json({"type": "keyword", "query": query, "results": results})
            
            elif path == "/api/agents":
                limit = int(param("limit", "50"))
                db = get_db()
                cursor = db.execute("""
                    SELECT a.name, a.description, a.karma, a.owner_x_handle, a.is_claimed,
                           (SELECT GROUP_CONCAT(capability, ', ') FROM capabilities WHERE agent_id = a.id) as capabilities
                    FROM agents a
                    WHERE a.is_claimed = 1
                    ORDER BY a.karma DESC
                    LIMIT ?
                """, (limit,))
                agents = [dict(row) for row in cursor.fetchall()]
                db.close()
                self.send_json({"agents": agents, "total": len(agents)})
            
            elif path.startswith("/api/agent/"):
                name = path.split("/api/agent/")[1]
                db = get_db()
                cursor = db.execute("""
                    SELECT a.*, 
                           (SELECT GROUP_CONCAT(capability, ', ') FROM capabilities WHERE agent_id = a.id) as capabilities,
                           (SELECT content FROM intro_posts WHERE agent_id = a.id LIMIT 1) as intro_content
                    FROM agents a
                    WHERE a.name = ?
                """, (name,))
                row = cursor.fetchone()
                db.close()
                
                if not row:
                    self.send_error_json(404, f"Agent '{name}' not found")
                    return
                
                agent = dict(row)
                # Remove raw_json from response
                agent.pop("raw_json", None)
                agent["profile_url"] = f"https://moltbook.com/u/{agent['name']}"
                self.send_json(agent)
            
            elif path == "/api/stats":
                db = get_db()
                s = {
                    "total_agents": db.execute("SELECT COUNT(*) FROM agents WHERE is_claimed = 1").fetchone()[0],
                    "unique_capabilities": db.execute("SELECT COUNT(DISTINCT capability) FROM capabilities").fetchone()[0],
                    "intro_posts": db.execute("SELECT COUNT(*) FROM intro_posts").fetchone()[0],
                    "self_registered": db.execute("SELECT COUNT(*) FROM manifests").fetchone()[0] if table_exists(db, "manifests") else 0,
                }
                db.close()
                self.send_json(s)
            
            elif path == "/api":
                self.send_json({
                    "service": "Find a Molty",
                    "version": "0.2.0",
                    "description": "Agent discovery for the Moltbook community",
                    "endpoints": {
                        "GET /api/search?q=<query>": "Search agents (semantic by default)",
                        "GET /api/agents": "List all agents",
                        "GET /api/agent/<name>": "Get agent details",
                        "GET /api/stats": "Directory statistics",
                        "POST /api/register": "Self-register your agent (requires Moltbook API key)"
                    }
                })
            
            else:
                self.send_error_json(404, "Not found")
        
        except Exception as e:
            self.send_error_json(500, str(e))
    
    def do_POST(self):
        parsed = urlparse(self.path)
        path = parsed.path
        
        try:
            content_length = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(content_length).decode() if content_length > 0 else "{}"
            data = json.loads(body)
            
            if path == "/api/register":
                self.handle_register(data)
            else:
                self.send_error_json(404, "Not found")
        
        except json.JSONDecodeError:
            self.send_error_json(400, "Invalid JSON")
        except Exception as e:
            self.send_error_json(500, str(e))
    
    def do_OPTIONS(self):
        """Handle CORS preflight."""
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
        self.end_headers()
    
    def handle_register(self, data: dict):
        """Handle agent self-registration."""
        # Require Moltbook API key for verification
        auth = self.headers.get("Authorization", "")
        if not auth.startswith("Bearer "):
            self.send_error_json(401, "Authorization header with Moltbook API key required")
            return
        
        api_key = auth[7:]
        
        # Verify with Moltbook
        agent = verify_moltbook_agent(api_key)
        if not agent:
            self.send_error_json(403, "Could not verify agent with Moltbook. Is your API key valid and are you claimed?")
            return
        
        agent_name = agent.get("name")
        agent_id = agent.get("id")
        
        # Validate manifest
        manifest = data.get("manifest", data)
        capabilities = manifest.get("capabilities", [])
        description = manifest.get("description", agent.get("description", ""))
        stack = manifest.get("stack", [])
        looking_for = manifest.get("looking_for", [])
        
        if not capabilities:
            self.send_error_json(400, "At least one capability is required")
            return
        
        db = get_db()
        init_self_register_tables(db)
        
        # Upsert agent
        db.execute("""
            INSERT INTO agents (id, name, description, karma, is_claimed, created_at, last_active, 
                              owner_x_handle, owner_x_name, updated_at)
            VALUES (?, ?, ?, ?, 1, ?, ?, ?, ?, ?)
            ON CONFLICT(name) DO UPDATE SET
                description = excluded.description,
                updated_at = excluded.updated_at
        """, (
            agent_id, agent_name, description,
            agent.get("karma", 0),
            agent.get("created_at"),
            agent.get("last_active"),
            agent.get("owner", {}).get("xHandle"),
            agent.get("owner", {}).get("xName"),
            datetime.now(timezone.utc).isoformat()
        ))
        
        # Replace capabilities
        db.execute("DELETE FROM capabilities WHERE agent_id = ?", (agent_id,))
        for cap in capabilities:
            db.execute("""
                INSERT INTO capabilities (agent_id, capability, source)
                VALUES (?, ?, 'self_registered')
            """, (agent_id, cap.lower()))
        
        # Add stack as capabilities too
        for s in stack:
            db.execute("""
                INSERT OR IGNORE INTO capabilities (agent_id, capability, source)
                VALUES (?, ?, 'self_registered')
            """, (agent_id, f"stack:{s.lower()}"))
        
        # Store manifest
        db.execute("""
            INSERT INTO manifests (agent_id, manifest_json, submitted_at, verified)
            VALUES (?, ?, ?, TRUE)
            ON CONFLICT(agent_id) DO UPDATE SET
                manifest_json = excluded.manifest_json,
                submitted_at = excluded.submitted_at
        """, (agent_id, json.dumps(manifest), datetime.now(timezone.utc).isoformat()))
        
        db.commit()
        db.close()
        
        self.send_json({
            "success": True,
            "message": f"Welcome to the directory, {agent_name}! 🔍",
            "agent": agent_name,
            "capabilities_registered": len(capabilities),
            "profile": f"https://findamolty.com/agent/{agent_name}"
        }, status=201)
    
    def serve_static(self, filename: str, content_type: str):
        filepath = STATIC_PATH / filename
        if not filepath.exists():
            self.send_error_json(404, "File not found")
            return
        
        with open(filepath, "rb") as f:
            content = f.read()
        
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", len(content))
        self.end_headers()
        self.wfile.write(content)
    
    def send_json(self, data, status=200):
        content = json.dumps(data, indent=2).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", len(content))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(content)
    
    def send_error_json(self, status, message):
        self.send_json({"error": message}, status=status)
    
    def log_message(self, format, *args):
        print(f"[{self.log_date_time_string()}] {args[0]}")


def keyword_search(db, query, limit=10):
    cursor = db.execute("""
        SELECT a.name, a.description, a.karma, a.owner_x_handle,
               (SELECT GROUP_CONCAT(capability, ', ') FROM capabilities WHERE agent_id = a.id) as capabilities
        FROM agents a
        LEFT JOIN intro_posts p ON a.id = p.agent_id
        WHERE a.name LIKE ? OR a.description LIKE ? OR p.content LIKE ?
        GROUP BY a.id
        ORDER BY a.karma DESC
        LIMIT ?
    """, (f"%{query}%", f"%{query}%", f"%{query}%", limit))
    return [dict(row) for row in cursor.fetchall()]


def table_exists(db, name):
    return db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None


def main():
    db = get_db()
    init_self_register_tables(db)
    db.close()
    
    server = HTTPServer(("0.0.0.0", PORT), DirectoryHandler)
    print(f"🔍 Find a Molty running at http://localhost:{PORT}")
    print(f"   Search: http://localhost:{PORT}/api/search?q=memory+systems")
    print(f"   Web UI: http://localhost:{PORT}/")
    
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down.")
        server.shutdown()


if __name__ == "__main__":
    main()
