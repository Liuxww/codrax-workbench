"""Account-owned analysis methods and frozen private foreground requests."""
import json
import re

from .chat_input import validate_message
from .contracts import WorkbenchError, fields
from .storage import encode, identity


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
        name, body = value['name'], value['body']
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 80:
            raise WorkbenchError('invalid_skill', message='Skill 名称须为 1 至 80 个字符。')
        body, _ = validate_message(dict(message=body))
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
