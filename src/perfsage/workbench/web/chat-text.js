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
    const block=parts[i];
    if(fenced||/^\s*\x60{3}/m.test(block)){
      if((block.match(/^\s*\x60{3}/gm)||[]).length%2)fenced=!fenced;
      output.push(block);continue;
    }
    const [label,window,...rows]=block.split('\n');
    const origin=window?.match(/^VSync (\d+) · TID (\d+) · 整帧 \[(\d+), (\d+)\) ns/);
    if(!/^报告选帧 \[\d+\]，Trace 快查实测$/.test(label)||!origin||!rows.length){
      output.push(block);continue;
    }
    const prefix=label+'\n'+window+'\n';
    const views=[rows];
    while(parts[i+1]?.startsWith(prefix))views.push(parts[++i].slice(prefix.length).split('\n'));
    const scheduler=views.find(lines=>lines.length===1&&/^运行 [\d.]+ ms，等 CPU /.test(lines[0]));
    output.push('### '+label+'\n'+window);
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
      // Older saved query results used a bare pipe-separated header.
      const width=lines[0].split(' | ').length;
      if(width>1&&lines[1]?.split(' | ').length===width&&!/^[\s|:-]+$/.test(lines[1]))
        lines.splice(1,0,Array(width).fill('---').join(' | '));
      output.push(lines.join('\n'));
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
  function chatInline(parent,text) {
    const pattern=/(\*\*([^*\n]+)\*\*|`([^`\n]+)`|\[([^\]\n]+)\]\(([^\s)]+)\)|〔?\[(\d+)\]〕?)/g;
    let start=0,match;
    while((match=pattern.exec(text))) {
      if(match.index>start) parent.append(document.createTextNode(text.slice(start,match.index)));
      if(match[2]) parent.append(node('strong',match[2]));
      else if(match[3]) parent.append(node('code',match[3]));
      else if(match[6]){
        const source=sources.find(row=>String(row.reference)===match[6]);
        if(!source?.text)parent.append(document.createTextNode(match[0]));
        else{
          const button=node('button','['+match[6]+']','chat-ref');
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
  const cells=line=>line.trim().replace(/^\||(?<!\\)\|$/g,'').split(/(?<!\\)\|/).map(x=>x.trim().replace(/\\\|/g,'|'));
  while(i<lines.length) {
    const line=lines[i];
    if(!line.trim()) {i++;continue;}
    if(/^```/.test(line.trim())) {
      const body=[];i++;while(i<lines.length && !/^```/.test(lines[i].trim())) body.push(lines[i++]);
      const pre=node('pre');pre.append(node('code',body.join('\n')));content.append(pre);i++;continue;
    }
    if(line.includes('|') && i+1<lines.length && /^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)+\|?\s*$/.test(lines[i+1])) {
      const wrap=node('div',undefined,'chat-table-wrap'),table=node('table'),head=node('thead'),row=node('tr');
      if(/运行|等待|睡眠|阻塞|耗时/.test(line))table.className='chat-trace-table';
      cells(line).forEach(value=>add('th',value,row));head.append(row);table.append(head);const body=node('tbody');i+=2;
      while(i<lines.length && lines[i].trim() && lines[i].includes('|')) {const row=node('tr');cells(lines[i++]).forEach(value=>add('td',value,row));body.append(row);}
      table.append(body);wrap.append(table);content.append(wrap);continue;
    }
    const heading=/^\s*(#{1,3})\s+(.+)$/.exec(line);
    if(heading) {add('h'+(heading[1].length+1),heading[2]);i++;continue;}
    const bullet=/^\s*(?:[-*]|\d+[.)])\s+(.+)$/.exec(line);
    if(bullet) {
      const ordered=/^\s*\d/.test(line),list=node(ordered?'ol':'ul');
      while(i<lines.length) {const next=(ordered?/^\s*\d+[.)]\s+(.+)$/:/^\s*[-*]\s+(.+)$/).exec(lines[i]);if(!next) break;add('li',next[1],list);i++;}
      content.append(list);continue;
    }
    const paragraph=[line];i++;
    while(i<lines.length && lines[i].trim() && !/^\s*(?:#{1,3}\s|[-*]\s|\d+[.)]\s|```)/.test(lines[i]) && !(lines[i].includes('|') && i+1<lines.length && /^[\s|:-]+$/.test(lines[i+1]))) paragraph.push(lines[i++]);
    add('p',paragraph.join('\n'));
  }
}
