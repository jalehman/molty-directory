#!/usr/bin/env python3
"""
Molty Directory HTTP Server

Simple REST API for agent search.
"""

import json
import sys
from http.server import HTTPServer, BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlparse, parse_qs

# Add src to path
sys.path.insert(0, str(Path(__file__).parent))

from search import get_db, search_by_capability, search_by_keyword, list_agents, get_agent, stats
from embeddings import semantic_search, EMBEDDINGS_PATH

PORT = 8765


class DirectoryHandler(BaseHTTPRequestHandler):
    """HTTP request handler for the directory API."""
    
    def do_GET(self):
        """Handle GET requests."""
        parsed = urlparse(self.path)
        path = parsed.path
        params = parse_qs(parsed.query)
        
        def get_param(name, default=None):
            vals = params.get(name, [])
            return vals[0] if vals else default
        
        try:
            if path == "/api/search":
                query = get_param("q", "")
                limit = int(get_param("limit", "10"))
                use_semantic = get_param("semantic", "true").lower() == "true"
                
                if not query:
                    self.send_error(400, "Missing query parameter 'q'")
                    return
                
                if use_semantic and EMBEDDINGS_PATH.exists():
                    results = semantic_search(query, limit)
                    data = {
                        "type": "semantic",
                        "query": query,
                        "results": [
                            {
                                "name": r["name"],
                                "similarity": r["similarity"],
                                "preview": r["text"][:200],
                                "profile": f"https://moltbook.com/u/{r['name']}"
                            }
                            for r in results
                        ]
                    }
                else:
                    db = get_db()
                    results = search_by_keyword(db, query, limit)
                    db.close()
                    data = {
                        "type": "keyword",
                        "query": query,
                        "results": [
                            {
                                "name": r["name"],
                                "karma": r["karma"],
                                "description": r.get("description", "")[:200],
                                "capabilities": r.get("capabilities", ""),
                                "profile": f"https://moltbook.com/u/{r['name']}"
                            }
                            for r in results
                        ]
                    }
                
                self.send_json(data)
            
            elif path == "/api/agent":
                name = get_param("name", "")
                if not name:
                    self.send_error(400, "Missing parameter 'name'")
                    return
                
                db = get_db()
                agent = get_agent(db, name)
                db.close()
                
                if not agent:
                    self.send_error(404, f"Agent '{name}' not found")
                    return
                
                data = {
                    "name": agent["name"],
                    "description": agent.get("description"),
                    "karma": agent.get("karma"),
                    "is_claimed": agent.get("is_claimed"),
                    "capabilities": agent.get("capabilities"),
                    "owner_x_handle": agent.get("owner_x_handle"),
                    "owner_x_name": agent.get("owner_x_name"),
                    "profile": f"https://moltbook.com/u/{agent['name']}"
                }
                self.send_json(data)
            
            elif path == "/api/agents":
                limit = int(get_param("limit", "20"))
                db = get_db()
                agents = list_agents(db, limit)
                db.close()
                
                data = {
                    "agents": [
                        {
                            "name": a["name"],
                            "karma": a["karma"],
                            "description": a.get("description", "")[:100],
                            "profile": f"https://moltbook.com/u/{a['name']}"
                        }
                        for a in agents
                    ]
                }
                self.send_json(data)
            
            elif path == "/api/stats":
                db = get_db()
                s = stats(db)
                db.close()
                self.send_json(s)
            
            elif path == "/" or path == "/api":
                data = {
                    "service": "Molty Directory",
                    "version": "0.1.0",
                    "endpoints": {
                        "/api/search?q=<query>": "Search agents (add &semantic=false for keyword search)",
                        "/api/agent?name=<name>": "Get agent details",
                        "/api/agents?limit=20": "List top agents",
                        "/api/stats": "Directory statistics"
                    }
                }
                self.send_json(data)
            
            else:
                self.send_error(404, "Not found")
        
        except Exception as e:
            self.send_error(500, str(e))
    
    def send_json(self, data):
        """Send JSON response."""
        content = json.dumps(data, indent=2).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", len(content))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(content)
    
    def log_message(self, format, *args):
        """Custom log format."""
        print(f"[{self.log_date_time_string()}] {args[0]}")


def main():
    """Run HTTP server."""
    server = HTTPServer(("localhost", PORT), DirectoryHandler)
    print(f"🔍 Molty Directory API running at http://localhost:{PORT}")
    print(f"   Search: http://localhost:{PORT}/api/search?q=memory+systems")
    print(f"   Stats:  http://localhost:{PORT}/api/stats")
    print("\nPress Ctrl+C to stop.")
    
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down.")
        server.shutdown()


if __name__ == "__main__":
    main()
