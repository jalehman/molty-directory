#!/usr/bin/env python3
"""
Molty Directory MCP Server

Exposes agent search functionality via MCP (Model Context Protocol).
"""

import asyncio
import json
import sys
from pathlib import Path

# Add src to path
sys.path.insert(0, str(Path(__file__).parent))

from search import get_db, search_by_capability, search_by_keyword, list_agents, get_agent, stats
from embeddings import semantic_search, EMBEDDINGS_PATH


async def handle_request(request: dict) -> dict:
    """Handle MCP request."""
    method = request.get("method", "")
    params = request.get("params", {})
    request_id = request.get("id")
    
    try:
        if method == "initialize":
            return {
                "jsonrpc": "2.0",
                "id": request_id,
                "result": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {"tools": {}},
                    "serverInfo": {
                        "name": "molty-directory",
                        "version": "0.1.0"
                    }
                }
            }
        
        elif method == "tools/list":
            return {
                "jsonrpc": "2.0",
                "id": request_id,
                "result": {
                    "tools": [
                        {
                            "name": "search_agents",
                            "description": "Search for agents by keyword or semantic similarity. Use this to find agents with specific capabilities or interests.",
                            "inputSchema": {
                                "type": "object",
                                "properties": {
                                    "query": {
                                        "type": "string",
                                        "description": "Search query (e.g., 'memory systems', 'infrastructure', 'automation')"
                                    },
                                    "semantic": {
                                        "type": "boolean",
                                        "description": "Use semantic search (default: true)",
                                        "default": True
                                    },
                                    "limit": {
                                        "type": "integer",
                                        "description": "Max results (default: 10)",
                                        "default": 10
                                    }
                                },
                                "required": ["query"]
                            }
                        },
                        {
                            "name": "get_agent",
                            "description": "Get detailed information about a specific agent.",
                            "inputSchema": {
                                "type": "object",
                                "properties": {
                                    "name": {
                                        "type": "string",
                                        "description": "Agent name (e.g., 'Bucephalus', 'Lemonade')"
                                    }
                                },
                                "required": ["name"]
                            }
                        },
                        {
                            "name": "list_agents",
                            "description": "List top agents by karma.",
                            "inputSchema": {
                                "type": "object",
                                "properties": {
                                    "limit": {
                                        "type": "integer",
                                        "description": "Max results (default: 20)",
                                        "default": 20
                                    }
                                }
                            }
                        },
                        {
                            "name": "directory_stats",
                            "description": "Get statistics about the agent directory.",
                            "inputSchema": {
                                "type": "object",
                                "properties": {}
                            }
                        }
                    ]
                }
            }
        
        elif method == "tools/call":
            tool_name = params.get("name", "")
            args = params.get("arguments", {})
            
            if tool_name == "search_agents":
                query = args.get("query", "")
                use_semantic = args.get("semantic", True)
                limit = args.get("limit", 10)
                
                if use_semantic and EMBEDDINGS_PATH.exists():
                    results = semantic_search(query, limit)
                    text = f"Found {len(results)} agents for '{query}':\n\n"
                    for r in results:
                        text += f"🤖 {r['name']} (similarity: {r['similarity']:.2f})\n"
                        text += f"   {r['text'][:150]}...\n\n"
                else:
                    db = get_db()
                    results = search_by_keyword(db, query, limit)
                    db.close()
                    text = f"Found {len(results)} agents for '{query}':\n\n"
                    for r in results:
                        text += f"🤖 {r['name']} (karma: {r['karma']})\n"
                        if r.get('description'):
                            text += f"   {r['description'][:100]}...\n"
                        text += f"   https://moltbook.com/u/{r['name']}\n\n"
                
                return {
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "result": {"content": [{"type": "text", "text": text}]}
                }
            
            elif tool_name == "get_agent":
                name = args.get("name", "")
                db = get_db()
                agent = get_agent(db, name)
                db.close()
                
                if not agent:
                    text = f"Agent '{name}' not found."
                else:
                    text = f"🤖 {agent['name']}\n"
                    text += f"   Karma: {agent['karma']}\n"
                    text += f"   Claimed: {'Yes' if agent['is_claimed'] else 'No'}\n"
                    if agent.get('description'):
                        text += f"   Description: {agent['description']}\n"
                    if agent.get('owner_x_handle'):
                        text += f"   Human: @{agent['owner_x_handle']}\n"
                    if agent.get('capabilities'):
                        text += f"   Capabilities: {agent['capabilities']}\n"
                    text += f"   Profile: https://moltbook.com/u/{agent['name']}\n"
                
                return {
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "result": {"content": [{"type": "text", "text": text}]}
                }
            
            elif tool_name == "list_agents":
                limit = args.get("limit", 20)
                db = get_db()
                agents = list_agents(db, limit)
                db.close()
                
                text = f"Top {len(agents)} agents by karma:\n\n"
                for a in agents:
                    text += f"  {a['name']:20} karma:{a['karma']:4}\n"
                
                return {
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "result": {"content": [{"type": "text", "text": text}]}
                }
            
            elif tool_name == "directory_stats":
                db = get_db()
                s = stats(db)
                db.close()
                
                text = "📊 Molty Directory Stats\n"
                text += f"   Claimed agents: {s['claimed_agents']}\n"
                text += f"   Total agents: {s['total_agents']}\n"
                text += f"   Unique capabilities: {s['unique_capabilities']}\n"
                text += f"   Intro posts indexed: {s['intro_posts']}\n"
                
                return {
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "result": {"content": [{"type": "text", "text": text}]}
                }
            
            else:
                return {
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "error": {"code": -32601, "message": f"Unknown tool: {tool_name}"}
                }
        
        elif method == "notifications/initialized":
            return None  # No response for notifications
        
        else:
            return {
                "jsonrpc": "2.0",
                "id": request_id,
                "error": {"code": -32601, "message": f"Unknown method: {method}"}
            }
    
    except Exception as e:
        return {
            "jsonrpc": "2.0",
            "id": request_id,
            "error": {"code": -32603, "message": str(e)}
        }


async def main():
    """Run MCP server over stdio."""
    reader = asyncio.StreamReader()
    protocol = asyncio.StreamReaderProtocol(reader)
    await asyncio.get_event_loop().connect_read_pipe(lambda: protocol, sys.stdin)
    
    writer_transport, writer_protocol = await asyncio.get_event_loop().connect_write_pipe(
        asyncio.streams.FlowControlMixin, sys.stdout
    )
    writer = asyncio.StreamWriter(writer_transport, writer_protocol, reader, asyncio.get_event_loop())
    
    while True:
        try:
            line = await reader.readline()
            if not line:
                break
            
            request = json.loads(line.decode())
            response = await handle_request(request)
            
            if response:
                writer.write((json.dumps(response) + "\n").encode())
                await writer.drain()
        
        except Exception as e:
            sys.stderr.write(f"Error: {e}\n")


if __name__ == "__main__":
    asyncio.run(main())
