import copy
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor

from pydantic import ValidationError

from app.errors import AppError
from app.services.solutions import capture_inputs, save_plan
from app.services.solver import solve

PHASES=('reading_inputs','matrix_ready','first_solution','search_finished','saved')


class JobStore:
    def __init__(self,sessions):
        self.sessions=sessions
        self.jobs={}
        self.active={}
        self.lock=threading.RLock()
        self.pool=ThreadPoolExecutor(max_workers=2,thread_name_prefix='solve')
        self.solve_function=solve

    def close(self):
        self.pool.shutdown(wait=True,cancel_futures=True)

    def start(self,pid,overrides):
        with self.lock:
            if pid in self.active:
                raise AppError(409,'E_SOLVE_IN_PROGRESS','该项目已有求解作业，请等待完成',{'job_id':self.active[pid]})
            with self.sessions() as db:
                try:
                    snapshot,options=capture_inputs(db,pid,overrides)
                except ValidationError as exc:
                    raise AppError(422,'E_VALIDATION','项目求解参数不合法，请检查设置',{'errors':str(exc)})
            key=uuid.uuid4().hex
            self.jobs[key]={'job_id':key,'project_id':pid,'state':'running',
                            'input_version':snapshot['project']['version'],
                            'progress':{'phase':PHASES[0],'done':0,'total':4}}
            self.active[pid]=key
            self.pool.submit(self._run,key,snapshot,options)
            return {'job_id':key}

    def _run(self,key,snapshot,options):
        def progress(phase):
            with self.lock:
                self.jobs[key]['progress']={'phase':phase,'done':PHASES.index(phase),'total':4}
        try:
            plan=self.solve_function(snapshot,options,progress)
            with self.sessions() as db:
                result=save_plan(db,snapshot,options,plan)
            with self.lock:
                progress('saved')
                self.jobs[key].update(state='succeeded',result=result)
        except AppError as exc:
            with self.lock:
                self.jobs[key].update(state='failed',error={'status':exc.status,'code':exc.code,'message':exc.message,'detail':exc.detail})
        except Exception:
            # Do not turn ordinary solver infeasibility into 500; unexpected
            # programming/runtime errors remain distinct and visible to callers.
            import logging
            logging.exception('Solve job failed')
            with self.lock:
                self.jobs[key].update(state='failed',error={'status':500,'code':'E_SOLVER','message':'求解器异常，请检查服务日志后重跑','detail':{}})
        finally:
            with self.lock:
                self.active.pop(snapshot['project']['id'],None)

    def get(self,key):
        with self.lock:
            if key not in self.jobs:
                raise AppError(404,'E_NOT_FOUND','作业不存在；服务重启后请重新求解')
            return copy.deepcopy(self.jobs[key])
