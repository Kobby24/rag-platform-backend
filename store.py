from langchain_community.vectorstores import SupabaseVectorStore

from core import embeddings, supabase


def vector_store() -> SupabaseVectorStore:
    return SupabaseVectorStore(
        client=supabase, embedding=embeddings, table_name="documents"
    )
