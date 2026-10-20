"""Self-registration through the same origin and shared account model."""
import pytest
from types import SimpleNamespace
from fastapi.testclient import TestClient
from perfsage.workbench.app import create_app

ORIGIN='http://testserver'
API='/api/workbench/v1'
PASSWORD='synthetic-registration-password'


@pytest.fixture
def client(tmp_path):
    app=create_app(tmp_path,hosts=('testserver',),origins=(ORIGIN,))
    app.state.auth.create_user('operator',PASSWORD)
    return TestClient(app)


def register(client,**values):
    return client.post(API+'/register',json={'username':'new-user','password':PASSWORD,**values},headers={'Origin':ORIGIN})


def test_registration_login_and_shared_workspace(client):
    response=register(client)
    assert response.status_code==201
    user=response.json()['user']
    assert not user['admin'] and not user['must_change'] and user['enabled']
    assert 'password_hash' not in user and 'perfsage_session' not in response.cookies
    login=client.post(API+'/login',json={'username':'new-user','password':PASSWORD},headers={'Origin':ORIGIN})
    assert login.status_code==200
    assert client.post(API+'/workspace',json={},headers={'Origin':ORIGIN,'X-CSRF-Token':login.json()['csrf']}).status_code==200
    with client.app.state.store.db() as db:
        row=db.execute("SELECT * FROM audit WHERE action='user.register'").fetchone()
        assert row is not None


def test_registration_rejects_duplicate_origin_and_role_injection(client):
    assert register(client).status_code==201
    assert register(client).status_code==409
    assert register(client,admin=True).status_code==422
    assert client.post(API+'/register',json={'username':'evil','password':PASSWORD},headers={'Origin':'http://other'}).status_code==403
    assert client.post(API+'/register',json={'username':'empty','password':''},headers={'Origin':ORIGIN}).status_code==422
    with client.app.state.store.db() as db:assert db.execute('SELECT COUNT(*) FROM users').fetchone()[0]==2


def test_registration_rate_limit_before_hashing(client,monkeypatch):
    auth=client.app.state.auth
    monkeypatch.setattr(auth,'hasher',SimpleNamespace(hash=lambda password:'synthetic-hash'))
    for _ in range(auth.RATE_ATTEMPTS):assert register(client).status_code in (201,409)
    auth.hasher=SimpleNamespace(hash=lambda password:pytest.fail('hash after limit'))
    assert register(client).status_code==429


def test_short_password_registration_and_login(client):
    assert register(client, username='a', password='x').status_code == 201
    response = client.post(API+'/login', json={'username':'a','password':'x'}, headers={'Origin':ORIGIN})
    assert response.status_code == 200


def test_fresh_workspace_can_register_without_init(tmp_path):
    app = create_app(tmp_path, hosts=('testserver',), origins=(ORIGIN,))
    with TestClient(app) as client:
        response = register(client, username='a', password='x')
        assert response.status_code == 201
        assert not response.json()['user']['admin']
        assert client.post(API+'/login', json={'username':'a','password':'x'}, headers={'Origin':ORIGIN}).status_code == 200


def test_default_login_without_registration(tmp_path):
    app = create_app(tmp_path, hosts=('testserver',), origins=(ORIGIN,))
    with TestClient(app) as client:
        page = client.get('/')
        assert 'guest123' in page.text and 'default-login' in page.text
        credentials = {'username':'guest','password':'guest123'}
        response = client.post(API+'/login', json=credentials, headers={'Origin':ORIGIN})
        assert response.status_code == 200
        user = response.json()['user']
        assert not user['must_change'] and not user['admin']
        assert client.get(API+'/session').json()['user'] == user
        assert client.post(API+'/workspace', json={}, headers={'Origin':ORIGIN,'X-CSRF-Token':response.json()['csrf']}).status_code == 200
        assert client.post(API+'/login', json=credentials, headers={'Origin':ORIGIN}).json()['user'] == user
        with app.state.store.db() as db:
            assert db.execute('SELECT count(*) FROM users').fetchone()[0] == 1
            assert db.execute("SELECT count(*) FROM audit WHERE action='user.default_create'").fetchone()[0] == 1
