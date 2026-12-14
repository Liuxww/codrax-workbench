"""Account-owned analysis methods and frozen private foreground requests."""
import json
import re

from .chat_input import validate_message
from .contracts import WorkbenchError, fields
from .storage import encode, identity


def skill_draft(value):
    fields(value, ('name', 'body'), ('name', 'body'))
    name = value['name']
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 80:
        raise WorkbenchError('invalid_skill', message='Skill 名称须为 1 至 80 个字符。')
    body, _ = validate_message(dict(message=value['body']))
    return dict(name=name.strip(), body=body)


SKILL_CREATOR = (
    '你是 codrax 内置的 Skill Creator，负责创建和修订可复用的性能分析技能。'
    '先从描述判断使用场景、产物、必须保留的约束。只有缺少会改变方法的关键内容时才询问一个问题。'
    '编写技能时，按适用范围、调查步骤、输出与停止条件组织全文。为关键步骤写清输入证据、执行动作和判定条件。'
    '涉及 Trace 时写清如何确认任务、平台、文件、线程、时间基准和授权窗口，以及点位缺失时能下什么结论。'
    '保留用户已有要求；已有草稿时按反馈修订，避免重写无关部分。收录能改变分析决策的指引，'
    '用一个能验证行为的简短例子代替泛泛的建议。不要假定平台、点位、时间窗或结论。'
    '只返回 JSON。需要澄清时返回 question（最多 240 字）。'
    '可以编写时返回 name（最多 80 字）和 body（最多 4096 字）。'
)


async def generate_draft(model, description, existing=None):
    import asyncio
    import httpx
    from ..vnext.llm_runner import authorization_headers

    description, _ = validate_message(dict(message=description))
    if existing is not None:
        description = json.dumps(dict(request=description,draft=skill_draft(existing)),ensure_ascii=False)
    if not model or not model.get('enabled'):
        raise WorkbenchError('skill_draft_unavailable', 503, message='对话模型未启用，可先使用内置模板。')
    from ..model_pool import dispatch
    async def create(endpoint):
        payload = dict(model=endpoint['model'], max_tokens=2048,
            response_format=dict(type='json_object'), messages=[
                dict(role='system', content=SKILL_CREATOR),
                dict(role='user', content=description)])
        if 'thinking' in endpoint:
            payload['thinking'] = dict(type=endpoint['thinking'])
        async with httpx.AsyncClient(timeout=model['timeout_seconds'], trust_env=False) as client:
            response = await client.post(endpoint['url'], json=payload, headers=authorization_headers(endpoint))
            response.raise_for_status()
        return response
    try:
        response = await asyncio.wait_for(dispatch(model, create, failover=True), model['timeout_seconds'])
        draft = json.loads(response.json()['choices'][0]['message']['content'])
        if isinstance(draft,dict) and set(draft)=={'question'}:
            question,_=validate_message(dict(message=draft['question']))
            if len(question)>240:raise ValueError('skill clarification exceeds limit')
            return dict(question=question)
        return skill_draft(draft)
    except (httpx.HTTPError, asyncio.TimeoutError, KeyError, IndexError, TypeError, ValueError, WorkbenchError) as error:
        raise WorkbenchError('skill_draft_unavailable', 503, message='本次未能生成 Skill 草稿，可以重试或使用模板。') from error


class PersonalSkills:
    def __init__(self, store):
        self.store = store

    def list(self, owner):
        with self.store.db() as db:
            return [dict(row) for row in db.execute(
                'SELECT id,name,version FROM personal_skills WHERE owner=? ORDER BY name,id', (owner,))]

    def get(self, owner, skill_id):
        with self.store.db() as db:
            row = db.execute('SELECT id,name,body,version FROM personal_skills WHERE owner=? AND id=?',
                             (owner, skill_id)).fetchone()
        if not row:
            raise WorkbenchError('not_found', 404)
        return dict(row)

    def save(self, owner, value, skill_id=None):
        draft = skill_draft({key: value[key] for key in ('name', 'body')})
        name, body = draft['name'], draft['body']
        if skill_id and type(value['version']) is not int:
            raise WorkbenchError('invalid_skill')
        with self.store.db(write=True) as db:
            if skill_id:
                changed = db.execute('UPDATE personal_skills SET name=?,body=?,version=version+1 '
                                     'WHERE owner=? AND id=? AND version=?',
                                     (name.strip(), body, owner, skill_id, value['version']))
                if not changed.rowcount:
                    if not db.execute('SELECT 1 FROM personal_skills WHERE owner=? AND id=?',(owner,skill_id)).fetchone():
                        raise WorkbenchError('not_found', 404)
                    raise WorkbenchError('skill_changed', 409, message='Skill 版本已变化，请刷新后重新选择。')
                version = value['version'] + 1
            else:
                skill_id, version = identity('skill'), 1
                db.execute('INSERT INTO personal_skills VALUES(?,?,?,?,?)',(skill_id,owner,name.strip(),body,version))
        return dict(id=skill_id, name=name.strip(), body=body, version=version)

    def delete(self, owner, skill_id, version):
        if type(version) is not int:
            raise WorkbenchError('invalid_skill')
        with self.store.db(write=True) as db:
            if not db.execute('DELETE FROM personal_skills WHERE owner=? AND id=? AND version=?',
                              (owner, skill_id, version)).rowcount:
                raise WorkbenchError('skill_unavailable', 409, message='Skill 不存在或版本已变化，请刷新列表。')

    def resolve(self, owner, reference):
        fields(reference, ('id','version'), ('id','version'))
        if not isinstance(reference['id'],str) or not re.fullmatch(r'skill-[a-f0-9]{32}',reference['id']) or type(reference['version']) is not int:
            raise WorkbenchError('invalid_skill')
        skill = self.get(owner,reference['id'])
        if skill['version'] != reference['version']:
            raise WorkbenchError('skill_changed',409,message='Skill 版本已变化，请重新选择本轮版本。')
        return skill

    def freeze(self, owner, job_id, skill, request):
        method_id = identity('method')
        with self.store.db(write=True) as db:
            db.execute('INSERT INTO inquiry_methods VALUES(?,?,?,?)',
                       (method_id, owner, job_id, encode(dict(skill=skill, request=request))))
        return method_id

    def restore(self, owner, job_id, method_id):
        with self.store.db() as db:
            row = db.execute('SELECT snapshot FROM inquiry_methods WHERE id=? AND owner=? AND job_id=?',
                             (method_id,owner,job_id)).fetchone()
        if not row:
            raise WorkbenchError('not_found',404)
        return json.loads(row['snapshot'])
