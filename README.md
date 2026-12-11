# GraphBot

GraphBot is a stateful, multi-tool AI assistant built with LangGraph, Google Gemini, and Streamlit. Rather than wrapping a single stateless LLM call, it implements an asynchronous agent loop that manages persistent multi-thread conversations, retrieves cross-session user memory, executes external tools over the Model Context Protocol (MCP), searches local PDF documents via FAISS, fetches live web and stock data, and pauses for human confirmation before completing sensitive actions.

**Live Demo:** [graphbot-l6qb4tykwkeeiki8phejg2.streamlit.app](https://graphbot-l6qb4tykwkeeiki8phejg2.streamlit.app/)

---

## Overview

Most prototype chatbots lose context on reload, cannot safely pause mid-execution for user input, and struggle to run asynchronous tool servers inside synchronous web frameworks like Streamlit. GraphBot addresses these issues with a structured `StateGraph` backend:

- **Stateful execution** backed by SQLite checkpointing so every conversation thread is resumable.
- **Clear separation between short-term and long-term memory**, preventing chat history bloat while retaining user profile facts across new sessions.
- **Modular tool orchestration** combining local vector search, external subprocess tools (MCP), live API calls, and Human-in-the-Loop (HITL) approval gates.
- **Cross-platform deployment** running cleanly on Linux (Streamlit Community Cloud) after local development on Windows.

---

## Core Capabilities

### 1. Dual-Tier Memory Architecture
- **Short-Term Memory (Thread Checkpointing):** Uses LangGraph's `AsyncSqliteSaver` connected to `chatbot.db` (via `aiosqlite`). Every superstep in the graph is checkpointed under a unique `thread_id`. Users can create new threads or switch back to earlier conversations from the Streamlit sidebar and pick up where they left off.
- **Long-Term Memory (Cross-Thread Store):** Uses LangGraph's `BaseStore` interface with user-scoped namespaces (`("user", user_id, "details")`). Before each model call, `chat_node` asynchronously queries the store (`store.asearch`) and injects persistent facts about the user directly into the `SystemMessage`. This allows the assistant to remember user context even in brand-new threads.

### 2. Model Context Protocol (MCP) Integration
- Connects to an independent calculator server (`Mcp_server_calculator_tool.py`) over `stdio` transport using `MultiServerMCPClient` from `langchain-mcp-adapters`.
- Offloads deterministic arithmetic operations (such as modulus and multi-step calculations) to an external process instead of relying on LLM mental math.
- Launches the subprocess dynamically with `sys.executable` and `os.path.dirname(__file__)` so it resolves the active virtual environment reliably on both Windows and Linux.

### 3. Document Retrieval (Local RAG)
- Integrates `rag_tool.py`, which queries a pre-built **FAISS** vector index (`faiss_index/`) generated from *The Art of War* (`ArtOfWar.pdf`).
- Loading the saved index directly avoids re-chunking and re-embedding the PDF on every app startup, keeping cold-start latency low on cloud hosting.
- Explicit routing instructions in the system prompt ensure the model only invokes `rag_tool` for document-related questions and does not confuse PDF retrieval with personal user memory.

### 4. Human-in-the-Loop (HITL) Approval Gate
- The `get_stock_price` tool fetches real-time market quotes from the Alpha Vantage API and then triggers LangGraph's `interrupt()` primitive before simulating a share purchase.
- Calling `interrupt()` suspends graph execution and persists the current state to SQLite. The Streamlit frontend surfaces the price and prompts the user to approve or reject (`yes`/`no`). Once the user responds, the graph resumes from the exact paused node to either confirm or cancel the order.

### 5. Live Web Search & Fault Tolerance
- Includes `DuckDuckGoSearchResults` for up-to-date web lookups.
- Model calls are wrapped with `with_retry(stop_after_attempt=3)` to handle transient API errors.
- All tools execute inside `ToolNode(tools, handle_tool_errors=True)` so invalid arguments or runtime tool failures are passed back to the model as structured feedback instead of crashing the Streamlit session.

---

## System Architecture

Streamlit executes user interactions synchronously, while `AsyncSqliteSaver`, `MultiServerMCPClient`, and async LangGraph nodes require an active `asyncio` event loop. To avoid event-loop conflicts across Streamlit reruns, the backend initializes a single daemon thread running a dedicated `asyncio` event loop (`_ASYNC_LOOP`) and schedules all graph coroutines onto it via `asyncio.run_coroutine_threadsafe`.
```mermaid
flowchart TD
    UI["Streamlit Frontend<br/>Thread Switcher, Streaming, HITL UI"] --> Bridge["Background Async Event Loop Thread"]
    Bridge --> Graph["LangGraph Async StateGraph"]

    Graph --> ChatNode["chat_node<br/>Gemini LLM + Retry Policy"]
    LTM[("Long-Term Store<br/>BaseStore Namespace")] -->|"Injected into SystemMessage"| ChatNode
    Graph -->|"Save Checkpoint"| SQLite[("SQLite Checkpointer<br/>chatbot.db")]
    SQLite -->|"Resume State"| Graph

    ChatNode -->|"Tool Call"| ToolNode["ToolNode<br/>handle_tool_errors = True"]
    ChatNode -->|"Final Reply"| Finish(["END"])
    ToolNode --> ChatNode

    ToolNode --> Search["DuckDuckGo Search"]
    ToolNode --> RAG["FAISS RAG Tool<br/>ArtOfWar.pdf"]
    ToolNode --> Stock["Stock Tool<br/>Alpha Vantage + HITL interrupt"]
    ToolNode --> MCP["MCP Client<br/>stdio transport"]
    MCP --> CalcServer["MCP Calculator Server<br/>Mcp_server_calculator_tool.py"]
```
---

## Example Prompts to Test on the Live App

- **Long-Term Memory:** `"What college do I study at and what are my technical interests?"`
- **MCP Calculator Subprocess:** `"Find the modulus of 54 and 33."`
- **PDF RAG (*The Art of War*):** `"What does The Art of War say about deception in warfare?"`
- **Human-in-the-Loop Stock Tool:** `"Check the current price of AAPL and buy 5 shares."` *(pauses for yes/no approval)*
- **Live Web Search:** `"Search for the latest updates in LangGraph."`

---

## Tech Stack

| Layer | Technologies |
| :--- | :--- |
| **Agent Orchestration** | LangGraph (`StateGraph`, `ToolNode`, `interrupt`), LangChain Core |
| **LLM Provider** | Google Gemini (`langchain-google-genai`) |
| **External Tool Protocol** | Model Context Protocol (`mcp`, `langchain-mcp-adapters`) |
| **Retrieval & Parsing** | FAISS (`faiss-cpu`), PyPDF, LangChain Text Splitters |
| **Persistence & Memory** | SQLite (`aiosqlite`, `langgraph-checkpoint-sqlite`), LangGraph `BaseStore` |
| **Web & Market Data** | DuckDuckGo Search (`ddgs`), Alpha Vantage API (`requests`) |
| **Interface & Deployment** | Streamlit, Streamlit Community Cloud |

---

## Architectural Evolution

The system was developed incrementally in seven stages, with each stage targeting a concrete architectural constraint:

| Stage | Capability Added | Engineering Problem Solved |
| :--- | :--- | :--- |
| **1. Core State Graph** | `StateGraph` + `add_messages` reducer | Replaced manual message list management with typed, graph-driven state transitions. |
| **2. Thread Persistence** | `AsyncSqliteSaver` (`chatbot.db`) | Added durable per-thread checkpoints, enabling conversation history recovery and sidebar thread switching. |
| **3. Async Concurrency** | Async nodes (`ainvoke`) + background event loop thread | Bridged Streamlit's synchronous reruns with async SQLite I/O and async tool clients without blocking or loop crashes. |
| **4. Autonomous Tooling** | `ToolNode`, `tools_condition`, DuckDuckGo | Enabled conditional tool routing with graceful error handling (`handle_tool_errors=True`) and LLM retries. |
| **5. MCP Architecture** | `MultiServerMCPClient` over `stdio` | Decoupled calculator tools into a standalone MCP server process using OS-independent relative paths. |
| **6. Grounded Retrieval** | `rag_tool.py` + pre-computed `faiss_index` | Enabled semantic Q&A over local PDFs without re-indexing on every server boot. |
| **7. Safety & LTM** | `interrupt()` HITL + `BaseStore` LTM | Introduced human approval gates for action-taking tools and separated cross-session user memory from thread history. |

### Notable Engineering Decisions & Trade-offs

- **Preventing Memory vs. RAG Misrouting:** During testing, personal questions about the user occasionally triggered calls to `rag_tool`. Updating the system prompt to define strict retrieval boundaries—answering personal queries directly from injected store facts and restricting `rag_tool` to PDF content—eliminated unnecessary tool calls and improved latency.
- **Cross-Platform Subprocess Resolution:** Hardcoded Windows paths broke when deploying to Streamlit Cloud's Linux containers. Resolving the MCP server script relative to `__file__` and launching it with `sys.executable` ensured identical behavior locally and in the cloud.
- **Cloud Storage Trade-off & Production Path:** Because Streamlit Community Cloud uses an ephemeral filesystem, `chatbot.db` and `InMemoryStore` reset to their committed baseline whenever the container sleeps or redeploys. Because the graph is written against LangGraph's abstract checkpointer and `BaseStore` interfaces, migrating to managed Postgres (`AsyncPostgresSaver` + `AsyncPostgresStore`) requires swapping only the initialization layer—no graph or tool logic needs to change.

---

## Project Structure

```text
GraphBot/
├── chatbot_frontend_final.py     # Streamlit chat UI, streaming output, thread sidebar, HITL resume flow
├── chatbot_backend_final.py      # Async LangGraph StateGraph, SQLite checkpointer, LTM store, tool bindings
├── Mcp_server_calculator_tool.py # Standalone MCP server exposing arithmetic tools over stdio
├── rag_tool.py                   # FAISS vector retriever tool for PDF Q&A
├── faiss_index/                  # Pre-computed FAISS vector store files
├── ArtOfWar.pdf                  # Source PDF indexed into faiss_index
├── chatbot.db                    # SQLite checkpoint database
└── requirements.txt              # Python dependencies for local and cloud environments
```

---

## Local Setup

1. **Clone the repository**
   ```bash
   git clone [https://github.com/](https://github.com/)<your-username>/GraphBot.git
   cd GraphBot
   ```

2. **Create and activate a virtual environment**
   ```bash
   python -m venv .venv
   # Windows
   .venv\Scripts\activate
   # macOS / Linux
   source .venv/bin/activate
   ```

3. **Install dependencies**
   ```bash
   pip install -r requirements.txt
   ```

4. **Configure environment variables**
   Create a `.env` file in the project root:
   ```env
   GOOGLE_API_KEY=your_google_api_key_here
   ```
   *(For Streamlit Community Cloud deployments, add `GOOGLE_API_KEY` under **App Settings → Secrets** in TOML format instead of committing `.env`.)*

5. **Run the application**
   ```bash
   streamlit run chatbot_frontend_final.py
   ```