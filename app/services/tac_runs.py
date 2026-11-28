import json
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from types import SimpleNamespace

from sqlalchemy import select, update

from app.errors import AppError
from app.models import Project, Solution, TacConversation, TacEvent, TacMessage, TacRouteChoice, TacRun, timestamp
from app.services import solution_edits
from app.services.city_knowledge import load_city_knowledge
from app.services.idempotency import persist_response
from app.services.model_provider import configuration, decide
from app.services.route_analysis import analyze_driver
from app.services.route_history import saved_candidates
from app.services.route_snapshots import freeze_initial
from app.services.solutions import read_solution
from app.services.tac_choices import preferred_choice, record_choice, route_context, usable_road


class TacStore:
    def __init__(self, sessions, bus=None, decide_function=decide, analysis_function=analyze_driver):
        self.sessions = sessions
        self.bus = bus
        self.decide_function = decide_function
        self.analysis_function = analysis_function
        self.pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix='tac')
        with sessions() as db:
            for run in db.scalars(select(TacRun).where(TacRun.state.in_(['queued', 'running']))):
                run.state = 'failed'
                run.phase = 'interrupted'
                run.error_json = json.dumps({'code': 'E_TAC_INTERRUPTED', 'message': '服务重启，TAC 任务已中断', 'detail': {'stale': True}})
                run.updated_at = timestamp()
            db.commit()

    def close(self):
        self.pool.shutdown(wait=True, cancel_futures=True)

    def status(self, pid):
        with self.sessions() as db:
            project = db.get(Project, pid)
            if project is None:
                raise AppError(404, 'E_NOT_FOUND', '项目不存在')
            try:
                knowledge = load_city_knowledge(project)
                knowledge_state = {'ready': True, 'city': knowledge.city, 'version': knowledge.version, 'sha256': knowledge.sha256}
            except AppError as exc:
                knowledge_state = {'ready': False, 'code': exc.code, 'message': exc.message, 'detail': exc.detail}
            active = db.scalar(select(TacRun).where(TacRun.project_id == pid, TacRun.state.in_(['queued', 'running'])).order_by(TacRun.created_at.desc()))
            return {'configured': configuration()['configured'], 'model': {k: v for k, v in configuration().items() if k not in ('base_url', 'api_key_env')},
                    'knowledge': knowledge_state, 'active_run': self._run_summary(active) if active else None}

    def start(self, pid, user_key, data):
        with self.sessions() as db:
            project = db.get(Project, pid)
            if project is None:
                raise AppError(404, 'E_NOT_FOUND', '项目不存在')
            solution_id = data.solution_id or project.active_solution_id
            if not solution_id:
                raise AppError(422, 'E_SOLUTION_REQUIRED', '项目还没有可分析的方案')
            solution = db.get(Solution, solution_id)
            if solution is None or solution.project_id != pid:
                raise AppError(422, 'E_SOLUTION_REQUIRED', '方案不属于当前项目')
            driver = next((item for item in read_solution(db, solution_id)['drivers'] if item['id'] == data.driver_id), None)
            if driver is None or driver.get('is_placeholder'):
                raise AppError(422, 'E_DRIVER_NOT_FOUND', '请选择当前方案中的实际司机')
            if not any(step['visit_id'] is not None for step in driver['steps']):
                raise AppError(422, 'E_ROUTE_EMPTY', '目标司机还没有已分配停点')
            if db.scalar(select(TacRun.id).where(TacRun.project_id == pid, TacRun.state.in_(['queued', 'running']))):
                raise AppError(409, 'E_TAC_IN_PROGRESS', '当前项目已有 TAC 任务正在运行')
            knowledge = load_city_knowledge(project)
            config = configuration()
            if not config['configured']:
                raise AppError(503, 'E_MODEL_NOT_CONFIGURED', '调度助手模型尚未配置', {'required_env': config['api_key_env']})
            conversation = db.scalar(select(TacConversation).where(TacConversation.project_id == pid, TacConversation.user_key == user_key).order_by(TacConversation.updated_at.desc()))
            if not conversation:
                conversation = TacConversation(id=uuid.uuid4().hex, project_id=pid, user_key=user_key)
                db.add(conversation)
                db.flush()
            conversation.driver_id = data.driver_id
            conversation.updated_at = timestamp()
            db.add(TacMessage(conversation_id=conversation.id, role='user', content=data.instruction))
            run = TacRun(id=uuid.uuid4().hex, project_id=pid, conversation_id=conversation.id, driver_id=data.driver_id,
                         solution_id=solution_id, project_version=project.version,
                         instruction=data.instruction, state='queued', phase='accepted', model_provider=config['provider'],
                         model_name=config['model_name'], model_config_id=config['config_id'], knowledge_version=knowledge.version,
                         knowledge_hash=knowledge.sha256)
            db.add(run)
            db.flush()
            self._event(db, run, 'accepted', {'message': '已接单'})
            persist_response(db, {'run_id': run.id, 'conversation_id': conversation.id})
            self._commit(db, run)
            self.pool.submit(self._run, run.id)
            return {'run_id': run.id, 'conversation_id': conversation.id, 'run': self.get(pid, run.id, user_key)}

    def _event(self, db, run, phase, payload):
        seq = db.scalar(select(TacEvent.seq).where(TacEvent.run_id == run.id).order_by(TacEvent.seq.desc()).limit(1)) or 0
        seq += 1
        payload = {'driver_id': run.driver_id, **payload}
        db.add(TacEvent(run_id=run.id, seq=seq, phase=phase, payload_json=json.dumps(payload, ensure_ascii=False)))
        run.phase = phase
        run.updated_at = timestamp()
        db.flush()
        return seq

    def _commit(self, db, run):
        db.commit()
        if self.bus:
            seq = db.scalar(select(TacEvent.seq).where(TacEvent.run_id == run.id).order_by(TacEvent.seq.desc()).limit(1)) or 0
            self.bus.publish(f'tac:{run.project_id}', {'pid': run.project_id, 'tac_run_id': run.id, 'seq': seq, 'phase': run.phase})

    def _run(self, run_id):
        try:
            with self.sessions() as db:
                run = db.get(TacRun, run_id)
                if not run or run.state != 'queued':
                    return
                run.state = 'running'
                self._event(db, run, 'reading_context', {'driver_id': run.driver_id})
                self._commit(db, run)
            with self.sessions() as db:
                run = db.get(TacRun, run_id)
                project = db.get(Project, run.project_id)
                knowledge = load_city_knowledge(project)
                solution = read_solution(db, run.solution_id)
                stored = json.loads(db.get(Solution, run.solution_id).options)
                snapshot = stored.get('_snapshot')
                driver = next(item for item in solution['drivers'] if item['id'] == run.driver_id)
                archives = saved_candidates(db, solution, snapshot, driver) if snapshot and self.analysis_function is analyze_driver else ()
                self._event(db, run, 'evaluating', {'message': '正在生成并比较候选站序'})
                self._commit(db, run)
            if self.analysis_function is analyze_driver:
                analysis = analyze_driver(solution, run.driver_id, snapshot, archives=archives)
            else:
                analysis = self.analysis_function(solution, run.driver_id, snapshot)
            with self.sessions() as db:
                run = db.get(TacRun, run_id)
                project = db.get(Project, run.project_id)
                driver = next(item for item in solution['drivers'] if item['id'] == run.driver_id)
                context = route_context(project, driver)
                user_key = db.get(TacConversation, run.conversation_id).user_key
                preference = None if analysis.get('pipeline_version') else preferred_choice(db, user_key, knowledge.city, analysis, context)
                if preference and not (preference['kind'] == 'keep' and analysis.get('decision_reason') == 'protect_windows'):
                    analysis['preference'] = preference
                result = db.execute(
                    update(TacRun)
                    .where(TacRun.id == run_id, TacRun.state == 'running', TacRun.takeover_requested == 0)
                    .values(candidate_json=json.dumps(analysis, ensure_ascii=False)),
                    execution_options={'synchronize_session': False}
                )
                if result.rowcount != 1:
                    return
                db.refresh(run)
                self._event(db, run, 'model_review', {'message': '正在核对规则与候选'})
                self._commit(db, run)
            decision, _ = self.decide_function(run.instruction, analysis, knowledge)
            result_json = json.dumps({'decision': decision}, ensure_ascii=False)
            with self.sessions() as db:
                run = db.get(TacRun, run_id)
                # Claim completion atomically with the final event/message transaction.
                # A concurrent takeover wins by making this update affect zero rows.
                result = db.execute(
                    update(TacRun)
                    .where(TacRun.id == run_id, TacRun.state == 'running', TacRun.takeover_requested == 0)
                    .values(intent=decision['action'], result_json=result_json, state='succeeded', phase='completed',
                            updated_at=timestamp()),
                    execution_options={'synchronize_session': False}
                )
                if result.rowcount != 1:
                    return
                db.refresh(run)
                freeze_initial(db, db.get(Project, run.project_id), driver, snapshot, analysis)
                db.add(TacMessage(conversation_id=run.conversation_id, role='assistant', content=decision['reply'],
                                  metadata_json=json.dumps({'run_id': run.id, 'candidate_id': decision.get('candidate_id')})))
                self._event(db, run, 'completed', {'message': '分析完成，可接手'})
                self._commit(db, run)
        except AppError as exc:
            self._fail(run_id, exc.code, exc.message, exc.detail)
        except Exception as exc:
            self._fail(run_id, 'E_TAC_FAILED', 'TAC 分析失败', {'type': type(exc).__name__})

    def _fail(self, run_id, code, message, detail):
        with self.sessions() as db:
            result = db.execute(
                update(TacRun)
                .where(TacRun.id == run_id, TacRun.state.in_(('queued', 'running')), TacRun.takeover_requested == 0)
                .values(state='failed', phase='failed',
                        error_json=json.dumps({'code': code, 'message': message, 'detail': detail}, ensure_ascii=False),
                        updated_at=timestamp()),
                execution_options={'synchronize_session': False}
            )
            if result.rowcount != 1:
                return
            run = db.get(TacRun, run_id)
            self._event(db, run, 'failed', {'code': code, 'message': message, 'detail': detail})
            db.add(TacMessage(conversation_id=run.conversation_id, role='assistant', content=message))
            self._commit(db, run)

    def _choice_context(self, db, run, version):
        if run.state != 'succeeded' or not run.candidate_json or run.candidate_json == '{}':
            raise AppError(409, 'E_TAC_NOT_READY', 'TAC 任务还没有完成分析')
        analysis = json.loads(run.candidate_json)
        project = db.get(Project, run.project_id)
        if project.active_solution_id != run.solution_id or project.version != version or project.version != analysis['project_version']:
            raise AppError(409, 'E_VERSION_CONFLICT', 'Plan 已更新，请重新分析')
        current = read_solution(db, run.solution_id)
        driver = next((item for item in current['drivers'] if item['id'] == run.driver_id), None)
        if driver is None:
            raise AppError(409, 'E_VERSION_CONFLICT', '目标司机已变化，请重新分析')
        return analysis, project, driver

    @staticmethod
    def _assert_undecided(db, run_id):
        if db.get(TacRouteChoice, run_id):
            raise AppError(409, 'E_TAC_ALREADY_DECIDED', '本轮选择已记录，请重新分析后再选择')

    def keep(self, pid, run_id, user_key, data):
        with self.sessions() as db, solution_edits.transaction(db):
            run = self._owned(db, pid, run_id, user_key)
            previous = db.get(TacRouteChoice, run_id)
            if previous:
                saved = json.loads(previous.payload_json)
                if saved['kind'] == 'keep' and saved['reason'] == data.reason:
                    return self._snapshot_response(db, run)
            self._assert_undecided(db, run_id)
            analysis, project, driver = self._choice_context(db, run, data.if_match)
            record_choice(db, run, project, user_key, analysis, route_context(project, driver),
                          analysis['baseline']['candidate_id'], data.reason)
            response = self._snapshot_response(db, run)
            persist_response(db, response)
            return response

    def apply(self, pid, run_id, user_key, data):
        with self.sessions() as db:
            run = self._owned(db, pid, run_id, user_key)
            self._assert_undecided(db, run_id)
            analysis, project, driver = self._choice_context(db, run, data.if_match)
            candidate = next((item for item in analysis['candidates'] if item['candidate_id'] == data.candidate_id), None)
            if candidate is None:
                raise AppError(422, 'E_VALIDATION', '候选不属于本次 TAC 分析', {'candidate_id': data.candidate_id})
            if driver.get('locked'):
                raise AppError(409, 'E_ROUTE_LOCKED', '目标司机已锁定，不能写回')
            if not usable_road(analysis):
                raise AppError(422, 'E_TAC_RULE_VIOLATION', '路网降级，请恢复 OSRM 后重新分析')
            baseline = analysis['baseline']
            current_order = [step['visit_id'] for step in driver['steps'] if step['visit_id'] is not None]
            if current_order != baseline['order']:
                raise AppError(409, 'E_VERSION_CONFLICT', '该车站序已变化，请重新分析')
            if sorted(candidate['order']) != sorted(current_order):
                raise AppError(422, 'E_TAC_RULE_VIOLATION', '候选必须保留该车的全部停点')
            if candidate['order'] == baseline['order']:
                return {'solution': read_solution(db, run.solution_id), 'run': self._snapshot_response(db, run), 'changed': False}
            if analysis.get('pipeline_version'):
                blocked = (candidate['candidate_id'] != analysis['best_candidate_id'] or
                           not analysis['auto_apply_allowed'] or bool(candidate['risk']['new_red']))
            else:
                blocked = (not candidate['capacity_ok'] or candidate['group_violations'] or candidate['bank_transitions'] > 2
                           or candidate['late_min'] > baseline['late_min'] or candidate['overtime_min'] > baseline['overtime_min'])
            if blocked:
                raise AppError(422, 'E_TAC_RULE_VIOLATION', '候选违反容量、整组、河界或时效约束，不能写回')
            moves = [{'visit_id': vid, 'driver_id': run.driver_id, 'position': index + 1}
                     for index, vid in enumerate(candidate['order'])]
            context = route_context(project, driver)
            # move() rolls back and expires the session before saving. Keep the
            # historical run values used by the callback instead of refreshing
            # them after the source solution has been replaced.
            choice_run = SimpleNamespace(id=run.id, project_id=pid, solution_id=run.solution_id,
                                         project_version=run.project_version, knowledge_version=run.knowledge_version)
            conversation_id = run.conversation_id
            stored_result = run.result_json

            def finish(solution):
                nonlocal response
                db.refresh(run)
                self._assert_undecided(db, run_id)
                self._event(db, run, 'writing', {'message': '正在写回候选站序', 'candidate_id': data.candidate_id})
                record_choice(db, choice_run, project, user_key, analysis, context, data.candidate_id, data.reason, solution)
                result = json.loads(stored_result) if stored_result else {}
                result['applied'] = {'candidate_id': data.candidate_id, 'solution_id': solution['id'],
                                     'project_version': solution['project_version']}
                run.result_json = json.dumps(result, ensure_ascii=False)
                db.add(TacMessage(conversation_id=conversation_id, role='assistant',
                                  content=f"已写回候选 {data.candidate_id}，方案 v{solution['version_no']}。"))
                self._event(db, run, 'completed', {'message': '已写回并核对', 'solution_id': solution['id']})
                response = {'solution': solution, 'run': self._snapshot_response(db, run), 'changed': True}
                persist_response(db, response)

            response = None
            solution_edits.move(db, run.solution_id, moves, str(data.if_match), on_saved=finish)
            return response

    def takeover(self, pid, run_id, user_key):
        with self.sessions() as db:
            run = self._owned(db, pid, run_id, user_key)
            run.takeover_requested = 1
            if run.state in ('queued', 'running'):
                run.state = 'taken_over'; run.phase = 'taken_over'
            if not db.scalar(select(TacEvent.id).where(TacEvent.run_id == run.id, TacEvent.phase == 'taken_over')):
                self._event(db, run, 'taken_over', {'message': '人工已接手'})
            self._commit(db, run)
            return self.get(pid, run_id, user_key)

    def events(self, pid, run_id, user_key, after=0):
        with self.sessions() as db:
            self._owned(db, pid, run_id, user_key)
            rows = list(db.scalars(select(TacEvent).where(TacEvent.run_id == run_id, TacEvent.seq > after).order_by(TacEvent.seq)))
            return [self._event_payload(row) for row in rows]

    def get(self, pid, run_id, user_key):
        with self.sessions() as db:
            run = self._owned(db, pid, run_id, user_key)
            return self._snapshot_response(db, run)

    def _snapshot_response(self, db, run):
        messages = list(db.scalars(select(TacMessage).where(TacMessage.conversation_id == run.conversation_id).order_by(TacMessage.id)))
        events = list(db.scalars(select(TacEvent).where(TacEvent.run_id == run.id).order_by(TacEvent.seq)))
        stored = db.get(TacRouteChoice, run.id)
        choice = json.loads(stored.payload_json) if stored else None
        return {'choice': {key: choice[key] for key in ('kind', 'candidate_id', 'reason')} if choice else None,
                'run': self._run_summary(run), 'events': [self._event_payload(row) for row in events],
                'analysis': json.loads(run.candidate_json) if run.candidate_json and run.candidate_json != '{}' else None,
                'result': json.loads(run.result_json) if run.result_json and run.result_json != '{}' else None,
                'messages': [{'id': row.id, 'role': row.role, 'content': row.content,
                              'metadata': json.loads(row.metadata_json), 'created_at': row.created_at} for row in messages]}

    def _owned(self, db, pid, run_id, user_key):
        run = db.get(TacRun, run_id)
        if run is None or run.project_id != pid:
            raise AppError(404, 'E_NOT_FOUND', 'TAC 任务不存在')
        conversation = db.get(TacConversation, run.conversation_id)
        if conversation.user_key != user_key:
            raise AppError(403, 'E_FORBIDDEN', '无权访问此 TAC 任务')
        return run

    @staticmethod
    def _event_payload(row):
        return {'run_id': row.run_id, 'seq': row.seq, 'phase': row.phase,
                'payload': json.loads(row.payload_json), 'created_at': row.created_at}

    @staticmethod
    def _run_summary(run):
        if run is None:
            return None
        return {'run_id': run.id, 'conversation_id': run.conversation_id, 'project_id': run.project_id,
                'driver_id': run.driver_id, 'solution_id': run.solution_id, 'project_version': run.project_version,
                'intent': run.intent, 'state': run.state, 'phase': run.phase,
                'model': {'provider': run.model_provider, 'name': run.model_name, 'config_id': run.model_config_id},
                'knowledge': {'version': run.knowledge_version, 'sha256': run.knowledge_hash},
                'error': json.loads(run.error_json) if run.error_json else None,
                'created_at': run.created_at, 'updated_at': run.updated_at}
