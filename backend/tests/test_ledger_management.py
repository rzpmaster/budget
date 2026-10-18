import asyncio
from datetime import timedelta
from sqlalchemy import select
from test_core_flow import context, client, organization, register
from app.identity.models import Organization, Invitation, Membership
from app.core.database import utc_now
from app.consumption.automatic import AutomaticItem
from app.consumption.mailbox import cipher


def test_ledger_rename_invite_accept_permissions_and_delete(context):
    application, db = context
    async def scenario():
        async with client(application) as owner, client(application) as recipient, client(application) as stranger:
            await register(owner)
            org = await organization(owner)
            recipient_id = await register(recipient, "invited@example.test")
            await register(stranger, "stranger@example.test")
            base = f"/api/v1/organizations/{org}"
            assert (await owner.put(base, json={"name":"Renamed ledger"})).status_code == 200
            assert (await owner.get('/api/v1/organizations')).json()[0]['name'] == 'Renamed ledger'
            invitation = (await owner.post(base+'/invitations',json={"email":"invited@example.test"})).json()
            assert (await stranger.post('/api/v1/invitations/accept',json={"token":invitation['token']})).status_code == 422
            assert (await recipient.post('/api/v1/invitations/accept',json={"token":invitation['token']})).status_code == 200
            db.expire_all()
            member = db.get(Membership,(org,recipient_id))
            assert member.role == 'member' and member.consumption_access == 'read_only'
            assert (await recipient.post('/api/v1/invitations/accept',json={"token":invitation['token']})).status_code == 409
            assert (await recipient.put(base,json={"name":"No"})).status_code == 403
            assert (await recipient.request('DELETE',base,json={"confirmation":"Renamed ledger"})).status_code == 403
            assert (await owner.request('DELETE',base,json={"confirmation":"wrong"})).status_code == 422
            item=AutomaticItem(organization_id=org,provider='qq',bank='cmb',email='123@qq.com',encrypted_code=cipher().encrypt(b'private-code').decode(),enabled=True,requested=True)
            db.add(item)
            db.commit()
            assert (await owner.request('DELETE',base,json={"confirmation":"Renamed ledger"})).status_code == 204
            db.expire_all()
            assert db.get(Organization,org).deleted_at
            assert not db.get(AutomaticItem,item.id).enabled and not db.get(AutomaticItem,item.id).requested
            assert (await owner.get('/api/v1/organizations')).json() == []
            assert (await recipient.get(base+'/consumptions')).status_code == 403
            assert (await owner.get(base+'/members')).status_code == 403
    asyncio.run(scenario())


def test_expired_invitation_cannot_join(context):
    application, db = context
    async def scenario():
        async with client(application) as owner, client(application) as recipient:
            await register(owner)
            org = await organization(owner)
            await register(recipient,'expired@example.test')
            invitation=(await owner.post(f'/api/v1/organizations/{org}/invitations',json={"email":"expired@example.test"})).json()
            saved=db.scalar(select(Invitation))
            saved.expires_at=utc_now()-timedelta(seconds=1)
            db.commit()
            assert (await recipient.post('/api/v1/invitations/accept',json={"token":invitation['token']})).status_code == 422
    asyncio.run(scenario())
