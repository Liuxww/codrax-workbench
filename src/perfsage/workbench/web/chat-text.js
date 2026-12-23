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

function renderChatText(content,text,user=false) {
  function node(tag,text,className) {
    const item=document.createElement(tag);
    if(text!=null)item.textContent=text;
    if(className)item.className=className;
    return item;
  }
  function chatInline(parent,text) {
    const pattern=/(\*\*([^*\n]+)\*\*|`([^`\n]+)`|\[([^\]\n]+)\]\(([^\s)]+)\))/g;
    let start=0,match;
    while((match=pattern.exec(text))) {
      if(match.index>start) parent.append(document.createTextNode(text.slice(start,match.index)));
      if(match[2]) parent.append(node('strong',match[2]));
      else if(match[3]) parent.append(node('code',match[3]));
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
  const lines=text.replace(/\r\n/g,'\n').split('\n');let i=0;
  const add=(tag,value,parent=content)=>{const item=node(tag);chatInline(item,value);parent.append(item);return item;};
  const cells=line=>line.trim().replace(/^\||\|$/g,'').split('|').map(x=>x.trim());
  while(i<lines.length) {
    const line=lines[i];
    if(!line.trim()) {i++;continue;}
    if(/^```/.test(line.trim())) {
      const body=[];i++;while(i<lines.length && !/^```/.test(lines[i].trim())) body.push(lines[i++]);
      const pre=node('pre');pre.append(node('code',body.join('\n')));content.append(pre);i++;continue;
    }
    if(line.includes('|') && i+1<lines.length && /^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)+\|?\s*$/.test(lines[i+1])) {
      const wrap=node('div',undefined,'chat-table-wrap'),table=node('table'),head=node('thead'),row=node('tr');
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
