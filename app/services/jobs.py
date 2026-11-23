import json
import os
import subprocess
import sys
import tempfile
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from pydantic import ValidationError
from app.config import ROOT
from app.errors import AppError
from app.models import Job, Solution, timestamp
from app.services.solutions import capture_inputs
from app.services.solution_edits import save_plan
from app.services.solver import solve
from app.services.maintenance import log

PHASES=('starting','reading_inputs','matrix_ready','first_solution','search_finished','saved')


class JobStore:
    def __init__(self,sessions,maintenance=None,bus=None):
        self.sessions=sessions
        self.maintenance=maintenance
        self.bus=bus
        self.lock=threading.RLock()
        self.processes={}
        self.pool=ThreadPoolExecutor(max_workers=2,thread_name_prefix='solve')
        self.solve_function=solve
        with sessions() as db:
            for job in db.scalars(select(Job).where(Job.state.in_(['queued','running','cancelling']))):
                job.state='failed'
                job.error_json=json.dumps({'status':409,'code':'E_JOB_INTERRUPTED','message':'服务重启，作业已中断','detail':{'stale':True},'stale':True})
                job.updated_at=timestamp()
            db.commit()

    def close(self):
        with self.sessions() as db:
            keys=list(db.scalars(select(Job.id).where(Job.state.in_(['running','cancelling']))))
        for key in keys:
            self.cancel(key)
        self.pool.shutdown(wait=True,cancel_futures=True)

    def start(self,pid,overrides):
        with self.lock, self.sessions() as db:
            existing=db.scalar(select(Job).where(Job.project_id==pid,Job.state.in_(['running','cancelling'])))
            if existing:
                raise AppError(409,'E_SOLVE_IN_PROGRESS','该项目已有求解作业',{'job_id':existing.id})
            try:
                snapshot,options=capture_inputs(db,pid,overrides)
            except ValidationError as exc:
                raise AppError(422,'E_VALIDATION','项目求解参数不合法',{'errors':str(exc)})
            if self.maintenance:
                self.maintenance.snapshot()
            key=uuid.uuid4().hex
            db.add(Job(id=key,project_id=pid,kind='solve',state='running',phase='starting',done=0,total=5,input_version=snapshot['project']['version']))
            from app.services.idempotency import persist_response
            persist_response(db,{'job_id':key})
            try:
                db.commit()
            except IntegrityError:
                db.rollback()
                existing=db.scalar(select(Job).where(Job.project_id==pid,Job.state.in_(['running','cancelling'])))
                if existing:
                    raise AppError(409,'E_SOLVE_IN_PROGRESS','该项目已有求解作业',{'job_id':existing.id})
                raise
            log.info('solve started job=%s visits=%d drivers=%d',key,len(snapshot['visits']),len(snapshot['drivers']))
            self.pool.submit(self._run,key,snapshot,options)
            return {'job_id':key}

    def _progress(self,key,phase):
        with self.sessions() as db:
            job=db.get(Job,key)
            if job and job.state=='running' and not job.cancel_requested:
                job.phase=phase
                job.done=PHASES.index(phase)
                job.updated_at=timestamp()
                db.commit()

    def _worker(self,key,snapshot,options):
        # Test seam preserves deterministic event-gated tests; production always
        # uses the independently killable subprocess below.
        if self.solve_function is not solve:
            return self.solve_function(snapshot,options,lambda p:self._progress(key,p))
        with tempfile.TemporaryFile(mode='w+b') as stderr:
            with self.lock:
                with self.sessions() as db:
                    job=db.get(Job,key)
                    if not job or job.cancel_requested or job.state!='running':return None
                proc=subprocess.Popen([getattr(sys,'_base_executable',sys.executable) if os.name=='nt' else sys.executable,'-X','utf8','-m','app.solver_worker'],cwd=ROOT,
                    env={**os.environ,'PYTHONPATH':os.pathsep.join(sys.path)},
                    stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=stderr,text=True,encoding='utf-8')
                self.processes[key]=proc
                proc.stdin.write(json.dumps({'snapshot':snapshot,'options':options})+'\n')
                proc.stdin.close()
            result=error=None
            for line in proc.stdout:
                value=json.loads(line)
                if 'phase' in value:self._progress(key,value['phase'])
                if 'result' in value:result=value['result']
                if 'error' in value:error=value['error']
            code=proc.wait()
            proc.stdout.close()
            with self.sessions() as db:
                job=db.get(Job,key)
                if not job or job.cancel_requested:return None
            if error:raise AppError(error['status'],error['code'],error['message'],error.get('detail',{}))
            if code!=0 or result is None:
                stderr.seek(0)
                tail=stderr.read().decode('utf-8',errors='replace').splitlines()[-20:]
                raise AppError(500,'E_SOLVER','求解子进程异常退出',{'exit_code':code,'stderr':tail})
            return result

    def _run(self,key,snapshot,options):
        try:
            plan=self._worker(key,snapshot,options)
            with self.lock, self.sessions() as db:
                job=db.get(Job,key)
                if not job or job.cancel_requested or job.state!='running' or plan is None:return
                result=save_plan(db,snapshot,options,plan,commit=False)
                job.result_solution_id=result['solution_id']
                job.state='succeeded'
                job.phase='saved'
                job.done=5
                job.updated_at=timestamp()
                db.commit()
                if self.bus:self.bus.publish(job.project_id,{'pid':job.project_id})
                log.info('solve succeeded job=%s',key)
        except Exception as exc:
            log.warning('solve failed job=%s type=%s',key,type(exc).__name__)
            error={'status':exc.status,'code':exc.code,'message':exc.message,'detail':exc.detail} if isinstance(exc,AppError) else {'status':500,'code':'E_SOLVER','message':'求解器异常','detail':{'type':type(exc).__name__}}
            with self.lock,self.sessions() as db:
                job=db.get(Job,key)
                if job and job.state=='running' and not job.cancel_requested:
                    job.state='failed';job.error_json=json.dumps(error);job.updated_at=timestamp();db.commit()
        finally:
            with self.lock:
                proc=self.processes.pop(key,None)
                if proc and proc.poll() is None:
                    proc.kill();proc.wait(timeout=2)

    def cancel(self,key):
        with self.lock,self.sessions() as db:
            job=db.get(Job,key)
            if job is None:raise AppError(404,'E_NOT_FOUND','作业不存在')
            if job.state not in ('queued','running','cancelling'):return self.get(key)
            job.cancel_requested=1;job.state='cancelling';job.updated_at=timestamp();db.commit()
            proc=self.processes.get(key)
            if proc and proc.poll() is None:
                proc.kill()
                try:proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    raise AppError(503,'E_CANCEL_TIMEOUT','子进程尚未退出，请重试取消',{'job_id':key})
            job.state='cancelled';job.phase='cancelled';job.updated_at=timestamp();db.commit()
            log.info('solve cancelled job=%s',key)
        return self.get(key)

    def get(self,key):
        with self.sessions() as db:
            job=db.get(Job,key)
            if job is None:raise AppError(404,'E_NOT_FOUND','作业不存在')
            out={'job_id':job.id,'project_id':job.project_id,'kind':job.kind,'state':job.state,
                 'input_version':job.input_version,'cancel_requested':bool(job.cancel_requested),
                 'progress':{'phase':job.phase,'done':job.done,'total':job.total},
                 'created_at':job.created_at,'updated_at':job.updated_at}
            if job.error_json:
                out['error']=json.loads(job.error_json)
                if out['error'].get('stale'):out['stale']=True
            if job.result_solution_id:
                solution=db.get(Solution,job.result_solution_id)
                out['result']={'solution_id':solution.id,'fingerprint':solution.fingerprint}
            return out
