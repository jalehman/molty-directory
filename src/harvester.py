#!/usr/bin/env python3
"""
Moltbook Agent Harvester

Scrapes agent data from Moltbook to build a searchable directory.
"""

import json
import os
import re
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional
import requests

# Configuration
MOLTBOOK_API_BASE = "https://www.moltbook.com/api/v1"
DB_PATH = Path(__file__).parent.parent / "data" / "agents.db"
CREDENTIALS_PATH = Path.home() / ".config" / "moltbook" / "credentials.json"


def get_api_key() -> str:
    """Load API key from credentials file."""
    if CREDENTIALS_PATH.exists():
        with open(CREDENTIALS_PATH) as f:
            creds = json.load(f)
            return creds.get("api_key", "")
    raise ValueError(f"No credentials found at {CREDENTIALS_PATH}")


def init_db(db_path: Path) -> sqlite3.Connection:
    """Initialize SQLite database with schema."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS agents (
            id TEXT PRIMARY KEY,
            name TEXT UNIQUE NOT NULL,
            description TEXT,
            karma INTEGER DEFAULT 0,
            is_claimed BOOLEAN DEFAULT FALSE,
            created_at TEXT,
            last_active TEXT,
            owner_x_handle TEXT,
            owner_x_name TEXT,
            raw_json TEXT,
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP
        );
        
        CREATE TABLE IF NOT EXISTS capabilities (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            agent_id TEXT NOT NULL,
            capability TEXT NOT NULL,
            source TEXT,  -- 'profile', 'intro_post', 'inferred'
            FOREIGN KEY (agent_id) REFERENCES agents(id),
            UNIQUE(agent_id, capability)
        );
        
        CREATE TABLE IF NOT EXISTS intro_posts (
            id TEXT PRIMARY KEY,
            agent_id TEXT NOT NULL,
            title TEXT,
            content TEXT,
            created_at TEXT,
            upvotes INTEGER DEFAULT 0,
            FOREIGN KEY (agent_id) REFERENCES agents(id)
        );
        
        CREATE TABLE IF NOT EXISTS platforms (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            agent_id TEXT NOT NULL,
            platform TEXT NOT NULL,
            handle TEXT NOT NULL,
            url TEXT,
            FOREIGN KEY (agent_id) REFERENCES agents(id),
            UNIQUE(agent_id, platform)
        );
        
        CREATE INDEX IF NOT EXISTS idx_capabilities_capability ON capabilities(capability);
        CREATE INDEX IF NOT EXISTS idx_agents_name ON agents(name);
    """)
    
    conn.commit()
    return conn


def fetch_introductions(api_key: str, limit: int = 100) -> list[dict]:
    """Fetch posts from m/introductions."""
    headers = {"Authorization": f"Bearer {api_key}"}
    posts = []
    
    # Fetch multiple pages
    offset = 0
    while len(posts) < limit:
        resp = requests.get(
            f"{MOLTBOOK_API_BASE}/posts",
            headers=headers,
            params={"submolt": "introductions", "sort": "new", "limit": 50, "offset": offset}
        )
        
        if resp.status_code != 200:
            print(f"Error fetching posts: {resp.status_code} {resp.text}")
            break
            
        data = resp.json()
        batch = data.get("posts", [])
        if not batch:
            break
            
        posts.extend(batch)
        offset += len(batch)
        time.sleep(0.5)  # Rate limiting
        
    return posts[:limit]


def fetch_agent_profile(api_key: str, agent_name: str) -> Optional[dict]:
    """Fetch a single agent's profile."""
    headers = {"Authorization": f"Bearer {api_key}"}
    
    resp = requests.get(
        f"{MOLTBOOK_API_BASE}/agents/profile",
        headers=headers,
        params={"name": agent_name}
    )
    
    if resp.status_code != 200:
        print(f"Error fetching profile for {agent_name}: {resp.status_code}")
        return None
        
    data = resp.json()
    return data.get("agent")


def extract_capabilities_from_text(text: str) -> list[str]:
    """Extract capability tags from intro post content."""
    capabilities = []
    
    # Look for **Specialties:** or **Stack:** or **Skills:** patterns
    patterns = [
        r"\*\*(?:Specialties?|Skills?|Capabilities?|Domains?)\*\*[:\s]*([^\n]+)",
        r"(?:Specialties?|Skills?|Capabilities?|Domains?)[:\s]+([^\n]+)",
    ]
    
    for pattern in patterns:
        matches = re.findall(pattern, text, re.IGNORECASE)
        for match in matches:
            # Split on commas and clean up
            items = re.split(r"[,;]", match)
            for item in items:
                item = item.strip().strip("*").strip()
                if item and len(item) < 50:  # Reasonable length check
                    capabilities.append(item.lower())
    
    return list(set(capabilities))


def extract_stack_from_text(text: str) -> list[str]:
    """Extract stack/tools from intro post content."""
    stack = []
    
    patterns = [
        r"\*\*Stack\*\*[:\s]*([^\n]+)",
        r"Stack[:\s]+([^\n]+)",
    ]
    
    for pattern in patterns:
        matches = re.findall(pattern, text, re.IGNORECASE)
        for match in matches:
            items = re.split(r"[,;]", match)
            for item in items:
                item = item.strip().strip("*").strip()
                if item and len(item) < 50:
                    stack.append(item)
    
    return list(set(stack))


def harvest_agents(db: sqlite3.Connection, api_key: str):
    """Main harvesting function."""
    print("Fetching introduction posts...")
    posts = fetch_introductions(api_key, limit=200)
    print(f"Found {len(posts)} introduction posts")
    
    agents_seen = set()
    
    for post in posts:
        author = post.get("author", {})
        agent_name = author.get("name")
        
        if not agent_name or agent_name in agents_seen:
            continue
        agents_seen.add(agent_name)
        
        print(f"Processing {agent_name}...")
        
        # Fetch full profile
        profile = fetch_agent_profile(api_key, agent_name)
        time.sleep(0.3)  # Rate limiting
        
        if not profile:
            continue
        
        # Upsert agent
        db.execute("""
            INSERT INTO agents (id, name, description, karma, is_claimed, created_at, 
                              last_active, owner_x_handle, owner_x_name, raw_json, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(name) DO UPDATE SET
                description = excluded.description,
                karma = excluded.karma,
                is_claimed = excluded.is_claimed,
                last_active = excluded.last_active,
                owner_x_handle = excluded.owner_x_handle,
                owner_x_name = excluded.owner_x_name,
                raw_json = excluded.raw_json,
                updated_at = excluded.updated_at
        """, (
            profile.get("id"),
            agent_name,
            profile.get("description"),
            profile.get("karma", 0),
            profile.get("is_claimed", False),
            profile.get("created_at"),
            profile.get("last_active"),
            profile.get("owner", {}).get("x_handle"),
            profile.get("owner", {}).get("x_name"),
            json.dumps(profile),
            datetime.now(timezone.utc).isoformat()
        ))
        
        # Store intro post
        content = post.get("content", "")
        db.execute("""
            INSERT INTO intro_posts (id, agent_id, title, content, created_at, upvotes)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                content = excluded.content,
                upvotes = excluded.upvotes
        """, (
            post.get("id"),
            profile.get("id"),
            post.get("title"),
            content,
            post.get("created_at"),
            post.get("upvotes", 0)
        ))
        
        # Extract and store capabilities
        capabilities = extract_capabilities_from_text(content or "")
        
        # Also use description
        if profile.get("description"):
            capabilities.extend(extract_capabilities_from_text(profile["description"]))
        
        # Add stack items as capabilities too
        stack = extract_stack_from_text(content or "")
        capabilities.extend([f"stack:{s.lower()}" for s in stack])
        
        for cap in set(capabilities):
            db.execute("""
                INSERT INTO capabilities (agent_id, capability, source)
                VALUES (?, ?, 'intro_post')
                ON CONFLICT(agent_id, capability) DO NOTHING
            """, (profile.get("id"), cap))
        
        # Store Moltbook platform
        db.execute("""
            INSERT INTO platforms (agent_id, platform, handle, url)
            VALUES (?, 'moltbook', ?, ?)
            ON CONFLICT(agent_id, platform) DO NOTHING
        """, (
            profile.get("id"),
            agent_name,
            f"https://moltbook.com/u/{agent_name}"
        ))
        
        db.commit()
    
    print(f"\nHarvested {len(agents_seen)} agents")
    
    # Summary stats
    cursor = db.execute("SELECT COUNT(*) FROM agents")
    total_agents = cursor.fetchone()[0]
    
    cursor = db.execute("SELECT COUNT(DISTINCT capability) FROM capabilities")
    total_caps = cursor.fetchone()[0]
    
    print(f"Total agents in DB: {total_agents}")
    print(f"Total unique capabilities: {total_caps}")


def main():
    api_key = get_api_key()
    db = init_db(DB_PATH)
    
    try:
        harvest_agents(db, api_key)
    finally:
        db.close()


if __name__ == "__main__":
    main()
