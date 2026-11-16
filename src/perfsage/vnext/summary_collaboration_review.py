"""Contracts for concise delegation and evidence-first final review."""
CONTRACT = 'collaboration-fact-review/2'


def operation_review_schema(answer):
    """Review prose without rewriting saved evidence or root memberships."""
    paths=['summary','other_issues','limitations']
    paths.extend('highlights/%d/text'%i for i,_ in enumerate(answer.get('highlights',[])))
    for i,issue in enumerate(answer.get('issues',[])):
        paths.extend('issues/%d/%s'%(i,key) for key in ('title','detail','recommendation'))
        for j,_ in enumerate(issue.get('patterns',[])):
            paths.extend('issues/%d/patterns/%d/%s'%(i,j,key) for key in ('name','finding','uncertainty'))
    return dict(type='object',additionalProperties=False,required=['amendments'],properties=dict(
        amendments=dict(type='array',maxItems=16,items=dict(type='object',additionalProperties=False,
            required=['path','value'],properties=dict(path=dict(type='string',enum=paths),
                value=dict(type='string',minLength=1,maxLength=2000))))))


def apply_operation_review(answer,review):
    import copy
    from jsonschema import Draft202012Validator
    errors=list(Draft202012Validator(operation_review_schema(answer)).iter_errors(review))
    if errors:raise ValueError('invalid operation final amendments: '+errors[0].message)
    paths=[item['path'] for item in review['amendments']]
    if len(paths)!=len(set(paths)):raise ValueError('operation review amendment paths must be distinct')
    result=copy.deepcopy(answer)
    for item in review['amendments']:
        pieces=item['path'].split('/');parent=result
        for piece in pieces[:-1]:parent=parent[int(piece)] if isinstance(parent,list) else parent[piece]
        parent[pieces[-1]]=item['value']
    return result


def model_measurements(evidence):
    """Keep the full provenance ledger host-side; deliver reasoning fields once."""
    keys=('id','label','value_ns','source_id','thread_id','thread_group_id','start_ns','end_ns',
          'quantity','caliber','metric','producer','evidence_id','producer_scope')
    return [{key:value for key,value in fact.items() if key in keys}
            for fact in evidence.measurements.facts.values()]


def model_measurement_table(evidence):
    """Lossless columnar transport; avoid repeating field names per scalar."""
    records=model_measurements(evidence)
    columns=list(dict.fromkeys(key for row in records for key in row))
    return dict(columns=columns,rows=[[row.get(key) for key in columns] for row in records],
                encoding='Each row follows columns; null means the source field was not provided.')


def enabled(evidence):
    return evidence.packet.get('review_contract') == CONTRACT


def operation_context_status(evidence,refs):
    return 'provided' if any(a.get('role')=='operation' and any(
        ref in evidence.seen and (ref==a['id'] or ref.startswith(a['id']+':page:')) for ref in refs)
        for a in evidence.assets.values()) else 'scope_limited'


def extend_schema(schema, phase):
    text = dict(type='string', minLength=1)
    refs = dict(type='array', minItems=1, maxItems=16, items=text)
    if phase in ('triage','screening_review'):
        card = dict(type='object', additionalProperties=False, properties=dict(
            question=text, known_evidence=refs, competing_explanations=dict(type='array', minItems=2, maxItems=3, items=text),
            requested_evidence=text, stop_condition=text), required=[
                'question','known_evidence','competing_explanations','requested_evidence','stop_condition'])
        schema['properties']['task_cards'] = dict(type='array', maxItems=3, items=card)
        schema['properties']['answer_markdown']['maxLength'] = 1800
        schema['required'] += ['task_cards']
        if phase == 'triage':
            schema['properties']['operation_context'] = dict(enum=['provided','scope_limited'])
            schema['required'] += ['operation_context']
    if phase == 'synthesis':
        item = dict(type='object', additionalProperties=False, properties=dict(
            claim_id=text, verdict=dict(enum=['supported','corrected','unsupported','scope_limited']),
            explanation=dict(type='string',minLength=1,maxLength=240),
            conclusion=dict(type='string',minLength=1,maxLength=240,pattern=r'^[^0-9{}]*$'),
            measurement_refs=dict(type='array',maxItems=4,uniqueItems=True,items=text),
            evidence_refs=dict(type='array',minItems=1,maxItems=8,items=text)),
            required=['claim_id','verdict','explanation','conclusion','measurement_refs','evidence_refs'])
        schema['properties']['claim_reviews'] = dict(type='array', maxItems=32, items=item)
        schema['properties']['answer_markdown']['maxLength'] = 16000
        schema['properties']['selected_claim_ids']=dict(type='array',minItems=1,maxItems=16,uniqueItems=True,items=text)
        schema['required'] += ['selected_claim_ids']
        schema['properties']['unknowns'] = dict(type='array',maxItems=6,items=dict(type='string',minLength=1,maxLength=140,pattern=r'^[^0-9{}]*$'))
        schema['required'] += ['claim_reviews']
    return schema


def claims(stages):
    deep = stages.get('deep') or {}
    result = [dict(id='deep:'+str(i+1),text=finding['text'],source_type='unverified_agent_claim')
              for i,finding in enumerate(deep.get('findings', []))]
    # The body is audited too: legacy drafts can contradict their own findings.
    if deep.get('answer_markdown'):
        result.append(dict(id='deep:body', kind='explanation', text=deep['answer_markdown']))
    if stages.get('historical_final'):
        result.append(dict(id='historical-final:body', kind='previous_unverified_answer', text=stages['historical_final']))
    return result


def validate_contract(value, phase, evidence):
    if phase in ('triage','screening_review'):
        cards = value['task_cards']
        if bool(cards) != (value['needs_deep'] if phase == 'triage' else not value['approve_filter']):
            raise ValueError('task cards must correspond to important unanswered investigation')
        for card in cards:
            evidence.refs(card['known_evidence'])
            if card['question'].strip() == evidence.packet['question'].strip():
                raise ValueError('task card must narrow the original question')
        if phase == 'triage' and value['operation_context'] == 'provided' and operation_context_status(evidence,value['evidence_refs'])!='provided':
            raise ValueError('no registered operation-level facts were provided')
    if phase == 'synthesis':
        validate_reviews(value['claim_reviews'],evidence)
        for text in value['unknowns']:
            qualitative_unknown(text)
        if value['answer_markdown']!=assemble(value['selected_claim_ids'],value['unknowns'],value['claim_reviews'],evidence):
            raise ValueError('final answer must preserve the canonical measurement projection and reviewed text')


def validate_reviews(reviews,evidence):
    errors = review_errors(reviews,evidence)
    if errors:
        raise ValueError(str(errors))


def source_only(row):
    refs=row.get('evidence_refs',[])+row.get('measurement_refs',[])
    return bool(refs) and all(ref in ('deep-result','triage-result') for ref in refs)


def admit_reviews(reviews):
    """Evidence admission may lower confidence; never infer or promote a cause."""
    admitted=[]
    for row in reviews:
        if row.get('verdict')=='supported' and isinstance(row.get('evidence_refs'),list) and isinstance(row.get('measurement_refs'),list) and source_only(row):
            row=dict(row,verdict='scope_limited')
        admitted.append(row)
    return admitted


def review_errors(reviews,evidence):
    from jsonschema import Draft202012Validator
    schema=extend_schema(dict(properties=dict(answer_markdown={}),required=[]),'synthesis')['properties']['claim_reviews']
    errors=[]
    for error in Draft202012Validator(schema).iter_errors(reviews):
        path=list(error.path)
        identity=reviews[path[0]].get('claim_id') if path and isinstance(path[0],int) and isinstance(reviews[path[0]],dict) else None
        errors.append(dict(field='/'.join(str(x) for x in path),claim_id=identity,error=error.message))
    structural_count=len(errors)
    if not isinstance(reviews,list):
        return errors
    expected = {row['id'] for row in evidence.review_claims}
    present={row['claim_id'] for row in reviews if isinstance(row,dict) and isinstance(row.get('claim_id'),str)}
    if present != expected or len(reviews) != len(expected):
        errors.append(dict(field='claim_reviews',error='final review must cover every supplied claim and the draft body once',
            missing_claim_ids=sorted(expected-present),unexpected_claim_ids=sorted(present-expected)))
    # A bad sentence must not hide missing claims or invalid references. Only
    # those field errors whose other structure is valid can reach final repair.
    if any(row['field'].split('/')[-1] not in ('conclusion','explanation') for row in errors[:structural_count]):
        return errors
    for index,row in enumerate(reviews):
        try:
            evidence.refs(row['evidence_refs'])
            if row['measurement_refs']:
                if any(ref not in evidence.measurements.facts and ref not in evidence.calculations for ref in row['measurement_refs']):
                    raise ValueError('measurement_refs require existing typed fact/calc IDs')
                evidence.refs(row['measurement_refs'])
        except ValueError as error:
            errors.append(dict(field='claim_reviews/'+str(index)+'/evidence_refs',claim_id=row['claim_id'],error=str(error),
                unread_refs=[ref for ref in row['evidence_refs'] if ref not in evidence.seen],
                available_measurement_refs=[ref for ref in row['measurement_refs'] if ref in evidence.seen]))
        try:
            if isinstance(row.get('conclusion'),str):
                qualitative(row['conclusion'])
        except ValueError as error:
            errors.append(dict(field='claim_reviews/'+str(index)+'/conclusion',claim_id=row['claim_id'],error=str(error)))
        if row['verdict'] == 'supported' and source_only(row):
            errors.append(dict(field='claim_reviews/'+str(index),claim_id=row['claim_id'],
                error='a draft cannot serve as independent support for its own claim; downgrade to scope_limited/unsupported if no independent evidence exists'))
    return errors


def qualitative(text):
    import re
    if re.search(r'[0-9{}]|(?:fact|calc):',text):
        raise ValueError('interpretation must be qualitative; select typed measurement_refs instead of copying numbers or placeholders')
    for clause in re.split(r'[，。；;\n]',text):
        cpu=re.search(r'运行时间|运行时长|running|CPU',clause,re.I)
        wall=re.search(r'traversal|遍历跨度|遍历时长|墙钟|span|调用.{0,8}(?:跨度|时长)',clause,re.I)
        arithmetic=re.search(r'差额|相减|减去|之差|超出',clause,re.I)
        if cpu and wall and arithmetic and not re.search(r'不能|不可|不得|不应|无法|禁止',clause):
            raise ValueError('derived arithmetic belongs in typed native calculations, not interpretation; CPU time minus span wall time is invalid, not an unattributed remainder')


def final_repairable(errors):
    """Only bounded prose repairs can be deferred; identities and refs must pass."""
    claims={row['claim_id'] for row in errors if row.get('claim_id')}
    unknowns={row['field'].split('/')[-1] for row in errors if row['field'].startswith('unknowns/')}
    return bool(errors) and len(claims)<=8 and len(unknowns)<=3 and all(
        (row.get('claim_id') and row['field'].split('/')[-1] in ('conclusion','explanation')) or
        (row['field'].startswith('unknowns/') and row['field'].split('/')[-1].isdigit()) for row in errors)


def qualitative_unknown(text):
    qualitative(text)
    import re
    for clause in re.split(r'[，。；;\n]',text):
        premise=re.search(r'(?:同进程|同一进程|不同进程|异进程)(?:的)?(?:背景|后台|GC|线程|任务|工作)',clause)
        if premise and not re.search(r'(?:不能|不可|无法|未能).{0,6}(?:断言|认定|判定|证明|确认|称)',clause[:premise.start()]):
            raise ValueError('unknown questions must not assume process identity; use the typed TGID ledger and state process attribution is unknown when unproven')


def amend_unknowns(unknowns,amendments):
    indexes=[row['index'] for row in amendments]
    if len(indexes)>3 or len(set(indexes))!=len(indexes) or any(type(i) is not int or not 0<=i<len(unknowns) for i in indexes):
        raise ValueError('unknown amendments must narrow at most three distinct existing questions')
    result=list(unknowns)
    for row in amendments:result[row['index']]=row['text']
    for text in result:qualitative_unknown(text)
    return result


def primary_checks(evidence):
    return {key:value for key,value in evidence.calculations.items() if
        value.get('label','').endswith(':pre_doFrame_distance') or
        value.get('label') in ('observation.duration:reference_difference',
                              'doFrame.wall:reference_difference','doFrame.running:reference_difference',
                              'pre_doFrame_distance:reference_difference')}


def selectable_claims(claims):
    individual=[row['id'] for row in claims if not row['id'].endswith(':body')]
    return individual or [row['id'] for row in claims]


def amend_reviews(reviews,amendments,evidence):
    """A bounded independent final audit may withdraw or narrow prior text."""
    identities=[row['claim_id'] for row in amendments]
    if len(amendments)>8 or len(set(identities))!=len(identities) or not set(identities).issubset(
            row['claim_id'] for row in reviews):
        raise ValueError('final amendments must identify at most eight distinct existing claims')
    originals={row['claim_id']:row for row in reviews}
    amendments=[dict(row,measurement_refs=originals[row['claim_id']]['measurement_refs']) for row in amendments]
    amendments=[dict(row,verdict='scope_limited' if originals[row['claim_id']]['verdict'] in ('unsupported','scope_limited') else 'corrected')
        if row['verdict']=='supported' and row!=originals[row['claim_id']] else row for row in amendments]
    changes={row['claim_id']:row for row in amendments}
    result=[changes.get(row['claim_id'],row) for row in reviews]
    validate_reviews(result,evidence)
    return result


def assemble(selected,unknowns,reviews,evidence):
    """Render only LangChain-authored reviewed text in its selected order."""
    available = {row['claim_id']:row for row in reviews}
    if not 1 <= len(selected) <= 16 or len(set(selected)) != len(selected) or any(x not in available for x in selected):
        raise ValueError('final selection contains an unreviewed or duplicate claim')
    if not set(selected).issubset(selectable_claims(evidence.review_claims)):
        raise ValueError('draft-body audits are not independent findings for final publication')
    labels = dict(supported='已核验',corrected='已更正',unsupported='未证实',scope_limited='范围受限')
    lines = [labels[available[x]['verdict']]+'：'+
             ('仅为深查转述，未独立核验。' if source_only(available[x]) else '')+available[x]['conclusion'] for x in selected]
    if unknowns:
        lines.append('仍未知：'+'；'.join(unknowns))
    return measurement_table(evidence,[available[x] for x in selected])+'\n\n'+'\n\n'.join(lines)


def measurement_table(evidence,reviews):
    """Display native labels and scopes with values; never let prose rebind them."""
    from .summary_collaboration_facts import render_measurements
    roles=[evidence.packet['comparison']['target']]+evidence.packet['comparison']['candidates']
    sources={role['source_id']:('目标' if i==0 else '参考') for i,role in enumerate(roles) if role.get('source_id')}
    wanted=list(primary_checks(evidence))
    wanted.extend(key for key,fact in evidence.measurements.facts.items() if fact['label'] in (
        'observation.duration','doFrame.wall','doFrame.running') or fact['quantity']=='admitted_impact')
    wanted.extend(ref for row in reviews for ref in row['measurement_refs'])
    wanted=list(dict.fromkeys(wanted))
    if not wanted:
        return ''
    evidence.refs(wanted)
    def scope(fact):
        return '%s/TID %s/TGID %s/[%s,%s)ns' % (sources.get(fact['source_id'],fact['source_id']),
            fact['thread_id'],fact.get('thread_group_id') if fact.get('thread_group_id') is not None else '未知',
            fact['start_ns'],fact['end_ns'])
    rows=['核对测量（仅记账；不代表窗口生成规则、因果或丢帧计数）：',
          '|指标（原生名称）|身份、区间及口径|数值|','|---|---|---:|']
    for identity in wanted:
        value=render_measurements('{{'+identity+'}}',evidence.measurements.facts,evidence.calculations)
        if identity in evidence.measurements.facts:
            fact=evidence.measurements.facts[identity]
            label=fact['label']
            detail=scope(fact)+' / '+fact['caliber']+' / '+fact['producer']
            if (fact.get('producer_scope') or {}).get('causal_attribution_status')=='not_assessed':
                detail+=' / 未作因果归属'
        else:
            calc=evidence.calculations[identity]
            label=calc['label']
            detail=calc['operation']+': '+', '.join(
                sources.get(evidence.measurements.facts[x]['source_id'],'?')+'/'+evidence.measurements.facts[x]['label']
                for x in calc['fact_ids'])
        rows.append('|%s|%s|%s|' % (label.replace('|','\\|'),detail.replace('|','\\|'),value))
    return '\n'.join(rows)


def investigation_question(triage,original_question):
    header=('原始目标：'+original_question+'\n'
        '取证约束：native-A/native-B等JSON是已保存的事实快照，不是授权ftrace的完整内容。'
        '快照缺字段或子marker不证明Trace缺失；需要补证时用manifest.sources内实际小Trace的已有原生查询工具。'
        '查询范围被拒不证明能力不可用，仍有预算时应收窄到已声明保存窗或目标marker内，不扩大单次/联合额度。'
        '任务单停止条件用于收敛调查；阶段名、状态比例或覆盖阈值只算定位，不能代替额外耗时的因果解释。'
        '未闭合的关键机制须partial并保留未知，不能把未查询写成底层记录没有或硬边界。\n任务单：\n')
    return header+'\n'.join('%d. %s\n已有事实：%s\n竞争解释：%s\n仅补：%s\n停止：%s' % (
        i+1,card['question'], ', '.join(card['known_evidence']),
        '；'.join(card['competing_explanations']),card['requested_evidence'],card['stop_condition'])
        for i,card in enumerate(triage['task_cards']))


def admit_task_cards(cards,evidence):
    """Admit explicit known citation handles; annotations never become facts."""
    import re
    result=[]
    for card in cards:
        refs=[]
        for value in card['known_evidence']:
            if value in evidence.seen:
                refs.append(value)
            else:
                handles=re.findall(r'\b(?:fact|calc):[a-f0-9]+\b',value)
                if not handles:raise ValueError('task known_evidence requires explicit delivered reference IDs')
                evidence.refs(handles)
                refs.extend(handles)
        result.append(dict(card,known_evidence=list(dict.fromkeys(refs))))
    return result


def handoff_pages(evidence,task):
    """Pass the card's known measurements once, retaining original asset access."""
    wanted = {ref for card in task.get('task_cards',[]) for ref in card['known_evidence']}
    if 'measurements' in wanted:wanted.update(evidence.measurements.facts)
    if 'measurement-checks' in wanted:wanted.update(evidence.calculations)
    calculations = [value for key,value in evidence.calculations.items() if key in wanted]
    wanted.update(ref for value in calculations for ref in value['fact_ids'])
    facts = [value for key,value in evidence.measurements.facts.items() if key in wanted]
    pages = [page for page in evidence.content_pages.values()
             if page['evidence_id'] not in ('measurements','measurement-checks')]
    if facts or calculations:
        pages.append(dict(evidence_id='task-measurements',measurements=facts,calculations=calculations,
            coverage='Only task-card references and operand provenance. Original registered assets remain available.'))
    return pages
