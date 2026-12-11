''' same code as chatbot_backend_async.py just addition of mcp client feature (in this we only made mcp client cuz mcp sever langgraph me nahi banta so we copied ready amde mcp server code in file named mcp_server_calculator_tool.py and in this file we made mcp client)'''

'''converting the chatbot_backend_tools.py code to async mode cuz after that only we can convert that async code to mcp client code'''

''' no change in frontend only change is in backend'''

import asyncio
import threading
from typing import Annotated, TypedDict

from dotenv import load_dotenv
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from langchain_core.runnables import RunnableConfig
from langchain_google_genai import ChatGoogleGenerativeAI
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
import aiosqlite

# tool libraries
from langgraph.prebuilt import ToolNode, tools_condition
from langchain_community.tools import DuckDuckGoSearchResults
from langchain_core.tools import tool
import requests

# for mcp client making to connect to mcp server calculator tool
from langchain_mcp_adapters.client import MultiServerMCPClient

# for rag tool
from rag_tool import rag_tool

# for Human-In-The-Loop import interrupt
from langgraph.types import interrupt

# for long term memory (LTM) so chatbot user ki details yaad rakh sake across all chats
from langgraph.store.base import BaseStore
from langgraph.store.memory import InMemoryStore

load_dotenv()

# Dedicated async loop for Streamlit sync-to-async calls
_ASYNC_LOOP = asyncio.new_event_loop()
_ASYNC_THREAD = threading.Thread(target=_ASYNC_LOOP.run_forever, daemon=True)
_ASYNC_THREAD.start()

def submit_async_task(coro):
    return asyncio.run_coroutine_threadsafe(coro, _ASYNC_LOOP)

def run_async(coro):
    return submit_async_task(coro).result()


# Define the graph state using add_messages to merge message history
class ChatState(TypedDict):
    messages: Annotated[list[BaseMessage], add_messages]


llm = ChatGoogleGenerativeAI(
    model="gemini-3.5-flash-lite",
    temperature=0.0,
    max_output_tokens=1024,
)
# ye system prompt har bar llm ko batayega ki user ke bare me kya details stored hai
SYSTEM_PROMPT_TEMPLATE = """You are a helpful personal assistant with long-term memory about the user.
The user's personal details are already loaded in your memory below. Answer questions about the user directly from these details. Do NOT call rag_tool or any other tool for personal user details—rag_tool is ONLY for questions about uploaded PDFs (like The Art of War).

Stored facts about the user:
{user_details_content}
"""
# long term memory store bana rahe hai jisme user ki permanent details save hongi (har new chat me yaad rahega)
store = InMemoryStore()
user_id = "u1"
namespace = ("user", user_id, "details")

# user ki saari details store me daal rahe hai with unique keys
store.put(namespace, "1", {"data": "User is an Integrated M.Tech Software Engineering student at VIT Chennai (2023-2028) with an 8.42/10 CGPA"})
store.put(namespace, "2", {"data": "User completed Class XII with 95% at Vidya Niketan Convent in Nagpur"})
store.put(namespace, "3", {"data": "User builds LLM apps in Python using LangChain, RAG, vector databases, and input/output guardrails"})
store.put(namespace, "4", {"data": "User is AIML Lead at Nexus VIT (since Apr 2025; member since Sep 2024) in Chennai"})
store.put(namespace, "5", {"data": "User is a Management Team Member at Dreadnought Robotics (since Aug 2025)"})
store.put(namespace, "6", {"data": "User has been a member of Microsoft Innovations Club, Newton School Coding Club, and NSS at VIT Chennai since Sep 2024"})
store.put(namespace, "7", {"data": "User is a 3x Hackathon Winner"})
store.put(namespace, "8", {"data": "User reached the Smart India Hackathon 2025 finals after placing top 20 out of 800+ teams internally"})
store.put(namespace, "9", {"data": "User is interested in applying safe, grounded AI to healthcare"})
store.put(namespace, "10", {"data": "User keeps practical, clear, and direct engineering focus across projects and workflows"})


# Define Tools

#Tool1 is WebScraper tool
search_tool = DuckDuckGoSearchResults(output_format="list")

# Define MCP client
import os
import sys

client = MultiServerMCPClient(
    {
        "arith": {
            "transport": "stdio",
            "command": sys.executable,
            "args": [os.path.join(os.path.dirname(__file__), "Mcp_server_calculator_tool.py")],
        }
    }
)

#Tool3 is GetStockPrice tool
@tool
def get_stock_price(symbol: str, quantity: int) -> dict:
    """
    Fetch latest stock price for a given symbol (e.g. 'AAPL', 'TSLA')
    using Alpha Vantage with API key in the URL.
    Simulate Purchasing a given quantity of a stock symbol.

    HUMAN-IN-THE-LOOP:
    Before confirming the purchace, this tool will interrup and wait for 
    a human decision("yes"/ anything else).
    """
    url = f"https://www.alphavantage.co/query?function=GLOBAL_QUOTE&symbol={symbol}&apikey=LA7FJBNPEEJ0PJ8D"
    r = requests.get(url)
    data = r.json()
    price = data.get("Global Quote", {}).get("05. price", "N/A")

    # This pauses the graph and returns control to the caller
    decision = interrupt(
        f"Current price of {symbol} is ${price}. Approve buying {quantity} shares? (yes/no)"
    )

    if isinstance(decision, str) and decision.lower() == "yes":
        return {
            "status": "success",
            "message": f"Purchase order places for {quantity} shares of {symbol}.",
            "symbol": symbol,
            "quantity": quantity,
            "stock_details": data
        }

    else:
        return {
            "status": "cancelled",
            "message": f"Purchase of {quantity} shres of {symbol} was declined by human",
            "symbol": symbol,
            "quantity": quantity,
        }

# graph ko build karne ka poora code is function se hoga
async def build_graph():

    calc_tools = await client.get_tools()

    tools = [search_tool, get_stock_price, *calc_tools, rag_tool]
    llm_with_tools = llm.bind_tools(tools).with_retry(stop_after_attempt=3)

    # since humara goal that ki to make this graph async so for that we gotta make node of graph async so add async keyword in front of def and use await keyword and insted of invoke use ainvoke
    # config aur store add kiye hai taaki chat_node long term memory store se user ki details nikaal sake
    async def chat_node(state: ChatState, config: RunnableConfig, store: BaseStore) -> dict:
        # user_id config se lenge (agar frontend se na aaye toh default "u1" use hoga)
        uid = config["configurable"].get("user_id", "u1")
        user_ns = ("user", uid, "details")

        # store me se user ki saari saved details fetch kar rahe hai
        items = await store.asearch(user_ns)

        if items:
            user_details_content = "\n".join(f"- {it.value.get('data', '')}" for it in items)
        else:
            user_details_content = ""

        # fetched details ko system prompt me daal ke LLM ko bhejenge along with chat history
        system_prompt = SYSTEM_PROMPT_TEMPLATE.format(
            user_details_content=user_details_content
        )
        system_message = SystemMessage(content=system_prompt)

        # Pass the full message history so the LLM retains conversation context
        messages = state["messages"]
        response = await llm_with_tools.ainvoke([system_message] + messages)
        return {"messages": [response]}

    tool_node = ToolNode(tools, handle_tool_errors=True) #is node ko async isliye nahi banaya cuz toolNode khud me async hota hai, hume sirf custom nodes ko async banana hota hai

    # hum sqlite database banayenge and then checkpointer=sqliteSaver ko us database se connect karenge
    # view the database in sqlite extension of vscode
    # if you run the code one time with one query say "who is messi" then 3 entries will be created in chatbot.db since there are 3 checkpoints in our graph so at those 3 checkpoints 3 states will be saved (IMPORTANT)
    conn = await aiosqlite.connect(database='chatbot.db') #if check_same_thread is true then we can only use this sqlite db in the same thread jisme ye create hua hai and we dont want that


    # make persistence and build the state graph
    checkpointer = AsyncSqliteSaver(conn=conn)
    await checkpointer.setup()
    graph = StateGraph(ChatState)   

    # Add nodes
    graph.add_node("chat_node", chat_node)
    graph.add_node("tools", tool_node)

    # Add edges
    graph.add_edge(START, "chat_node")
    graph.add_conditional_edges("chat_node", tools_condition)
    graph.add_edge('tools', 'chat_node')
    graph.add_edge("chat_node", END)

    # Compile (checkpointer = short term chat history, store = long term user memory)
    chatbot = graph.compile(checkpointer=checkpointer, store=store)

    return chatbot

chatbot = run_async(build_graph())

async def _alist_threads():
    all_threads = set()
    async for checkpoint in chatbot.checkpointer.alist(None):
        all_threads.add(checkpoint.config["configurable"]["thread_id"])
    return list(all_threads)

def retrieve_all_threads():
    return run_async(_alist_threads())

async def main():
    chatbot = await build_graph()

    # to run the graph
    result = await chatbot.ainvoke(
        {"messages": [HumanMessage(content = "Find the modulus of 54 and 33 and give answer like a cricket commentator.")]},
        config={"configurable": {"thread_id": "1", "user_id": "u1"}}
    )

    print(result['messages'][-1].content)
    await chatbot.checkpointer.conn.close()

if __name__ == '__main__':
    asyncio.run(main())