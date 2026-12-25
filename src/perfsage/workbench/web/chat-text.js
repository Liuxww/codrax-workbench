async function readChatStream(body,onEvent,serviceError){
  const reader=body.getReader(),decoder=new TextDecoder();
  let pending='',result;
  try{
    while(true){
      const {value,done}=await reader.read();
      pending+=decoder.decode(value || new Uint8Array(),{stream:!done});
      if(pending.length>262144)throw serviceError('invalid_response','回答数据超过限制。');
      let end;
      while((end=pending.indexOf('\n'))>=0){
        const line=pending.slice(0,end);pending=pending.slice(end+1);
        if(!line.trim())continue;
        const event=JSON.parse(line);
        if(event.type==='error')throw serviceError(event.error_code,event.message || '回答暂未完成。');
        if(event.type==='result')result=event.result;else onEvent(event);
      }
      if(done)break;
    }
    if(!result)throw serviceError('invalid_response','回答连接中断，请重试；不会自动提交任务。');
    return result;
  }finally{await reader.cancel().catch(()=>{});}
}

// A quick query can return several independently cited views of one frame.
// Only collapse the older four-state summary when the detailed view agrees.
function traceChatLines(text) {
  const parts=text.split(/\n{2,}/),output=[];
  let fenced=false;
  for(let i=0;i<parts.length;i++){
    let block=parts[i];
    if(fenced||/^\s*\x60{3}/m.test(block)){
      if((block.match(/^\s*\x60{3}/gm)||[]).length%2)fenced=!fenced;
      output.push(block);continue;
    }
    // Quick results may be adjacent without a blank line between them.
    const chunks=block.split(/\n(?=报告选帧 \[\d+\]，Trace 快查实测\n)/);
    if(chunks.length>1){
      block=chunks.shift();
      parts.splice(i+1,0,...chunks);
    }
    // Keep the frame reference clickable without showing internal trace coordinates.
    const start=block.search(/报告选帧 \[\d+\]，Trace 快查实测\n(?:目标 )?VSync \d+ · TID \d+ · (?:整帧|自选区间) /);
    if(start<0){output.push(block);continue;}
    if(start)output.push(block.slice(0,start).trimEnd());
    const [label,window,...rows]=block.slice(start).split('\n');
    const origin=window.match(/^(?:目标 )?VSync (\d+) · TID (\d+) · (整帧|自选区间) \[\d+, \d+\) ns/);
    if(!origin||window.includes('同窗对端')){
      output.push(block.slice(start));continue;
    }
    const baseline=rows[0]?.match(/^确认基线 VSync (\d+) · TID \d+ · 整帧 /);
    if(baseline)rows.shift();
    if(!rows.length&&parts[i+1]?.includes(' | '))rows.push(...parts[++i].split('\n'));
    const title=baseline?'目标 VSync '+origin[1]+' · 基线 VSync '+baseline[1]:'VSync '+origin[1];
    const prefix=label+'\n'+window+'\n';
    const views=[rows];
    while(!baseline&&parts[i+1]?.startsWith(prefix))views.push(parts[++i].slice(prefix.length).split('\n'));
    const scheduler=views.find(lines=>lines.length===1&&/^运行 [\d.]+ ms，等 CPU /.test(lines[0]));
    output.push('### '+title+' '+label.match(/\[\d+\]/)[0]);
    if(origin[3]==='自选区间')output.push('TID '+origin[2]+' · 自选区间'+window.slice(origin[0].length));
    if(scheduler){
      const states=scheduler[0].split('，').map(field=>field.match(/^(.+) ([\d.]+ ms)$/));
      if(states.every(Boolean)){
        output.push(states.map(s=>s[1]).join(' | ')+'\n'+states.map(()=>'---').join(' | ')+'\n'+states.map(s=>s[2]).join(' | '));
        const next=parts[i+1]?.split('\n');
        const duration=window.match(/调度覆盖 [\d.]+ ms \/ ([\d.]+ ms)/)?.[1];
        if(next&&states[4]?.[1]==='I/O 等待'&&next[0]===label&&duration&&next[1]==='VSync '+origin[1]+'，TID '+origin[2]+'，报告窗口 '+duration+'。'&&
           next[2]?.startsWith('裁片调度覆盖 ')&&['running','runnable','sleep','blocked'].every(
             (name,j)=>states[j]&&next[2].includes(name+' '+states[j][2]))&&
           next.slice(3).every(line=>/^(原生量测仅读到部分记录。|上述调度状态未覆盖 [\d.]+ ms，未覆盖部分原因未知。|四项状态未计入 [\d.]+ ms，此处不含 I\/O 等待。)$/.test(line))){
          if(next.includes('原生量测仅读到部分记录。')&&!window.includes('仅据可见记录'))output.push('原生量测仅读到部分记录。');
          i++;
        }
        views.splice(views.indexOf(scheduler),1);
      }
    }
    for(const lines of views){
      if(!lines.length)continue;
      // Older saved query results used a bare pipe-separated header.
      const width=lines[0].split(' | ').length;
      if(width>1&&lines[1]?.split(' | ').length===width&&!/^[\s|:-]+$/.test(lines[1]))
        lines.splice(1,0,Array(width).fill('---').join(' | '));
      // A measurement token may end mid-sentence. Keep prose outside the last cell.
      const last=lines.length-1;
      const tail=lines[last].includes(' | ')&&lines[last].match(/ ms。([^|]*)$/);
      if(width>1&&tail)lines[last]=lines[last].slice(0,tail.index+3);
      if(width>1&&lines[1]?.includes('---')){
        const headers=lines[0].split(' | ');
        const lockSummary=headers.join(' ')==='n lock max first last';
        const labels={n:'记录数',total:'累计时长',dur:'时长',max:'单次最长',lock:'锁竞争累计时长',
          state:'线程状态',overlap:'重叠时长',side:'版本',covered:'覆盖时长',cut:'是否截断',
          clipped:'是否截断',目标有裁剪:'目标是否截断',基线有裁剪:'基线是否截断',
          running:'运行',sleep:'睡眠',onrun:'运行重叠',onsleep:'睡眠重叠'};
        const columns=headers.map((key,index)=>{
          const [,side,metric]=key.match(/^(?:(target|baseline|delta)_)?(.*)$/);
          const prefix={target:'目标',baseline:'基线'}[side]||'';
          if(side==='delta'&&labels[metric])return labels[metric]+'差值';
          if(key==='差值'&&headers[0].startsWith('target_')&&headers.length>3){
            const name=headers[0].slice(7);
            if(labels[name])return labels[name]+'差值';
          }
          if(key==='cut'&&headers.includes('baseline_n')&&headers.filter(x=>x==='cut').length===2)
            return (index===headers.indexOf('cut')?'目标':'基线')+'是否截断';
          if(key==='n'&&headers.includes('baseline_n'))return '目标记录数';
          return labels[metric]?prefix+labels[metric]:key;
        });
        if(lockSummary){
          columns.splice(3);
          for(let j=1;j<lines.length;j++)lines[j]=lines[j].split(' | ').slice(0,3).join(' | ');
        }
        if(headers[0]==='state'){
          for(let j=2;j<lines.length;j++)lines[j]=lines[j].replace(/^(sleep|running|runnable|blocked|iowait) \|/,
            (_,key)=>({sleep:'睡眠',running:'运行',runnable:'等 CPU',blocked:'阻塞',iowait:'I/O 等待'})[key]+' |');
        }
        if(columns.some(label=>label.endsWith('是否截断'))){
          for(let j=2;j<lines.length;j++){
            if(lines[j]==='clipped=1 仅为窗口内片段。'){
              lines[j]='被截断的调用只统计了所选时间范围内的部分，无法确定完整耗时。';
              continue;
            }
            const values=lines[j].split(' | ');
            if(values.length===columns.length)lines[j]=values.map((v,k)=>
              columns[k].endsWith('是否截断')&&/^[01]$/.test(v)?(v==='1'?'是':'否'):v).join(' | ');
          }
        }
        lines[0]=columns.join(' | ');
      }
      output.push(lines.join('\n'));
      if(width>1&&tail?.[1])output.push(tail[1]);
    }
  }
  return output.join('\n\n');
}

function renderChatText(content,text,user=false,sources=[]) {
  function node(tag,text,className) {
    const item=document.createElement(tag);
    if(text!=null)item.textContent=text;
    if(className)item.className=className;
    return item;
  }
  function chatInline(parent,text,frameTitle='') {
    const pattern=/(\*\*([^*\n]+)\*\*|`([^`\n]+)`|\[([^\]\n]+)\]\(([^\s)]+)\)|〔?\[(\d+)\]〕?)/g;
    let start=0,match;
    while((match=pattern.exec(text))) {
      if(match.index>start) parent.append(document.createTextNode(text.slice(start,match.index)));
      if(match[2]) parent.append(node('strong',match[2]));
      else if(match[3]) parent.append(node('code',match[3]));
      else if(match[6]){
        const source=sources.find(row=>String(row.reference)===match[6]);
        if(!source?.text)parent.append(document.createTextNode(frameTitle || match[0]));
        else{
          const button=node('button',frameTitle || '['+match[6]+']','chat-ref');
          button.type='button';button.title='查看报告证据 '+match[6];
          button.setAttribute('aria-expanded','false');
          const excerpt=node('span',undefined,'chat-excerpt');
          excerpt.hidden=true;
          button.addEventListener('click',()=>{
            excerpt.hidden=!excerpt.hidden;
            excerpt.textContent=excerpt.hidden?'':source.text;
            button.setAttribute('aria-expanded',String(!excerpt.hidden));
          });
          parent.append(button,excerpt);
        }
      }
      else {
        let url;try {url=new URL(match[5],location.origin);}catch {}
        if(url && ['https:','http:'].includes(url.protocol)) {
          const link=node('a',match[4]);link.href=url.href;link.rel='noopener noreferrer';link.target='_blank';parent.append(link);
        } else parent.append(document.createTextNode(match[0]));
      }
      start=pattern.lastIndex;
    }
    if(start<text.length) parent.append(document.createTextNode(text.slice(start)));
  }
  text=String(text ?? '');content.replaceChildren();content.dataset.rawText=text;
  content.className=user?'chat-message-text':'chat-message-text chat-prose';
  if(user) {content.textContent=text;return;}
  text=text.replace(/\r\n/g,'\n');
  if(text.includes('，Trace 快查实测'))text=traceChatLines(text);
  const lines=text.split('\n');let i=0;
  const add=(tag,value,parent=content)=>{const item=node(tag);chatInline(item,value);parent.append(item);return item;};
  const cells=line=>line.trim().replace(/^\\?\||(?<!\\)\|$/g,'').split(/(?<!\\)\|/).map(x=>x.trim().replace(/\\\|/g,'|'));
  const hasHeader=i=>lines[i].includes('|') && i+1<lines.length &&
    /^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)+\|?\s*$/.test(lines[i+1]);
  // Earlier evidence filtering sometimes left just the cited rows.
  const bareRow=line=>/^\s*\\?\|.*(?<!\\)\|\s*$/.test(line)&&cells(line).length>1&&!/^[-\s|:]+$/.test(line);
  const tableStart=i=>hasHeader(i)||bareRow(lines[i])&&
    (/\[\d+\]/.test(lines[i])||bareRow(lines[i+1])&&cells(lines[i]).length===cells(lines[i+1]).length);
  while(i<lines.length) {
    const line=lines[i];
    if(!line.trim()) {i++;continue;}
    if(/^```/.test(line.trim())) {
      const body=[];i++;while(i<lines.length && !/^```/.test(lines[i].trim())) body.push(lines[i++]);
      const pre=node('pre');pre.append(node('code',body.join('\n')));content.append(pre);i++;continue;
    }
    if(tableStart(i)) {
      const wrap=node('div',undefined,'chat-table-wrap'),table=node('table'),body=node('tbody');
      const header=hasHeader(i),columns=cells(line);
      if(header&&/运行|等待|睡眠|阻塞|耗时|时长|记录数/.test(line))table.className='chat-trace-table';
      if(header){
        const head=node('thead'),row=node('tr');
        columns.forEach(value=>add('th',value,row));head.append(row);table.append(head);
        i+=2;
      }
      while(i<lines.length && (header?lines[i].includes('|'):bareRow(lines[i])) && !hasHeader(i)){
        const values=cells(lines[i]);
        if(values.length!==columns.length)break;
        if(!header||values.slice(1).some(value=>value.length>24))table.className='chat-evidence-table';
        // Older answers can include query terminology directly in cited evidence rows.
        if(/\[\d+\]/.test(lines[i])){
          values[0]=values[0].replace(/切片可见历时$/,'已记录的总时长')
            .replace(/单次可见区间$/,'每次调用的起止时间（记录范围内）')
            .replace(/的 running 片段数$/,'分几段运行')
            .replace(/最大单条锁竞争排他睡眠$/,'单次锁竞争中最长的睡眠时间（不含子调用）');
          for(let k=1;k<values.length;k++)values[k]=values[k].replace(/([，（])clipped=([01])(?=[，；）]|$)/g,
            (_,before,flag)=>before+(flag==='1'?'记录不完整':'未截断'));
        }
        const row=node('tr');values.forEach(value=>add('td',value,row));body.append(row);i++;
      }
      table.append(body);wrap.append(table);content.append(wrap);continue;
    }
    const heading=/^\s*(#{1,3})\s+(.+)$/.exec(line);
    if(heading) {
      const frame=heading[2].match(/^((?:目标 )?VSync \d+(?: · 基线 VSync \d+)?) (\[\d+\])$/);
      if(frame){
        const title=node('h4');chatInline(title,frame[2],frame[1]);content.append(title);
      }else add('h'+(heading[1].length+1),heading[2]);
      i++;continue;
    }
    const bullet=/^\s*(?:[-*]|\d+[.)])\s+(.+)$/.exec(line);
    if(bullet) {
      const ordered=/^\s*\d/.test(line),list=node(ordered?'ol':'ul');
      while(i<lines.length) {const next=(ordered?/^\s*\d+[.)]\s+(.+)$/:/^\s*[-*]\s+(.+)$/).exec(lines[i]);if(!next) break;add('li',next[1],list);i++;}
      content.append(list);continue;
    }
    const paragraph=[line];i++;
    while(i<lines.length && lines[i].trim() && !/^\s*(?:#{1,3}\s|[-*]\s|\d+[.)]\s|```)/.test(lines[i]) && !tableStart(i)) paragraph.push(lines[i++]);
    add('p',paragraph.join('\n'));
  }
}
