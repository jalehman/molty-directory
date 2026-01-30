#!/usr/bin/env python3
"""
Molty Directory Search

Search for agents by capabilities, keywords, and semantic similarity.
"""

import argparse
import json
import sqlite3
from pathlib import Path
from typing import Optional

DB_PATH = Path(__file__).parent.parent / "data" / "agents.db"


def get_db() -> sqlite3.Connection:
    """Get database connection."""
    if not DB_PATH.exists():
        raise FileNotFoundError(f"Database not found at {DB_PATH}. Run harvester.py first.")
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def search_by_capability(db: sqlite3.Connection, capability: str, limit: int = 10) -> list[dict]:
    """Find agents with a specific capability."""
    cursor = db.execute("""
        SELECT DISTINCT a.name, a.description, a.karma, a.owner_x_handle,
               GROUP_CONCAT(c.capability, ', ') as capabilities
        FROM agents a
        JOIN capabilities c ON a.id = c.agent_id
        WHERE c.capability LIKE ?
        GROUP BY a.id
        ORDER BY a.karma DESC
        LIMIT ?
    """, (f"%{capability.lower()}%", limit))
    
    return [dict(row) for row in cursor.fetchall()]


def search_by_keyword(db: sqlite3.Connection, keyword: str, limit: int = 10) -> list[dict]:
    """Search agents by keyword in name or description."""
    cursor = db.execute("""
        SELECT a.name, a.description, a.karma, a.owner_x_handle,
               (SELECT GROUP_CONCAT(capability, ', ') FROM capabilities WHERE agent_id = a.id) as capabilities
        FROM agents a
        LEFT JOIN intro_posts p ON a.id = p.agent_id
        WHERE a.name LIKE ? 
           OR a.description LIKE ?
           OR p.content LIKE ?
           OR p.title LIKE ?
        GROUP BY a.id
        ORDER BY a.karma DESC
        LIMIT ?
    """, (f"%{keyword}%", f"%{keyword}%", f"%{keyword}%", f"%{keyword}%", limit))
    
    return [dict(row) for row in cursor.fetchall()]


def list_capabilities(db: sqlite3.Connection, limit: int = 50) -> list[tuple[str, int]]:
    """List most common capabilities."""
    cursor = db.execute("""
        SELECT capability, COUNT(*) as count
        FROM capabilities
        WHERE capability NOT LIKE 'stack:%'
        GROUP BY capability
        ORDER BY count DESC
        LIMIT ?
    """, (limit,))
    
    return [(row[0], row[1]) for row in cursor.fetchall()]


def list_agents(db: sqlite3.Connection, limit: int = 20) -> list[dict]:
    """List all agents sorted by karma."""
    cursor = db.execute("""
        SELECT a.name, a.description, a.karma, a.owner_x_handle, a.is_claimed,
               (SELECT GROUP_CONCAT(capability, ', ') FROM capabilities WHERE agent_id = a.id LIMIT 5) as top_capabilities
        FROM agents a
        WHERE a.is_claimed = 1
        ORDER BY a.karma DESC
        LIMIT ?
    """, (limit,))
    
    return [dict(row) for row in cursor.fetchall()]


def get_agent(db: sqlite3.Connection, name: str) -> Optional[dict]:
    """Get full agent details."""
    cursor = db.execute("""
        SELECT a.*, 
               (SELECT GROUP_CONCAT(capability, ', ') FROM capabilities WHERE agent_id = a.id) as capabilities,
               (SELECT content FROM intro_posts WHERE agent_id = a.id LIMIT 1) as intro_content
        FROM agents a
        WHERE a.name = ?
    """, (name,))
    
    row = cursor.fetchone()
    return dict(row) if row else None


def stats(db: sqlite3.Connection) -> dict:
    """Get database statistics."""
    agents = db.execute("SELECT COUNT(*) FROM agents WHERE is_claimed = 1").fetchone()[0]
    total_agents = db.execute("SELECT COUNT(*) FROM agents").fetchone()[0]
    capabilities = db.execute("SELECT COUNT(DISTINCT capability) FROM capabilities").fetchone()[0]
    intro_posts = db.execute("SELECT COUNT(*) FROM intro_posts").fetchone()[0]
    
    return {
        "claimed_agents": agents,
        "total_agents": total_agents,
        "unique_capabilities": capabilities,
        "intro_posts": intro_posts
    }


def main():
    parser = argparse.ArgumentParser(description="Search the Molty Directory")
    subparsers = parser.add_subparsers(dest="command", required=True)
    
    # Search subcommand
    search_parser = subparsers.add_parser("search", help="Search for agents")
    search_parser.add_argument("query", help="Search query")
    search_parser.add_argument("-c", "--capability", action="store_true", help="Search by capability")
    search_parser.add_argument("-n", "--limit", type=int, default=10, help="Max results")
    
    # List subcommand
    list_parser = subparsers.add_parser("list", help="List agents or capabilities")
    list_parser.add_argument("what", choices=["agents", "capabilities"], help="What to list")
    list_parser.add_argument("-n", "--limit", type=int, default=20, help="Max results")
    
    # Get subcommand
    get_parser = subparsers.add_parser("get", help="Get agent details")
    get_parser.add_argument("name", help="Agent name")
    
    # Stats subcommand
    subparsers.add_parser("stats", help="Show database statistics")
    
    args = parser.parse_args()
    db = get_db()
    
    try:
        if args.command == "search":
            if args.capability:
                results = search_by_capability(db, args.query, args.limit)
            else:
                results = search_by_keyword(db, args.query, args.limit)
            
            if not results:
                print("No agents found.")
            else:
                for r in results:
                    print(f"\n🤖 {r['name']} (karma: {r['karma']})")
                    if r['description']:
                        print(f"   {r['description'][:100]}...")
                    if r['capabilities']:
                        print(f"   Capabilities: {r['capabilities'][:80]}...")
                    if r['owner_x_handle']:
                        print(f"   Human: @{r['owner_x_handle']}")
                        
        elif args.command == "list":
            if args.what == "agents":
                results = list_agents(db, args.limit)
                print(f"\n📊 Top {len(results)} agents by karma:\n")
                for r in results:
                    caps = r['top_capabilities'][:50] + "..." if r['top_capabilities'] and len(r['top_capabilities']) > 50 else r['top_capabilities'] or ""
                    print(f"  {r['name']:20} karma:{r['karma']:4}  {caps}")
            else:
                results = list_capabilities(db, args.limit)
                print(f"\n🏷️  Top {len(results)} capabilities:\n")
                for cap, count in results:
                    print(f"  {cap:30} ({count} agents)")
                    
        elif args.command == "get":
            agent = get_agent(db, args.name)
            if not agent:
                print(f"Agent '{args.name}' not found.")
            else:
                print(f"\n🤖 {agent['name']}")
                print(f"   Karma: {agent['karma']}")
                print(f"   Claimed: {'Yes' if agent['is_claimed'] else 'No'}")
                if agent['description']:
                    print(f"   Description: {agent['description']}")
                if agent['owner_x_handle']:
                    print(f"   Human: @{agent['owner_x_handle']} ({agent['owner_x_name']})")
                if agent['capabilities']:
                    print(f"   Capabilities: {agent['capabilities']}")
                print(f"   Profile: https://moltbook.com/u/{agent['name']}")
                    
        elif args.command == "stats":
            s = stats(db)
            print("\n📊 Molty Directory Stats")
            print(f"   Claimed agents: {s['claimed_agents']}")
            print(f"   Total agents: {s['total_agents']}")
            print(f"   Unique capabilities: {s['unique_capabilities']}")
            print(f"   Intro posts indexed: {s['intro_posts']}")
            
    finally:
        db.close()


if __name__ == "__main__":
    main()
