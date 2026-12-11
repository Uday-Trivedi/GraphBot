''' same code as chatbot_frontend_resumechat.py just addition of database feature that is this is a better version of chatbot_frontend_databse.py'''



import importnb
import queue
import streamlit as st
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.types import Command
import uuid

# Import `chatbot` and 'retrieve_all_threads()' from chatbot_backend_database.py
from chatbot_backend_final import chatbot, retrieve_all_threads, run_async, submit_async_task


# generate random thread_id 
def generate_thread_id():
    thread_id = uuid.uuid4()
    return thread_id

# things that happen when we click new chat button
def reset_chat():
    #generate a new thread_id when user clicks new chat button
    thread_id = generate_thread_id()
    #save that thread_id in session
    st.session_state['thread_id'] = thread_id
    # when new chat button is clicked ad new thread_id is generated store that into add_threads
    add_thread(st.session_state['thread_id'])
    #reset message history
    st.session_state['message_history'] = []
    st.session_state['pending_interrupt'] = False

# functio to store all past convos(their thread_id)
def add_thread(thread_id):
    if thread_id not in st.session_state['chat_threads']:
        st.session_state['chat_threads'].append(thread_id)

# jab hum is fun ko call karenge and isme apni thread_id bhejenge tab ye fun lsi of messages of that thread_id (convo) dega
def load_conversation(thread_id):
    return run_async(chatbot.aget_state(config={"configurable": {"thread_id": thread_id}})).values.get('messages', [])

# Store a thread ID in session_state so LangGraph memory maps to this conversation
if "thread_id" not in st.session_state:
    st.session_state["thread_id"] = generate_thread_id()

# Store UI chat bubbles across Streamlit script reruns in this browser session
# Expected item shape: {'role': 'user' | 'assistant', 'content': '...'}
if "message_history" not in st.session_state:
    st.session_state["message_history"] = []

if "pending_interrupt" not in st.session_state:
    st.session_state["pending_interrupt"] = False

# store all the convos(their thread_id) in a list named chat_threads and display all prev convos in sidebar like gpt
if 'chat_threads' not in st.session_state:
    st.session_state['chat_threads'] = retrieve_all_threads() # previously we were assigning with [] (empty list since we did not have databse) but now retrieve_all_threads returns a list of all threads

# when page relods show all past convos(their thread_id)
add_thread(st.session_state['thread_id'])

# Sidebar UI
st.sidebar.title('LangGraph Chatbot')

if st.sidebar.button('New Chat'):
    reset_chat()

st.sidebar.header('My Conversations')

#display all past convos on sidebar(their thread_id)
for thread_id in st.session_state['chat_threads'][::-1]:
    messages = load_conversation(thread_id)
    first_line = messages[0].content.strip().splitlines()[0] if messages and messages[0].content.strip() else "New Chat"
    title = first_line[:35] + ("..." if len(first_line) > 35 else "")

    if st.sidebar.button(title, key=str(thread_id)):
        st.session_state['thread_id'] = thread_id

    # load_conversation() return output in format HumanMessage(), AIMessage() and all but message_history needs output in see line 78
    # so we convert load_conversation() output to line 78
        temp_messages = []

        for message in messages:
            if isinstance(message, HumanMessage):
                role = 'user'
            else:
                role = 'assistant'
            temp_messages.append({'role': role, 'content': message.text})

        state = run_async(chatbot.aget_state(config={"configurable": {"thread_id": thread_id}}))
        interrupts = [intr for task in state.tasks for intr in task.interrupts]
        if interrupts:
            temp_messages.append({'role': 'assistant', 'content': interrupts[0].value})
            st.session_state['pending_interrupt'] = True
        else:
            st.session_state['pending_interrupt'] = False

        st.session_state['message_history'] = temp_messages



# Render previous chat messages from session history on every rerun
for message in st.session_state["message_history"]:
    with st.chat_message(message["role"]):
        st.markdown(message["content"])

#below is how things will be stored in message_history
#[{'role': 'user', 'content', 'Hi'}
# {'role': 'assistant', 'content': 'hello user'}

# Input box at the bottom of the chat UI
user_input = st.chat_input("Type here")

if user_input:
    # Save and display the user's message immediately
    st.session_state["message_history"].append({"role": "user", "content": user_input})
    with st.chat_message("user"):
        st.markdown(user_input)

    # Pass thread_id so LangGraph loads and saves checkpoints for this chat thread
    config = {
        "configurable": {"thread_id": st.session_state["thread_id"]},
        "metadata": {           # for thread integration in LANGSMITH
            "thread_id": st.session_state["thread_id"]
        },
        "run_name": "chat_turn" # for thread integration in LANGSMITH
              
    }

    if st.session_state["pending_interrupt"]:
        graph_input = Command(resume=user_input.strip().lower())
        st.session_state["pending_interrupt"] = False
    else:
        graph_input = {"messages": [HumanMessage(content=user_input)]}

    # --- Streaming option (active) ---
    # Stream token/message chunks live into the assistant bubble and capture the full text
    with st.chat_message("assistant"):
        # to display on UI which tool is being used
        status_holder = {"box": None}

        def ai_only_stream():
            event_queue = queue.Queue()

            async def run_stream():
                try:
                    async for message_chunk, metadata in chatbot.astream(
                        graph_input,
                        config=config,
                        stream_mode="messages"
                    ):
                        event_queue.put((message_chunk, metadata))
                except Exception as exc:
                    event_queue.put(("error", exc))
                finally:
                    event_queue.put(None)

            submit_async_task(run_stream())

            while True:
                item = event_queue.get()
                if item is None:
                    break
                message_chunk, metadata = item
                if message_chunk == "error":
                    yield f"⚠️ Error: {metadata}"
                    break

                # to display on UI which tool is being used
                if isinstance(message_chunk, ToolMessage):
                    tool_name = getattr(message_chunk, "name", "tool")
                    if status_holder["box"] is None:
                        status_holder["box"] = st.status(
                            f"🔧 Using `{tool_name}` …", expanded=True
                        )
                    else:
                        status_holder["box"].update(
                            label=f"🔧 Using `{tool_name}` …",
                            state="running",
                            expanded=True,
                        )

                if isinstance(message_chunk, AIMessage):
                    # yield only assistant tokens
                    yield message_chunk.text

        ai_message = st.write_stream(ai_only_stream())

        # to display on UI which tool is being used
        if status_holder["box"] is not None:
            status_holder["box"].update(
                label="✅ Tool finished", state="complete", expanded=False
            )

        state = run_async(chatbot.aget_state(config))
        interrupts = [intr for task in state.tasks for intr in task.interrupts]

        if interrupts:
            prompt_to_human = interrupts[0].value
            st.markdown(prompt_to_human)
            st.session_state["pending_interrupt"] = True
            st.session_state["message_history"].append({"role": "assistant", "content": prompt_to_human})
        else:
            st.session_state["message_history"].append({"role": "assistant", "content": ai_message})

    st.rerun()