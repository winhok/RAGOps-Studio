import hashlib
import json
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app.api.schemas import SaveDocumentRequest
from app.core.config import Settings
from app.core.domain import load_domain_profile
from app.core.errors import ConfigurationError, Conflict, ProviderError
from app.main import create_app
from app.services.graph import RetrievalTool
from app.services.providers import ChatModels, Embeddings, HttpTransport
from app.services.runtime import Runtime
from conftest import auth, principal

SAAS_PROFILE = Path('examples/saas-sla-profile.json')
SLA = 'The enterprise SLA guarantees 99.9% monthly service uptime and availability.'
QUESTION = 'What uptime does the enterprise SLA guarantee?'


def test_no_configuration_uses_only_general(settings, admin):
    defaults = Settings(root=settings.root, state_dir=settings.state_dir, principals_file=settings.principals_file)
    rt = Runtime(defaults)
    try:
        public = defaults.public_runtime(rt.profile)
        assert public['domain_profile'] == public['default_evidence_type'] == 'general'
        assert public['evidence_types'] == ['general']
        assert public['sample_data'] is False
        assert rt.models.decide(QUESTION).required_evidence == ['general']
        assert rt.models.decide('Hello').route == 'direct'
        assert rt.pipeline.run(QUESTION, admin).outcome == 'refused'
    finally:
        rt.close()


def test_saas_profile_publishes_routes_and_cites_through_api(settings, admin):
    configured = settings.model_copy(update={'domain_profile': SAAS_PROFILE, 'sample_data': False})
    configured.principals_file.write_text(json.dumps([{
        'token_sha256': hashlib.sha256(b'test-agentic').hexdigest(),
        'principal': admin.model_dump(),
    }]))
    with TestClient(create_app(configured)) as client:
        headers = auth()
        public = client.get('/api/session', headers=headers).json()['runtime']
        assert public['domain_profile'] == 'saas_sla'
        assert public['evidence_types'] == ['sla_policy', 'security_controls', 'incident_response', 'billing_terms', 'general']
        assert client.post('/api/evaluate', headers=headers, json={}).status_code == 400
        base = {'title': 'Enterprise SLA', 'content': SLA, 'evidence_type': 'sla_policy'}
        for metadata in ({'evidence_type': 'review_rule'}, {'additional_evidence_types': ['review_rule']}):
            response = client.post('/api/documents', headers=headers, json=base | metadata)
            assert response.status_code == 400
        response = client.post('/api/documents/upload', headers=headers, files={'file': ('policy.txt', SLA)},
                               data={'title': 'Invalid SLA', 'evidence_type': 'review_rule'})
        assert response.status_code == 400
        doc = client.post('/api/documents', headers=headers, json=base)
        assert doc.status_code == 201
        assert doc.json()['document']['department_id'] == admin.department_id
        response = client.post('/api/chat', headers=headers, json={'query': QUESTION})
        assert response.status_code == 200
        answer = response.json()
        assert answer['outcome'] == 'answered'
        assert answer['required_evidence'] == ['sla_policy']
        assert answer['citations'][0]['evidence_type'] == 'sla_policy'
        assert answer['citations'][0]['document_id'] == doc.json()['document']['id']
        assert '99.9%' in answer['text']


@pytest.mark.parametrize('override', [
    {'default_evidence_type': 'unknown'},
    {'evidence_types': [{'id': 'general', 'description': 'General'}, {'id': 'general', 'description': 'Duplicate'}]},
    {'evidence_types': [{'id': 'general', 'description': 'General', 'unexpected': True}]},
    {'direct_patterns': ['(']},
])
def test_invalid_profile_fails_before_opening_state(settings, tmp_path, override):
    path = tmp_path / 'invalid.json'
    path.write_text(json.dumps({'name': 'general', 'default_evidence_type': 'general',
                                'evidence_types': [{'id': 'general', 'description': 'General'}]} | override))
    with pytest.raises(ConfigurationError, match='RAGOPS_DOMAIN_PROFILE'):
        Runtime(settings.model_copy(update={'domain_profile': path}))
    assert not settings.state_dir.exists()


def test_openai_provider_uses_profile_taxonomy_and_rejects_undeclared_id(settings):
    configured = settings.model_copy(update={'model_provider': 'openai', 'embedding_provider': 'openai',
        'openai_api_key': 'fixture', 'openai_base_url': 'https://provider.example/v1/', 'chat_model': 'fixture-chat',
        'embedding_model': 'fixture-embed', 'dimensions': 64, 'domain_profile': SAAS_PROFILE})
    profile = load_domain_profile(configured.domain_profile, configured.root)
    evidence_id = 'sla_policy'

    def handle(request):
        body = json.loads(request.content)
        assert request.headers['Authorization'] == 'Bearer fixture'
        if request.url.path == '/v1/embeddings':
            assert body == {'model': 'fixture-embed', 'input': [SLA], 'dimensions': 64}
            return httpx.Response(200, json={'data': [{'index': 0, 'embedding': [0.1] * 64}]})
        assert request.url.path == '/v1/chat/completions'
        assert body['response_format'] == {'type': 'json_object'}
        assert 'sla_policy' in body['messages'][0]['content']
        assert 'review_rule' not in body['messages'][0]['content']
        result = {'route': 'retrieve', 'required_evidence': [evidence_id], 'reason': 'Policy question'}
        return httpx.Response(200, json={'choices': [{'message': {'content': json.dumps(result)}}]})

    transport = HttpTransport(attempts=1, client=httpx.Client(transport=httpx.MockTransport(handle)))
    try:
        assert len(Embeddings(configured, transport).embed_many([SLA])[0]) == 64
        models = ChatModels(configured, transport, profile)
        assert models.decide(QUESTION).required_evidence == ['sla_policy']
        evidence_id = 'review_rule'
        with pytest.raises(ProviderError, match='outside the domain profile'):
            models.decide(QUESTION)
    finally:
        transport.close()


def test_unknown_tool_id_is_rejected_before_retrieval(runtime, admin):
    def unexpected(*args):
        pytest.fail('An undeclared evidence type reached retrieval')

    tool = RetrievalTool(type('Retriever', (), {'retrieve': staticmethod(unexpected)})(), admin, 4,
                         profile=runtime.profile)
    with pytest.raises(ProviderError, match='outside the domain profile'):
        tool.invoke({'query': QUESTION, 'evidence_type': 'sla_policy'})


def test_general_search_excludes_retired_taxonomy_without_changing_source_authority(settings, admin):
    demo = Runtime(settings)
    try:
        demo.store.publish(admin, SaveDocumentRequest(title='Old policy', content=SLA, evidence_type='review_rule'),
                           demo.embeddings, demo.index, 'previous')
    finally:
        demo.close()
    general = Runtime(settings.model_copy(update={'domain_profile': None, 'sample_data': False}))
    try:
        assert general.store.source(admin, 'previous', 1).evidence_type == 'review_rule'
        assert general.retriever.retrieve(QUESTION, admin, 'general')[2] == 0
    finally:
        general.close()


def test_openai_embedding_endpoint_change_requires_fresh_state(settings):
    configured = settings.model_copy(update={'embedding_provider': 'openai', 'openai_api_key': 'fixture',
                                              'embedding_model': 'fixture', 'openai_base_url': 'https://first.example/v1'})
    Runtime(configured).close()
    Runtime(configured.model_copy(update={'openai_base_url': 'https://first.example/v1/'})).close()
    with pytest.raises(Conflict, match='Embedding/index configuration changed'):
        Runtime(configured.model_copy(update={'openai_base_url': 'https://second.example/v1'}))


def test_qdrant_respects_authorized_snapshot_with_saas_profile(settings, monkeypatch, admin):
    qdrant = pytest.importorskip('qdrant_client')
    sdk = qdrant.QdrantClient(':memory:')
    configured = settings.model_copy(update={'domain_profile': SAAS_PROFILE, 'vector_backend': 'qdrant',
        'qdrant_url': 'http://qdrant.example:6333', 'collection': 'saas_policies', 'dimensions': 64})

    def create_client(*, url, api_key, timeout):
        assert (url, api_key, timeout) == (configured.qdrant_url, None, configured.timeout_seconds)
        return sdk

    monkeypatch.setattr(qdrant, 'QdrantClient', create_client)
    rt = Runtime(configured)
    try:
        for account, document_id, visibility in [
            (admin, 'public-sla', 'company'),
            (admin, 'department-sla', 'department'),
            (principal('another-tenant'), 'other-sla', 'company'),
        ]:
            rt.store.publish(account, SaveDocumentRequest(title='Enterprise SLA', content=SLA,
                evidence_type='sla_policy', department_id='operations', visibility=visibility), rt.embeddings, rt.index, document_id)
        employee = principal(role='employee', department='support')
        hits, _, scope = rt.retriever.retrieve(QUESTION, employee, 'sla_policy')
        assert scope == 1
        assert [hit.chunk.document_id for hit in hits] == ['public-sla']
        assert sdk.get_collection('saas_policies').config.params.vectors.size == 64
    finally:
        rt.close()
