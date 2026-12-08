"""Provision Lectio inside a Paperclip company and, optionally, run one governed audit.

Creates (or reuses) a company, a company goal, an encrypted secret for the Lectio password and a
"Course Director" agent on Paperclip's `process` adapter, which runs scripts/paperclip_process.py.
The process adapter is not offered in Paperclip's agent form, so the agent has to be created through
the API; this script does that. Running it again updates the agent instead of creating a second one.

  python scripts/paperclip_setup.py --course-code DL-MWI                 # provision only
  python scripts/paperclip_setup.py --course-code DL-MWI --audit --wait  # plus one task, wait for the handoff

Environment: LECTIO_API_URL (default http://127.0.0.1:8000), LECTIO_EMAIL, LECTIO_PASSWORD (a course
owner, not an admin); PAPERCLIP_URL (default http://127.0.0.1:3100); PAPERCLIP_BOARD_KEY only when
Paperclip runs in `authenticated` mode (a local `local_trusted` install needs none).
The password goes into Paperclip's secret store, never into the agent's config.
"""
import argparse
import json
import os
import sys
import time
from pathlib import Path
import httpx

ROOT=Path(__file__).resolve().parents[1]
AGENT_NAME='Course Director'
MISSION=('Keep each course\'s module manual, teaching material and assessments aligned, and help the lecturer '
         'fix gaps. Agents surface mismatches and draft suggestions; the lecturer decides. Nothing is written '
         'back to any course system.')
INSTRUCTIONS=('You are Lectio\'s Course Director. When a task asks for a course audit, run the Lectio audit and '
              'hand the task to review. You never approve findings or drafts; the lecturer does that in Lectio.')

class Api:
    def __init__(self,base,token=None,transport=None):
        headers={'Authorization':'Bearer '+token} if token else {}
        self.client=httpx.Client(base_url=base.rstrip('/'),headers=headers,timeout=30,trust_env=False,transport=transport)
    def __call__(self,method,path,**kwargs):
        r=self.client.request(method,path,**kwargs)
        if r.is_error:raise RuntimeError(f'{method} {path} -> HTTP {r.status_code}: {r.text[:400]}')
        return r.json() if r.content else {}

def items(body):return body if isinstance(body,list) else body.get('items') or body.get('data') or []

def lectio_course(lectio_url,email,password,code):
    with httpx.Client(base_url=lectio_url.rstrip('/'),timeout=30,trust_env=False) as c:
        r=c.post('/api/v1/auth/login',json={'email':email,'password':password});r.raise_for_status()
        courses=c.get('/api/v1/courses',headers={'Authorization':'Bearer '+r.json()['access_token']}).json()
    match=[x for x in courses.get('courses',[]) if x.get('code')==code]
    if not match:raise SystemExit(f'No course with code {code!r} is visible to {email}.')
    return match[0]

def company(pc,name,budget_cents):
    found=[c for c in items(pc('GET','/api/companies')) if c.get('name')==name]
    if found:return found[0]
    return pc('POST','/api/companies',json={'name':name,'description':MISSION,'budgetMonthlyCents':budget_cents})

def goal(pc,cid):
    title='Aligned courses, decided by lecturers'
    found=[g for g in items(pc('GET',f'/api/companies/{cid}/goals')) if g.get('title')==title]
    if found:return found[0]
    return pc('POST',f'/api/companies/{cid}/goals',json={'title':title,'description':MISSION,'level':'company','status':'active'})

def secret(pc,cid,name,value):
    found=[s for s in items(pc('GET',f'/api/companies/{cid}/secrets')) if s.get('name')==name]
    if found:
        pc('POST',f"/api/secrets/{found[0]['id']}/rotate",json={'value':value});return found[0]
    return pc('POST',f'/api/companies/{cid}/secrets',json={'name':name,'value':value,'description':'Lectio course-owner password for the Course Director'})

def adapter_config(args,course_id,secret_id):
    budget=args.budget_seconds
    return {'command':args.python,'args':[str(ROOT/'scripts'/'paperclip_process.py')],'cwd':str(ROOT),
            'timeoutSec':budget+120,'graceSec':15,
            'env':{'LECTIO_API_URL':{'type':'plain','value':args.lectio_url},
                   'LECTIO_COURSE_ID':{'type':'plain','value':course_id},
                   'LECTIO_EMAIL':{'type':'plain','value':args.email},
                   'LECTIO_PASSWORD':{'type':'secret_ref','secretId':secret_id,'version':'latest'},
                   'LECTIO_RUN_BUDGET_SECONDS':{'type':'plain','value':str(budget)}}}

def agent(pc,cid,config,budget_cents):
    found=[a for a in items(pc('GET',f'/api/companies/{cid}/agents')) if a.get('name')==AGENT_NAME]
    if found:
        return pc('PATCH',f"/api/agents/{found[0]['id']}",json={'adapterType':'process','adapterConfig':config,'replaceAdapterConfig':True})
    return pc('POST',f'/api/companies/{cid}/agents',json={
        'name':AGENT_NAME,'role':'general','title':'Course Director','reportsTo':None,
        'capabilities':'Runs Lectio course-alignment audits and hands the results to the lecturer for review.',
        'adapterType':'process','adapterConfig':config,'runtimeConfig':{'heartbeat':{'enabled':False}},
        'budgetMonthlyCents':budget_cents,'instructionsBundle':{'files':{'AGENTS.md':INSTRUCTIONS}}})

def wait_ready(pc,agent_id,seconds=120):
    deadline=time.monotonic()+seconds
    while time.monotonic()<deadline:
        a=pc('GET',f'/api/agents/{agent_id}')
        if a.get('lifecycleState') in (None,'ready') and a.get('status')!='paused':return a
        time.sleep(2)
    raise SystemExit(f"Agent {agent_id} is not ready after {seconds} s (state {a.get('lifecycleState')}, status {a.get('status')}).")

def audit_task(pc,cid,goal_id,agent_id,course):
    return pc('POST',f'/api/companies/{cid}/issues',json={
        'title':f"Audit course {course['code']}",'goalId':goal_id,'assigneeAgentId':agent_id,'status':'todo','priority':'medium',
        'description':f"Run Lectio's four-dimension alignment audit for {course['code']} ({course.get('title','')}) and hand the "
                      'result to the lecturer for review. The agent approves nothing.'})

def wait_handoff(pc,issue_id,seconds):
    deadline=time.monotonic()+seconds;issue={}
    while time.monotonic()<deadline:
        issue=pc('GET',f'/api/issues/{issue_id}')
        if issue.get('status') in ('in_review','blocked','done','cancelled'):return issue
        time.sleep(5)
    raise SystemExit(f"Task {issue_id} still '{issue.get('status')}' after {seconds} s; check the agent's run log in Paperclip.")

def main():
    p=argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    p.add_argument('--course-code',required=True,help='Lectio course code the Course Director audits')
    p.add_argument('--company',default='Lectio',help='Paperclip company name (created if missing)')
    p.add_argument('--python',default=sys.executable,help='absolute path of the Python that runs the adapter (default: this one)')
    p.add_argument('--budget-seconds',type=int,default=3600,help='wall-clock budget of one audit (default 3600)')
    p.add_argument('--budget-cents',type=int,default=0,help='monthly Paperclip budget for the company and the agent, in cents (0 = none)')
    p.add_argument('--audit',action='store_true',help='also create an audit task assigned to the Course Director')
    p.add_argument('--wait',action='store_true',help='with --audit: wait until the task is handed to review')
    args=p.parse_args()
    args.lectio_url=os.environ.get('LECTIO_API_URL','http://127.0.0.1:8000')
    args.email=os.environ.get('LECTIO_EMAIL');password=os.environ.get('LECTIO_PASSWORD')
    if not (args.email and password):raise SystemExit('Set LECTIO_EMAIL and LECTIO_PASSWORD (a course owner, not an admin).')
    if not Path(args.python).is_absolute():raise SystemExit('--python must be an absolute path.')
    pc=Api(os.environ.get('PAPERCLIP_URL','http://127.0.0.1:3100'),os.environ.get('PAPERCLIP_BOARD_KEY'))
    course=lectio_course(args.lectio_url,args.email,password,args.course_code)
    comp=company(pc,args.company,args.budget_cents);cid=comp['id']
    g=goal(pc,cid);s=secret(pc,cid,'lectio-password',password)
    a=agent(pc,cid,adapter_config(args,course['id'],s['id']),args.budget_cents)
    out={'company_id':cid,'goal_id':g['id'],'agent_id':a['id'],'lectio_course_id':course['id']}
    if args.audit:
        wait_ready(pc,a['id'])
        issue=audit_task(pc,cid,g['id'],a['id'],course);out['task_id']=issue['id'];out['task']=issue.get('identifier')
        if issue.get('deduplicated'):   # Paperclip keeps one open task per identical request instead of a second one
            out['note']=(f"Paperclip kept the open task {issue.get('identifier')} ({issue.get('status')}) instead of creating another. "
                         'Finish its review (accept the card, mark it done) before starting a new audit.')
            print(json.dumps(out,indent=2));return
        print(json.dumps(out),flush=True)
        if args.wait:
            done=wait_handoff(pc,issue['id'],args.budget_seconds+300)
            comments=items(pc('GET',f"/api/issues/{issue['id']}/comments"))
            out.update(task_status=done['status'],last_comment=(comments[0].get('body') if comments else None))
    print(json.dumps(out,indent=2))

if __name__=='__main__':main()
