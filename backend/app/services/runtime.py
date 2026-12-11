from hashlib import sha256

from app.core.config import Settings
from app.core.domain import load_domain_profile
from app.services.pipeline import RAGPipeline
from app.services.providers import Embeddings, HttpTransport, Reranker, ChatModels, LocalModels
from app.services.retrieval import HybridRetriever
from app.services.store import SQLiteDocumentStore
from app.services.vector_index import LocalHybridIndex, MilvusHybridIndex, QdrantHybridIndex

class Runtime:

    def __init__(self, settings: Settings):
        self.settings = settings
        self.profile = load_domain_profile(settings.domain_profile, settings.root)
        self.store = SQLiteDocumentStore(settings.state_dir / 'ragops.sqlite3', max_active_chunks=settings.max_active_chunks, profile=self.profile)
        fingerprint = {'embedding': settings.embedding_provider, 'model': settings.embedding_model, 'dimensions': settings.dimensions, 'backend': settings.vector_backend, 'collection': settings.collection, 'destination': settings.milvus_uri if settings.vector_backend == 'milvus' else settings.qdrant_url if settings.vector_backend == 'qdrant' else 'sqlite'}
        if settings.embedding_provider == 'openai':
            fingerprint['embedding_endpoint'] = sha256(settings.openai_base_url.rstrip('/').encode()).hexdigest()
        self.store.bind_index_configuration(fingerprint)
        self.transport = HttpTransport(settings.timeout_seconds, settings.http_attempts)
        self.embeddings = Embeddings(settings, self.transport)
        self.index = {'local': lambda: LocalHybridIndex(), 'milvus': lambda: MilvusHybridIndex(settings), 'qdrant': lambda: QdrantHybridIndex(settings)}[settings.vector_backend]()
        self.reranker = Reranker(settings, self.transport)
        self.models = LocalModels(self.profile) if settings.model_provider == 'local' else ChatModels(settings, self.transport, self.profile)
        self.retriever = HybridRetriever(self.store, self.embeddings, self.index, self.reranker, profile=self.profile)
        self.pipeline = RAGPipeline(self.store, settings, self.retriever, self.models, profile=self.profile)
        if settings.graph_engine == 'langgraph':
            # An unavailable selected integration is a startup error, never a silent local substitute.
            from app.services.graph import WorkflowNodes, build_rag_graph
            from app.core.models import Principal
            principal = Principal(user_id='health', name='health', tenant_id='health', department_id='health', role='employee')
            build_rag_graph(WorkflowNodes(self.models, self.retriever, principal, self.store, profile=self.profile, use_langchain=True), 'langgraph')

    def close(self):
        self.index.close()
        self.transport.close()
