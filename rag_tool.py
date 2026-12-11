import os
from langchain_google_genai import ChatGoogleGenerativeAI, GoogleGenerativeAIEmbeddings
from dotenv import load_dotenv
from langchain_community.document_loaders import PyPDFLoader
from langchain_text_splitters import RecursiveCharacterTextSplitter
from langchain_community.vectorstores import FAISS
from langchain_core.tools import tool

load_dotenv()

llm = ChatGoogleGenerativeAI(
    model="gemini-3.5-flash-lite",
    temperature=0.0,
    max_output_tokens=1024,
)

retriever = None

try:
    embeddings = GoogleGenerativeAIEmbeddings(model="gemini-embedding-2")

    if os.path.exists("faiss_index"):
        vector_store = FAISS.load_local(
            "faiss_index", embeddings, allow_dangerous_deserialization=True
        )
    else:
        loader = PyPDFLoader("ArtOfWar.pdf")
        docs = loader.load()

        splitter = RecursiveCharacterTextSplitter(chunk_size=1000, chunk_overlap=200)
        chunks = splitter.split_documents(docs)

        vector_store = FAISS.from_documents(chunks, embeddings)
        vector_store.save_local("faiss_index")

    retriever = vector_store.as_retriever(search_type="similarity", search_kwargs={"k": 4})
except Exception as e:
    print(f"RAG initialization skipped (embedding limit/error): {e}")


@tool
def rag_tool(query: str):
    """
    Retrieve relevant information from the pdf document.
    Use this tool when the user asks factual / conceptual questions
    that might be answered from the stored documents.
    """
    if retriever is None:
        return {"error": "PDF retrieval is temporarily unavailable due to embedding API quota limits."}

    try:
        result = retriever.invoke(query)

        context = [doc.page_content for doc in result]
        metadata = [doc.metadata for doc in result]

        return {
            "query": query,
            "context": context,
            "metadata": metadata,
        }
    except Exception as e:
        return {"error": f"Failed to retrieve from PDF: {e}"}