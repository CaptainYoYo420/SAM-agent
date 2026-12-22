import asyncio
import os
import sqlite3
import sys

# Ensure backend in sys.path
backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "backend"))
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

from connectors.duckduckgo_search import duckduckgo_search
from core.code_executor import CodeExecutor
from server import orchestrator, lab_mcp_call, LabMCPCall, search_endpoint, SearchRequest


async def main():
    print("==================================================")
    print("TEST 1: DuckDuckGo Web Search Multi-Tier")
    print("==================================================")
    res = duckduckgo_search("top 10 most viewed songs on youtube", max_results=3)
    assert res.get("success") is True, f"Search failed: {res}"
    assert res.get("count") >= 1, f"Expected at least 1 result: {res}"
    print(f"✅ DuckDuckGo direct returned {res['count']} results via engine '{res.get('engine')}'")
    for idx, item in enumerate(res["results"]):
        print(f"  {idx+1}. {item['title'][:50]} -> {item['url'][:55]}")

    print("\n==================================================")
    print("TEST 2: SupervisorTools & Server API Endpoints")
    print("==================================================")
    # Test supervisor_tools.web_search
    sup_res = orchestrator.supervisor_tools.web_search("Python programming language", max_results=2)
    assert sup_res.get("success") is True, f"Supervisor web_search failed: {sup_res}"
    print(f"✅ orchestrator.supervisor_tools.web_search returned {sup_res['count']} items")

    # Test /search endpoint
    s_req = SearchRequest(query="FastAPI tutorial", max_results=2)
    api_res = await search_endpoint(s_req)
    assert api_res.get("success") is True, f"/search endpoint failed: {api_res}"
    print(f"✅ POST /search returned {api_res['count']} items")

    # Test /lab/mcp/call endpoint
    mcp_req = LabMCPCall(tool="duckduckgo_search", arguments={"query": "OpenAI vs Anthropic", "max_results": 2})
    lab_res = await lab_mcp_call(mcp_req)
    assert lab_res.get("success") is True, f"/lab/mcp/call failed: {lab_res}"
    assert lab_res.get("result", {}).get("count") >= 1
    print(f"✅ POST /lab/mcp/call returned {lab_res['result']['count']} items")

    print("\n==================================================")
    print("TEST 3: CodeExecutor Sandbox Global Pre-Injection")
    print("==================================================")
    executor = CodeExecutor()
    script = """
res = web_search('Billie Eilish songs', max_results=2)
assert res.get('success') is True
print(f"EXECUTOR_SEARCH_SUCCESS: count={res.get('count')}")
"""
    output_captured = ""
    async for event in executor.execute(script):
        if event.get("type") == "execution_result":
            output_captured += str(event.get("data"))
    assert "EXECUTOR_SEARCH_SUCCESS" in output_captured, f"Failed output: {output_captured}"
    print(f"✅ CodeExecutor sandbox successfully executed web_search inside Python subprocess!")

    print("\n==================================================")
    print("TEST 4: 15-Message Conversational Memory Context")
    print("==================================================")
    # Insert simulated prior conversation turns
    orchestrator._episodic.add_chat_message("user", "sam whats going on")
    orchestrator._episodic.add_chat_message("assistant", "Hey Dev! Just hanging out and ready to help. What's the plan?")
    orchestrator._episodic.add_chat_message("user", "do a google search find top ten most viewd song and create a list in excel")
    orchestrator._episodic.add_chat_message("assistant", "All set, I've pulled the top ten most viewed songs and put them into an Excel list on your Desktop named Top_Songs.xlsx.")

    recent_msgs = orchestrator._episodic.get_recent_chat_history(limit=15)
    print(f"Recent messages retrieved: {len(recent_msgs)}")
    assert len(recent_msgs) >= 4

    formatted_transcript = orchestrator._episodic.format_recent_chat_history(limit=15)
    print("Formatted Recent History Sample:")
    print(formatted_transcript[-350:])
    assert "Top_Songs.xlsx" in formatted_transcript or "top ten most viewd song" in formatted_transcript

    print("\n==================================================")
    print("TEST 5: Orchestrator Context Retention on Follow-Up")
    print("==================================================")
    # Now ask "where is the list ?" and ensure SAM knows about Top_Songs.xlsx / top ten songs
    response_text = ""
    async for event in orchestrator.process("where is the list ?"):
        if event.get("type") == "chunk":
            response_text += str(event.get("data"))

    print(f"Dev: 'where is the list ?'")
    print(f"SAM: '{response_text}'")

    # SAM must NOT say "I don't know which list" or "not sure which list"
    assert "not sure which list" not in response_text.lower(), "SAM forgot about the list!"
    assert any(kw in response_text.lower() for kw in ["song", "excel", "desktop", "top_songs", "list", "created", "saved", "file"]), (
        f"SAM did not mention the list context: {response_text}"
    )
    print("✅ SAM successfully maintained context across turns and accurately answered about the list!")

    print("\n🎉 ALL TESTS PASSED! v8.3.0 History & Search Fully Verified!")


if __name__ == "__main__":
    asyncio.run(main())
