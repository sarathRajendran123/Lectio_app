"""Paperclip process runtime: identity -> checkout -> Lectio -> governed review.

No content is automatically approved. Configure a known issue and course-owner
credentials. Never retry a Paperclip checkout conflict.

Lectio credentials, in order of preference:
  LECTIO_EMAIL + LECTIO_PASSWORD  the script logs in and renews its own session (needed for audits over 15 minutes)
  LECTIO_ACCESS_TOKEN             a fixed token; only for audits that finish before it expires
LECTIO_RUN_BUDGET_SECONDS (default 3600) is the wall-clock budget for one audit, paused time included.
Set the Paperclip adapter's timeoutSec above it (budget + 120), or Paperclip stops the script first.
"""
import json
import os
import time
import httpx

ACTIVE={'running','pending','paused'}       # a paused audit is not finished: the lecturer may continue it
FAILED={'failed','cancelled'}

def request(client,method,path,**kwargs):
    r=client.request(method,path,**kwargs)
    if r.status_code==409:raise RuntimeError('Paperclip checkout/revision conflict; automatic retry is forbidden.')
    r.raise_for_status();return r.json() if r.content else {}

class PaperclipGovernance:
    def __init__(self,api_url,token,run_id,issue_id,transport=None):
        if not run_id:raise ValueError('PAPERCLIP_RUN_ID is required for governance mutations.')
        self.issue_id=issue_id
        self.client=httpx.Client(base_url=api_url.rstrip('/'),timeout=15,trust_env=False,transport=transport,
            headers={'Authorization':'Bearer '+token,'X-Paperclip-Run-Id':run_id})
    @staticmethod
    def task_of_run(api_url,token,run_id,transport=None):
        """The process adapter passes no PAPERCLIP_TASK_ID (Paperclip 2026.1117.0); the run record names the task."""
        with httpx.Client(base_url=api_url.rstrip('/'),timeout=15,trust_env=False,transport=transport,
                          headers={'Authorization':'Bearer '+token}) as c:
            run=request(c,'GET',f'/api/heartbeat-runs/{run_id}')
        return run.get('issueId') or (run.get('contextSnapshot') or {}).get('issueId')
    def checkout(self):
        identity=request(self.client,'GET','/api/agents/me')
        # Paperclip marks an assigned task in_progress when it starts the run; checkout is idempotent for the owner.
        return request(self.client,'POST',f'/api/issues/{self.issue_id}/checkout',json={
            'agentId':identity['id'],'expectedStatuses':['todo','backlog','blocked','in_review','in_progress']})
    def handoff(self,result,summary_lines=()):
        failed=result['status'] in FAILED
        summary={'lectio_run_id':result['run_id'],'status':result['status'],'human_approval_required':True}
        table=['| Check | Status | Score | Findings |','|---|---|---|---|',*summary_lines] if summary_lines else []
        lines=['Lectio audit handoff. '+json.dumps(summary),'',*table,'','Nothing was approved by the agent. The lecturer reviews findings and drafts in Lectio.']
        if not failed:
            # Paperclip refuses an agent's move to in_review without a review path (422 invalid_issue_disposition).
            # The path is a confirmation only a human can resolve: the lecturer, after reviewing in Lectio.
            request(self.client,'POST',f'/api/issues/{self.issue_id}/interactions',json={
                'kind':'request_confirmation','resolverPolicy':'human_only','continuationPolicy':'none',
                'idempotencyKey':f"lectio-review:{self.issue_id}:{result['run_id']}",
                'payload':{'version':1,'acceptLabel':'Reviewed in Lectio','rejectLabel':'Audit again','detailsMarkdown':'\n'.join(table) or None,
                    'prompt':(f"Lectio finished audit run {result['run_id']} with status '{result['status']}'. Review the findings and "
                              'drafts in Lectio and decide on each one there; the agent has approved nothing. Confirm here when the review is done.')}})
        return request(self.client,'PATCH',f'/api/issues/{self.issue_id}',json={'status':'blocked' if failed else 'in_review','comment':'\n'.join(lines)})
    def close(self):self.client.close()

class LectioSession:
    """Lectio API client that logs in by itself and renews an expired session once per 401."""
    def __init__(self,base,email=None,password=None,token=None,transport=None):
        if not (email and password) and not token:raise ValueError('Set LECTIO_EMAIL and LECTIO_PASSWORD, or LECTIO_ACCESS_TOKEN.')
        self.email,self.password,self.refresh=email,password,None
        self.client=httpx.Client(base_url=base.rstrip('/'),timeout=30,trust_env=False,transport=transport)
        if email and password:self._login()
        else:self.client.headers['Authorization']='Bearer '+token
    def _use(self,body):
        self.client.headers['Authorization']='Bearer '+body['access_token'];self.refresh=body.get('refresh_token')
    def _login(self):
        r=self.client.post('/api/v1/auth/login',json={'email':self.email,'password':self.password})
        r.raise_for_status();self._use(r.json())
    def _renew(self):
        if self.refresh:
            r=self.client.post('/api/v1/auth/refresh',json={'refresh_token':self.refresh})
            if r.status_code==200:self._use(r.json());return True
        if self.email and self.password:self._login();return True
        return False
    def call(self,method,path,**kwargs):
        r=self.client.request(method,path,**kwargs)
        if r.status_code==401 and self._renew():r=self.client.request(method,path,**kwargs)
        r.raise_for_status();return r.json() if r.content else {}
    def close(self):self.client.close()

def report_lines(lectio,course,run):
    """One table row per check of this run: ids, statuses and numbers only, never document text."""
    try:reports=lectio.call('GET',f'/api/v1/courses/{course}/reports')
    except httpx.HTTPError:return []
    rows=[]
    for r in reports:
        if r.get('run_id')!=run:continue
        score=f"{r['overall_score']:.0%}" if r.get('has_statistics') else 'not assessable'
        rows.append(f"| {r['report_type']} | {r['status']} | {score} | {r['gap_count']} |")
    return rows

def run_audit(lectio,course,budget,poll=2.0,governance=None,clock=time.monotonic,sleep=time.sleep):
    run=None;handed=False   # hand the task over exactly once, also when the over-budget path raises
    try:
        run=lectio.call('POST',f'/api/v1/courses/{course}/run-audit')['run_id']
        deadline=clock()+budget
        while clock()<deadline:
            result=lectio.call('GET',f'/api/v1/runs/{run}')
            if result['status'] not in ACTIVE:
                if governance:governance.handoff(result,report_lines(lectio,course,run))
                return result
            sleep(poll)
        lectio.call('POST',f'/api/v1/runs/{run}/cancel')
        if governance:handed=True;governance.handoff({'run_id':run,'status':'cancelled'})
        raise RuntimeError(f'Lectio audit exceeded the adapter budget of {budget} s and was cancelled.')
    except Exception:
        if run:
            try:lectio.call('POST',f'/api/v1/runs/{run}/cancel')
            except httpx.HTTPError:pass
        if governance and not handed:
            try:governance.handoff({'run_id':run,'status':'failed'})
            except Exception:pass  # preserve original failure; caller/operator sees nonzero exit
        raise

def main():
    base=os.environ.get('LECTIO_API_URL','http://127.0.0.1:8000')
    course=os.environ['LECTIO_COURSE_ID'];budget=int(os.environ.get('LECTIO_RUN_BUDGET_SECONDS','3600'))
    governance=None;pc_url,pc_key,pc_run=(os.environ.get(k) for k in ('PAPERCLIP_API_URL','PAPERCLIP_API_KEY','PAPERCLIP_RUN_ID'))
    issue=os.environ.get('PAPERCLIP_TASK_ID')
    if pc_url and pc_key and pc_run and not issue:
        issue=PaperclipGovernance.task_of_run(pc_url,pc_key,pc_run)
        if not issue:   # woken without a task (timer or manual wake): there is nothing to audit or hand over
            print(json.dumps({'lectio':None,'paperclip_issue_id':None,'note':'Woken without a task; no audit started.'}));return 0
    lectio=LectioSession(base,os.environ.get('LECTIO_EMAIL'),os.environ.get('LECTIO_PASSWORD'),os.environ.get('LECTIO_ACCESS_TOKEN'))
    try:
        if issue:
            governance=PaperclipGovernance(pc_url,pc_key,pc_run,issue)
            governance.checkout()
        result=run_audit(lectio,course,budget,governance=governance)
        print(json.dumps({'lectio':result,'paperclip_issue_id':issue,'human_approval_required':True}))
        return 1 if result['status'] in FAILED else 0
    finally:
        lectio.close()
        if governance:governance.close()

if __name__=='__main__':raise SystemExit(main())
