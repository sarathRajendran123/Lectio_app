"""Admin course deletion: removes the course, its rows and its uploaded files; lecturers cannot delete."""
import asyncio
import time
from pathlib import Path

from sqlalchemy import select

API='/api/v1'
TEXT=b'Merge sort splits the list, sorts both halves and merges them. Quick sort picks a pivot.'

def _lecturer(client,headers,name):
    r=client.post(f'{API}/admin/users',headers=headers,json={'email':name+'@example.org','password':'StrongPassword!123','full_name':name,'role':'lecturer'})
    assert r.status_code==201,r.text
    tok=client.post(f'{API}/auth/login',json={'email':name+'@example.org','password':'StrongPassword!123'}).json()['access_token']
    return {'Authorization':'Bearer '+tok}

def _storage_paths(course_id):
    from db.session import AsyncSessionLocal
    from db.models.artifact import CourseArtifact
    async def q():
        async with AsyncSessionLocal() as db:
            return (await db.scalars(select(CourseArtifact.storage_path).where(CourseArtifact.course_id==course_id))).all()
    return asyncio.run(q())

def _course_with_document(client,headers,code):
    course=client.post(f'{API}/courses',headers=headers,json={'code':code,'title':'Sorting'}).json()['id']
    art=client.post(f'{API}/courses/{course}/artifacts',headers=headers,data={'artifact_type':'slides'},
                    files={'file':('lecture.txt',TEXT,'text/plain')}).json()['id']
    for _ in range(60):
        status=client.get(f'{API}/courses/{course}/artifacts/{art}/status',headers=headers).json().get('processing_status')
        if status in ('done','error'):break
        time.sleep(0.5)
    return course

def test_an_admin_deletes_a_course_with_its_documents_and_files(client,headers):
    import uuid
    course=_course_with_document(client,headers,'DEL-ADMIN')
    paths=[p for p in _storage_paths(uuid.UUID(course)) if p]
    assert paths and all(Path(p).exists() for p in paths)
    r=client.delete(f'{API}/courses/{course}',headers=headers)
    assert r.status_code==204,r.text
    assert client.get(f'{API}/courses/{course}',headers=headers).status_code==404
    assert _storage_paths(uuid.UUID(course))==[]
    assert not any(Path(p).exists() for p in paths)
    assert not Path(paths[0]).parent.exists()
    assert client.delete(f'{API}/courses/{course}',headers=headers).status_code==404

def test_a_lecturer_cannot_delete_even_their_own_course(client,headers):
    owner=_lecturer(client,headers,'del-owner')
    course=client.post(f'{API}/courses',headers=owner,json={'code':'DEL-OWN','title':'Graphs'}).json()['id']
    assert client.delete(f'{API}/courses/{course}',headers=owner).status_code==403
    assert client.get(f'{API}/courses/{course}',headers=owner).status_code==200

def test_a_course_with_an_active_audit_is_not_deleted(client,headers):
    import uuid
    from db.session import AsyncSessionLocal
    from db.models.generated_content import AgentRun
    from db.models.course import Course
    course=client.post(f'{API}/courses',headers=headers,json={'code':'DEL-BUSY','title':'Busy'}).json()['id']
    cid=uuid.UUID(course)
    async def add_run():
        async with AsyncSessionLocal() as db:
            run=AgentRun(course_id=cid,workflow_type='full_audit',status='paused');db.add(run);await db.commit();return run.id
    run_id=asyncio.run(add_run())
    r=client.delete(f'{API}/courses/{course}',headers=headers)
    assert r.status_code==409,r.text
    async def exists():
        async with AsyncSessionLocal() as db:return await db.get(Course,cid)
    async def release():   # a paused run holds an audit slot shared by the whole test session
        async with AsyncSessionLocal() as db:
            (await db.get(AgentRun,run_id)).status='cancelled';await db.commit()
    asyncio.run(release())
    assert asyncio.run(exists()) is not None
    assert client.delete(f'{API}/courses/{course}',headers=headers).status_code==204
