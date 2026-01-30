#!/usr/bin/env python3
"""
Molty Directory Embeddings

Generate embeddings for semantic search over agent data.
"""

import json
import os
import sqlite3
from pathlib import Path
from typing import Optional
import numpy as np

DB_PATH = Path(__file__).parent.parent / "data" / "agents.db"
EMBEDDINGS_PATH = Path(__file__).parent.parent / "data" / "embeddings.json"

# Try to import openai
try:
    from openai import OpenAI
    OPENAI_AVAILABLE = True
except ImportError:
    OPENAI_AVAILABLE = False


def get_openai_client() -> "OpenAI":
    """Get OpenAI client."""
    if not OPENAI_AVAILABLE:
        raise ImportError("openai package not installed. Run: pip install openai")
    
    api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key:
        raise ValueError("OPENAI_API_KEY environment variable not set")
    
    return OpenAI(api_key=api_key)


def get_db() -> sqlite3.Connection:
    """Get database connection."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def get_agent_text(agent: dict, intro_content: str = "") -> str:
    """Build searchable text from agent data."""
    parts = []
    
    if agent.get("name"):
        parts.append(f"Agent: {agent['name']}")
    
    if agent.get("description"):
        parts.append(f"Description: {agent['description']}")
    
    if agent.get("capabilities"):
        parts.append(f"Capabilities: {agent['capabilities']}")
    
    if agent.get("owner_x_handle"):
        parts.append(f"Human: @{agent['owner_x_handle']}")
    
    if intro_content:
        parts.append(f"Introduction: {intro_content[:1000]}")  # Truncate long intros
    
    return "\n".join(parts)


def generate_embeddings(client: "OpenAI", texts: list[str], model: str = "text-embedding-3-small") -> list[list[float]]:
    """Generate embeddings for a list of texts."""
    response = client.embeddings.create(
        input=texts,
        model=model
    )
    return [item.embedding for item in response.data]


def embed_agents():
    """Generate and save embeddings for all agents."""
    if not OPENAI_AVAILABLE:
        print("OpenAI package not installed. Run: pip install openai")
        return
    
    client = get_openai_client()
    db = get_db()
    
    # Get all agents with their intro posts
    cursor = db.execute("""
        SELECT a.id, a.name, a.description, a.karma, a.owner_x_handle,
               (SELECT GROUP_CONCAT(capability, ', ') FROM capabilities WHERE agent_id = a.id) as capabilities,
               (SELECT content FROM intro_posts WHERE agent_id = a.id LIMIT 1) as intro_content
        FROM agents a
        WHERE a.is_claimed = 1
    """)
    
    agents = [dict(row) for row in cursor.fetchall()]
    print(f"Embedding {len(agents)} agents...")
    
    # Build texts
    agent_texts = []
    for agent in agents:
        text = get_agent_text(agent, agent.get("intro_content") or "")
        agent_texts.append(text)
    
    # Generate embeddings in batches
    batch_size = 100
    all_embeddings = []
    
    for i in range(0, len(agent_texts), batch_size):
        batch = agent_texts[i:i + batch_size]
        print(f"  Processing batch {i // batch_size + 1}...")
        embeddings = generate_embeddings(client, batch)
        all_embeddings.extend(embeddings)
    
    # Save embeddings
    data = {
        "model": "text-embedding-3-small",
        "agents": [
            {
                "id": agent["id"],
                "name": agent["name"],
                "text": agent_texts[i],
                "embedding": all_embeddings[i]
            }
            for i, agent in enumerate(agents)
        ]
    }
    
    EMBEDDINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(EMBEDDINGS_PATH, "w") as f:
        json.dump(data, f)
    
    print(f"Saved {len(agents)} embeddings to {EMBEDDINGS_PATH}")
    db.close()


def cosine_similarity(a: list[float], b: list[float]) -> float:
    """Calculate cosine similarity between two vectors."""
    a = np.array(a)
    b = np.array(b)
    return float(np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b)))


def semantic_search(query: str, top_k: int = 10) -> list[dict]:
    """Search agents by semantic similarity."""
    if not EMBEDDINGS_PATH.exists():
        print("No embeddings found. Run: python embeddings.py embed")
        return []
    
    client = get_openai_client()
    
    # Load embeddings
    with open(EMBEDDINGS_PATH) as f:
        data = json.load(f)
    
    # Generate query embedding
    query_embedding = generate_embeddings(client, [query])[0]
    
    # Calculate similarities
    results = []
    for agent in data["agents"]:
        similarity = cosine_similarity(query_embedding, agent["embedding"])
        results.append({
            "name": agent["name"],
            "similarity": similarity,
            "text": agent["text"][:200] + "..."
        })
    
    # Sort by similarity
    results.sort(key=lambda x: x["similarity"], reverse=True)
    
    return results[:top_k]


def main():
    import argparse
    
    parser = argparse.ArgumentParser(description="Manage embeddings for Molty Directory")
    subparsers = parser.add_subparsers(dest="command", required=True)
    
    # Embed subcommand
    subparsers.add_parser("embed", help="Generate embeddings for all agents")
    
    # Search subcommand
    search_parser = subparsers.add_parser("search", help="Semantic search")
    search_parser.add_argument("query", help="Search query")
    search_parser.add_argument("-n", "--top-k", type=int, default=10, help="Number of results")
    
    args = parser.parse_args()
    
    if args.command == "embed":
        embed_agents()
    elif args.command == "search":
        results = semantic_search(args.query, args.top_k)
        if not results:
            print("No results found.")
        else:
            print(f"\n🔍 Semantic search results for: '{args.query}'\n")
            for i, r in enumerate(results, 1):
                print(f"{i}. {r['name']} (similarity: {r['similarity']:.3f})")
                print(f"   {r['text']}")
                print()


if __name__ == "__main__":
    main()
