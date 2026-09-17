from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import app, current_organization_id
from app.models import AuditLog, Category, Organization, Transaction


@pytest.fixture
def context():
    engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        org = Organization(name='测试家庭')
        session.add(org)
        session.flush()
        category = Category(organization_id=org.id, name='餐饮')
        session.add(category)
        session.commit()
        org_id, cat_id = org.id, category.id
        app.dependency_overrides[get_db] = lambda: session
        app.dependency_overrides[current_organization_id] = lambda: org_id
        try:
            yield TestClient(app), session, cat_id
        finally:
            app.dependency_overrides.clear()
    engine.dispose()


def test_create_edit_delete_preserves_audit_and_recalculates(context):
    client, session, category_id = context
    payload = {'merchant_name': '测试餐厅', 'amount': '12.50', 'category_id': category_id,
               'transaction_at': '2026-09-17'}
    response = client.post('/api/v1/transactions', json=payload)
    assert response.status_code == 201
    item = response.json()
    assert Decimal(item['amount']) == Decimal('12.50')
    updated = client.put(f"/api/v1/transactions/{item['id']}", json={**payload, 'amount':'18.25', 'version':1})
    assert updated.status_code == 200
    assert updated.json()['version'] == 2
    assert client.put(f"/api/v1/transactions/{item['id']}", json={**payload,'version':1}).status_code == 409
    overview = client.get('/api/v1/budget-execution/overview?year=2026&month=9').json()
    assert Decimal(overview['total_spending']) == Decimal('18.25')
    assert client.delete(f"/api/v1/transactions/{item['id']}?version=2").status_code == 200
    assert client.get('/api/v1/transactions').json() == []
    assert session.get(Transaction, item['id']).deleted_at is not None
    assert len(session.scalars(select(AuditLog)).all()) == 3
    assert Decimal(client.get('/api/v1/budget-execution/overview?year=2026&month=9').json()['total_spending']) == 0


def test_monthly_duplicate_is_conflict(context):
    client, _, category_id = context
    payload = {'category_id':category_id,'base_amount':'100.00','effective_from_month':str(date(2026,9,1))}
    assert client.post('/api/v1/monthly-budgets',json=payload).status_code == 201
    assert client.post('/api/v1/monthly-budgets',json=payload).status_code == 409


def test_authentication_and_session_revocation(context):
    client, _, _ = context
    app.dependency_overrides.pop(current_organization_id)
    assert client.get('/api/v1/transactions').status_code == 401
    credentials = {'email':'test@example.test','password':'test-password-strong'}
    assert client.post('/api/v1/auth/register',json=credentials).status_code == 200
    assert client.get('/api/v1/auth/organizations').json() == []
    assert client.get('/api/v1/transactions').status_code == 403
    org = client.post('/api/v1/auth/organizations', json={'name':'我的家庭'}).json()
    client.headers['X-Organization-Id'] = org['id']
    assert client.get('/api/v1/transactions').status_code == 200
    assert client.post('/api/v1/auth/register',json=credentials).status_code == 409
    assert client.post('/api/v1/auth/logout').status_code == 200
    assert client.get('/api/v1/transactions').status_code == 401
    assert client.post('/api/v1/auth/login',json={**credentials,'password':'wrong-password-long'}).status_code == 401
    assert client.post('/api/v1/auth/login',json=credentials).status_code == 200


def test_organization_isolation_and_invitation(context):
    client, _, _ = context
    app.dependency_overrides.pop(current_organization_id)
    client.post('/api/v1/auth/register', json={'email':'owner@example.test','password':'long-password-123'})
    first = client.post('/api/v1/auth/organizations', json={'name':'家庭'}).json()['id']
    second = client.post('/api/v1/auth/organizations', json={'name':'工作室'}).json()['id']
    assert len(client.get('/api/v1/auth/organizations').json()) == 2
    client.headers['X-Organization-Id'] = first
    category = client.get('/api/v1/categories').json()[0]['id']
    payload = {'merchant_name':'测试','amount':'10','transaction_at':'2026-09-17','category_id':category}
    assert client.post('/api/v1/transactions', json=payload).status_code == 201
    token = client.post('/api/v1/auth/invitations', json={'email':'member@example.test'}).json()['token']
    client.headers['X-Organization-Id'] = second
    assert client.get('/api/v1/transactions').json() == []
    assert client.post('/api/v1/transactions', json=payload).status_code == 404
    client.post('/api/v1/auth/logout')
    client.post('/api/v1/auth/register', json={'email':'member@example.test','password':'long-password-123'})
    assert client.get('/api/v1/categories').status_code == 403
    assert client.get('/api/v1/auth/organizations').json() == []
    assert client.post('/api/v1/auth/invitations/accept', json={'token':token}).status_code == 200
    assert client.post('/api/v1/auth/invitations/accept', json={'token':token}).status_code == 400
    client.headers['X-Organization-Id'] = first
    assert len(client.get('/api/v1/transactions').json()) == 1
    assert client.post('/api/v1/auth/invitations', json={'email':'other@example.test'}).status_code == 403
    assert client.post('/api/v1/categories', json={'name':'其他'}).status_code == 403
    client.headers['X-Organization-Id'] = second
    assert client.get('/api/v1/transactions').status_code == 403
