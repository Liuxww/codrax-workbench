// Trusted offline artwork only. Neither package names nor UI strings from a trace
// are interpolated into markup. Identity selects decoration, never a trace event.
globalThis.PerfSageArtwork=(()=>{
  const catalog=[],aliases=new Map();
  for(const line of `chat|微信 09af63 com.tencent.mm com.tencent.wechat|QQ 009deb com.tencent.mobileqq|企业微信 2682e8 com.tencent.wework|钉钉 147afb com.alibaba.android.rimet|飞书 276aff com.ss.android.lark|WhatsApp 098866 com.whatsapp|Messenger 635dfa com.facebook.orca|Telegram 2196da org.telegram.messenger|WeChat 0aa965|LINE 00b956 jp.naver.line.android|Discord 5764f2 com.discord
meet|腾讯会议 2566ea com.tencent.wemeet.app|Google_Meet 04936c com.google.android.apps.tachyon|Teams 654fb8 com.microsoft.teams|Zoom 206df5 us.zoom.videomeetings
feed|小红书 f52246 com.xingin.xhs|微博 f26422 com.sina.weibo|今日头条 e63838 com.ss.android.article.news|知乎 1369f7 com.zhihu.android|腾讯新闻 296ada com.tencent.news|Facebook 1675ef com.facebook.katana|Instagram d13477 com.instagram.android|X 222530 com.twitter.android|Reddit f4531d com.reddit.frontpage|Threads 20252b com.instagram.barcelona|Pinterest c81026 com.pinterest|LinkedIn 1265ae com.linkedin.android|Snapchat cc9900 com.snapchat.android
short|抖音 202435 com.ss.android.ugc.aweme|抖音极速版 212439 com.ss.android.ugc.aweme.lite|快手 ff5321 com.smile.gifmaker|TikTok 161723 com.zhiliaoapp.musically
movie|哔哩哔哩 f36d99 tv.danmaku.bili|爱奇艺 00a657 com.qiyi.video|腾讯视频 1389f3 com.tencent.qqlive|优酷 02a0e5 com.youku.phone|芒果TV ff7812 com.hunantv.imgo.activity|斗鱼 f27825 air.tv.douyu.android|虎牙 ea8811 com.duowan.kiwi|YouTube e91c25 com.google.android.youtube|Netflix b51c30 com.netflix.mediaclient|Disney+ 143c84 com.disney.disneyplus|Twitch 8645e0 tv.twitch.android.app|Prime_Video 0280bc com.amazon.avod.thirdpartyclient
music|网易云音乐 df2845 com.netease.cloudmusic 网易云|QQ音乐 0aaa78 com.tencent.qqmusic com.tencent.qqmusic.activity|酷狗音乐 107dde com.kugou.android|汽水音乐 232549 com.luna.music|喜马拉雅 f45b37 com.ximalaya.ting.android|Spotify 139f62 com.spotify.music|YouTube_Music e82a31 com.google.android.apps.youtube.music|Apple_Music ed4163 com.apple.android.music
shop|淘宝 fc6319 com.taobao.taobao|京东 e42136 com.jingdong.app.mall|拼多多 e12528 com.xunmeng.pinduoduo|闲鱼 d59600 com.taobao.idlefish|得物 00a4b4 com.shizhuang.duapp|唯品会 df2789 com.achievo.vipshop|京东到家 25a765 com.jingdong.pdj|Amazon 223755 com.amazon.mShop.android.shopping|eBay 2865cd com.ebay.mobile|Temu f56113 com.einnovation.temu|SHEIN 161821 com.zzkko|Shopee e64524 com.shopee.sg|Lazada 5554d3 com.lazada.android
food|美团 db9700 com.sankuai.meituan|饿了么 008dde me.ele|蜂鸟众包 0b83ec me.ele.crowdsource|大众点评 ff6719 com.dianping.v1|盒马 00a5ea com.wudaokou.hippo|瑞幸咖啡 204093 com.lucky.luckincoffee
map|高德地图 2171ed com.amap.hmapp com.autonavi.minimap 高德|百度地图 2961df com.baidu.BaiduMap|Google_Maps 18895e com.google.android.apps.maps|Waze 0ca5cc com.waze
taxi|滴滴出行 fc7418 com.sdu.didi.psnger 滴滴|哈啰 1896fc com.jingyao.easybike|Uber 22232b com.ubercab|Grab 00a560 com.grabtaxi.passenger
travel|携程旅行 1470dd ctrip.android.view 携程|铁路12306 196bcd com.MobileTicket|去哪儿 12aeb6 com.Qunar|飞猪 e8a100 com.taobao.trip|Booking 013d8f com.booking|Airbnb ef435d com.airbnb.android
book|番茄小说 f66929 com.dragon.read|微信读书 296bdf com.tencent.weread
office|WPS 2368e2 cn.wps.moffice_eng|Word 1358b2 com.microsoft.office.word|Excel 148452 com.microsoft.office.excel
drive|百度网盘 2562f0 com.baidu.netdisk|Google_Drive 0c9269 com.google.android.apps.docs|OneDrive 2075da com.microsoft.skydrive
mail|Gmail db4236 com.google.android.gm|Outlook 1266bc com.microsoft.office.outlook
web|夸克 4855df com.quark.browser|百度 2642df com.baidu.searchbox|UC浏览器 f56621 com.UCMobile|Chrome 206de2 com.android.chrome
wallet|支付宝 147bfa com.eg.android.AlipayGphone|云闪付 c63640 com.unionpay|招商银行 cb2531 cmb.pb|中国工商银行 c92535 com.icbc|PayPal 11378a com.paypal.android.p2pmobile|Google_Wallet 1769dc com.google.android.apps.walletnfcrel
market|东方财富 ef5128 com.eastmoney.android.berlin|同花顺 d32724 com.hexin.plat.android
edit|剪映 1f202c com.lemon.lv|美图秀秀 ef4281 com.mt.mtxx.mtxx|醒图 108974 com.xt.retouch|CapCut 212733 com.lemon.lvoverseas|Canva 6441ce com.canva.editor
ai|DeepSeek 436bef com.deepseek.chat|豆包 1b8aed com.larus.nova|腾讯元宝 1187cf com.tencent.hunyuan.app com.tencent.hunyuan.app.chat 元宝|通义 6946e9 com.aliyun.tongyi|Kimi 353d54 com.moonshot.kimichat|ChatGPT 108573 com.openai.chatgpt|Gemini 4865dd com.google.android.apps.bard|Claude c56844 com.anthropic.claude
smart|米家 06a48f com.xiaomi.smarthome|智慧生活 367eee com.huawei.smarthome
health|华为运动健康 ef7135 com.huawei.health|小米运动健康 ef681c com.xiaomi.wearable
gallery|Google_Photos 326bdc com.google.android.apps.photos
store|Google_Play 029569 com.android.vending
@camera|相机 304363 com.huawei.hmos.camera com.android.camera com.android.camera2 com.huawei.camera
@gallery|图库 e55b88 com.huawei.hmos.photos com.android.gallery3d com.huawei.photos|图片查看器 158bc6
@phone|电话 19ae67 com.android.dialer com.huawei.hmos.callui|拨号盘 1cab60|通话界面 227966|来电悬浮窗 29ad79
@chat|联系人 326dec com.android.contacts com.huawei.hmos.contacts|短信 18b962 com.android.mms com.google.android.apps.messaging com.huawei.hmos.mms
@clock|时钟 f26846 com.android.deskclock com.huawei.hmos.clock|闹钟 e0622e|秒表 f78722|计时器 f07a27
@weather|天气 178fe9 com.huawei.hmos.weather com.huawei.android.totemweather
@calendar|日历 e93459 com.android.calendar com.huawei.hmos.calendar
@drive|文件管理 2673ec com.android.documentsui com.huawei.hmos.filemanager com.huawei.hidisk|下载管理 2075d3 com.android.providers.downloads.ui|文件选择器 176ced|压缩包预览 f99913
@tools|计算器 346799 com.android.calculator2 com.huawei.hmos.calculator|指南针 1b2547 com.huawei.hmos.compass|手电筒 e39d27
@record|录音机 df4939 com.android.soundrecorder com.huawei.hmos.soundrecorder
@office|备忘录 e6a535 com.huawei.hmos.notepad com.huawei.notepad
@music|系统音乐 e14368 com.android.music com.huawei.hmos.music com.android.mediacenter
@movie|视频播放器 234abb com.huawei.hmos.video com.huawei.himovie
@edit|图片编辑器 8b59c7
@store|应用市场 2071eb com.huawei.appmarket com.huawei.hmos.appmarket
@settings|设置 627895 com.android.settings com.huawei.hmos.settings|手机管家 2775ec com.huawei.systemmanager|存储管理 1472e9|电池管理 159956|系统更新 266adb|WLAN 2471fc|蓝牙 207bf5|设备配对 146ddc|投屏 1d84d5|多屏协同 0a95ae|账号中心 2268ec
@lock|锁屏 2157bb com.android.systemui.keyguard|密码键盘 284678|指纹验证 2653b7|人脸验证 2254be|权限管理 3477f2 com.android.permissioncontroller
@ai|系统助手 2573fc
@web|浏览器 2669ec com.android.browser com.huawei.browser com.huawei.hmos.browser|全局搜索 266ef1
@camera|扫一扫 12a666|智慧识屏 1666ea
@drive|云空间 175ed9
@wallet|钱包 3159c9 com.huawei.wallet
@map|设备查找 218e65
@input|输入法 2d75ea com.android.inputmethod.latin com.google.android.inputmethod.latin|剪贴板 305cef|分享面板 357bf9|打开方式选择 3479ef|文字选区 1680ef`.split('\n')){
    const [key,...apps]=line.split('|');
    for(const entry of apps){
      const [title,color,...ids]=entry.split(' ');
      const name=title.replaceAll('_',' ');
      const profile={name,color:'#'+color,type:key.replace('@',''),system:key.startsWith('@')};
      catalog.push(profile);
      for(const alias of [name,...ids])aliases.set(alias.toLowerCase(),profile);
    }
  }
  const lookup=id=>aliases.get(id?.trim().toLowerCase());
  const topics={
    chat:'小组讨论 周末计划 旅行手记 新朋友 工作消息 收藏',
    meet:'会议日程 预约会议 个人会议室 历史会议',
    feed:'城市漫步 旅途随记 分享生活 每日精选',
    short:'推荐 关注 同城 朋友',movie:'今日放映 电影 综艺 纪录片 剧集',
    music:'每日推荐 我的歌单 沿岸的风 远山晴空 落日余温',
    shop:'今日好物 新品推荐 服饰 数码 家居 运动',
    food:'附近商家 早餐小铺 街角咖啡 每日轻食 鲜花',
    map:'附近 地点收藏 地图工具 路线',taxi:'出行 目的地 车型 订单',
    travel:'酒店 机票 火车票 旅行攻略 行程',
    book:'书架 晨光 山海之间 城市漫游',office:'最近 文档 表格 本地文件',
    drive:'最近文件 文档 图片 视频 下载',mail:'收件箱 星标 邮件摘要 草稿箱',
    web:'常用网站 阅读 书签 历史记录',wallet:'账户 服务 账单 安全中心',
    market:'自选 行情 资讯 市场日历',edit:'创作 草稿 素材库 本地项目',
    ai:'新对话 历史会话 写作助手 翻译',smart:'我的家 客厅 卧室 智能场景',
    health:'运动 步数 睡眠 健康趋势',gallery:'照片 相册 收藏',store:'精选 应用 排行榜 更新',
    camera:'拍照 录像 人像',phone:'最近通话 联系人 收藏',
    clock:'闹钟 时钟 秒表 计时器',weather:'今日天气 逐小时 未来七天',calendar:'今天 近期日程 提醒',
    tools:'工具 常用 设置',record:'录音 所有录音 收藏',settings:'网络连接 显示和亮度 声音和振动 通知 应用 存储',
    lock:'安全设置 隐私保护 访问权限',input:'输入 文本 图片 更多'
  };
  function illustration(p,landscape,offset){
    const {type,name}=p;
    const items=(name==='蜂鸟众包'?'工作台 配送任务 路线 消息 服务中心':topics[type]).split(' ');
    const grid=values=>'<section class="ra-tiles">'+values.split(' ').map(s=>'<label>'+s+'</label>').join('')+'</section>';
    const band=text=>'<section class="ra-band">'+text+'</section>';
    const hero={
      ai:'✦　'+name+'<br>今天想了解什么？',wallet:'账户总览<br>••••　　••••',market:'行情概览<br>▁▃▅▂▃▅▇▆',
      travel:'出发地　　 ⇄ 　　目的地<br>选择日期　　　　查询',taxi:'◎　出发地<br>○　输入目的地',
      health:'◔　今日活动<br>步数　　　— —',weather:'☀　24°<br>晴朗　　微风',clock:'09 : 41<br>'+name,
      record:'▂▅▃▆▂▅▇▃▂▅▂<br>00 : 00　　●',smart:'我的家<br>客厅　　卧室　　全部',
      lock:'◉　　隐私保护<br>••••••',edit:'＋　开始创作',shop:'今日精选　　 ›',food:'◎　附近　　　美食',
      web:'⌕　搜索或输入网址',meet:'＋　加入会议　　预约',drive:'▰　文件空间',store:'本周精选',calendar:'六月　　‹　　›'
    };
    let header=hero[type]?band(hero[type]):'';
    if(name==='蜂鸟众包')header=band('配送工作台　　 ›');
    if(['smart','store','travel','wallet','meet','input','settings','drive','food'].includes(type))header+=grid(items.slice(0,4).join(' '));
    if(name==='来电悬浮窗'||name==='通话界面')header=band('◉　　联系人<br>●　接听　　　●　挂断');
    else if(type==='phone'||name==='密码键盘'||name==='计算器')header+=grid(name==='计算器'?'7 8 9 ÷ 4 5 6 × 1 2 3 − 0 . = ＋':'1 2 3 4 5 6 7 8 9 ✳ 0 ＃');
    if(name==='指南针'||name==='手电筒')header+=band(name==='指南针'?'北<br>西　　↑　　东<br>南':'☀<br>亮度　━━●──');
    if(type==='calendar')header+=grid(Array.from({length:28},(_,i)=>i+1).join(' '));
    if(type==='short'||type==='movie'||type==='edit'||type==='book')header+='<section class="ra-cover">'+landscape(2)+'</section>';
    let rows='';
    for(let i=0;i<9;i++){
      const k=offset+i+items.length*Math.ceil(Math.abs(offset)/items.length);
      const title=items[k%items.length];
      rows+='<div class="ra-row">'+landscape(k%12)+'<div>'+title+'<small>—　—　—</small></div>›</div>';
    }
    return header+'<div class="ra-clip"><div class="ra-items">'+rows+'</div></div>';
  }
  const many=(n,f)=>Array.from({length:n},(_,i)=>f(i)).join('');
  const artwork=[
['#4598ff','#145ddf','<circle cx="16" cy="16" r="11" fill="none" stroke="white" stroke-width="1.6"/><path d="M21 9l-3 9-8 5 4-10z"/>'],
['#4089ae','#173355','<rect x="5" y="9" width="22" height="16" rx="4"/><circle cx="16" cy="17" r="7" fill="#142537"/><circle cx="16" cy="17" r="4" fill="#3468a5"/><circle cx="14" cy="15" r="1.5"/><path d="M11 7h10v4H11z"/>'],
['#ff9a65','#f4473d','<circle cx="16" cy="16" r="11"/><path d="M16 7v9l6 4" fill="none" stroke="#ef563c" stroke-width="2.4" stroke-linecap="round"/>'],
['#91df54','#24aa6c','<path d="M8 6Q1 15 16 24Q24 29 26 21L20 17 17 20Q11 16 11 13L14 10 10 5Z"/>'],
['#5ddbed','#0772eb','<circle cx="19" cy="12" r="7" fill="#ffe472"/><path d="M6 23C0 18 7 13 10 15Q14 6 21 16C29 14 29 23 24 23Z"/>'],
['#ff7487','#e5264b','<path d="M13 9l11-3v14c0 5-8 6-8 1 0-3 3-4 6-4v-6l-7 2v9c0 5-9 6-9 1 0-3 4-5 7-4z"/>'],
['#aab6cc','#465a77','<circle cx="16" cy="16" r="10" fill="none" stroke="white" stroke-width="5" stroke-dasharray="4 3.85"/><circle cx="16" cy="16" r="8" stroke="white" fill="none" stroke-width="2"/><circle cx="16" cy="16" r="4"/>'],
['#ffeccb','#fff','<g opacity=".84">'+many(8,i=>'<ellipse cx="16" cy="10" rx="4.4" ry="7" transform="rotate('+i*45+' 16 16)" fill="'+['#ff952d','#f24068','#b550f4','#426cf9','#16bbdc','#32cd8b','#8fc34b','#ffcb38'][i]+'"/>')+'</g><circle cx="16" cy="16" r="3"/>'],
['#ffcc51','#fc8a16','<path d="M4 10h9l2 3h13v11H4Z"/><path fill="#feefbd" d="M4 13h24v3H4Z"/>'],
['#5de981','#09ac6d','<path d="M7 24l2-5C-5 2 32 1 26 18Q23 25 13 22z"/>'],
['#6dceff','#4e68df','<circle cx="16" cy="11" r="6"/><path d="M5 26A11 9 0 0 1 27 26Z"/>'],
['#ff8f9c','#ef3763','<path d="M6 9h20v17H6Z"/><path fill="#f24766" d="M9 12h14v3H9zm0 5h4v5H9zm6 0h4v5h-4z"/>']
];

  function glyph(i){
    const [a,b,path]=artwork[i%artwork.length];
    return '<svg viewBox="0 0 32 32" style="background:linear-gradient(145deg,'+a+','+b+')" fill="white">'+path+'</svg>';
  }
  function desktop(home,visual,profile){
    const grid=home.querySelector('div'),display=visual?.display;
    const widgets=visual?.widgets||[];
    grid.innerHTML='';
    const names=['浏览器','相机','时钟','电话','天气','音乐','设置','图库','文件','信息','联系人','日历'];
    for(const s of widgets){
      const [,x,y,w,h]=s[2][0];
      const tile=document.createElement('section');
      tile.style.cssText='left:'+100*x/display.width+'%;top:'+100*y/display.height+'%;width:'+100*w/display.width+'%;height:'+100*h/display.height+'%';
      tile.textContent=w/h>2.6?'♫　轻听　 ▷':w/h>1.6?'09:41　　星期四':'☀　24°';
      grid.append(tile);
    }
    const origin=visual?.icon?.coords[0],bounds=visual?.bounds;
    const ax=origin&&bounds?origin[1]/bounds.width:visual?.demoTap?.x/100;
    const ay=origin&&bounds?origin[2]/bounds.height:visual?.demoTap?.y/100;
    const icon=names.indexOf(profile?.name);
    const order=[6,7,8,10,4,5,2,11].filter(i=>i!==icon);
    for(let j=0;j<24;j++){
      const col=j%4,dock=j>=20,x=.14+.24*col,y=dock ? .92 : .23+.137*Math.floor(j/4);
      if(Math.abs(x-ax)<.17&&Math.abs(y-ay)<.1)continue;
      if(widgets.some(s=>{const [,l,t,w,h]=s[2][0];return x>(l/display.width-.09)&&x<((l+w)/display.width+.09)&&y>(t/display.height-.06)&&y<((t+h)/display.height+.06)}))continue;
      const i=dock?[3,9,0,1][col]:order.shift();
      if(i==null||i===icon)continue;
      grid.insertAdjacentHTML('beforeend','<label class="'+(dock?'dock':'desktop-item')+'" style="left:'+100*x+'%;top:'+100*y+'%">'+glyph(i)+(dock?'':names[i])+'</label>');
    }
    if(visual?.desktopTrack){
      for(const [j,i] of [0,2,4,6,10,7,5,8].entries()){
        const x=14+24*(j%4)+visual.desktopTrack.side*100,y=56+14*Math.floor(j/4);
        grid.insertAdjacentHTML('beforeend','<label class="desktop-item" style="left:'+x+'%;top:'+y+'%">'+glyph(i)+names[i]+'</label>');
      }
    }
    return icon;
  }
  // Static contents inside a clock-driven surface. Rebuild only on a view change.
  function system(view){
    const pad=s=>'<section>'+s+'</section>';
    const icons=many(8,i=>glyph(i));
    const rows=pad('消息　　　刚刚<br>有一条新通知')+pad('日程提醒<br>今天　09:45')+pad('系统服务　　›');
    const sheet=pad('09:41　　　☀　24°')+pad('搜索　　⌕')+pad(icons);
    const mini='<header>　　━━━━　　 ×</header><main>09:41　　　☀<br>'+pad('最近项目')+pad('图片　　文档')+pad('收藏')+'</main>';
    switch(view){
      case 'quick':return '控制中心'+pad('WLAN　　　蓝牙')+pad('♫　轻听　　　▷')+pad('☀　━━━━──')+pad(icons);
      case 'shade':return '通知中心'+rows;
      case 'panel':return '09:41'+pad('系统面板')+pad(icons);
      case 'feed':return '服务中心'+sheet+pad('常用服务　　 ›');
      case 'folder':return '文件夹'+pad(icons);
      case 'slider':return '♫　━━━──';
      case 'setting':return '设置　　━━●──';
      case 'toggle':return '设置　　　◉';
      case 'brightness':return '☀　━━━──';
      case 'capture':return sheet;
      case 'recording':return '●　录屏示意';
      case 'cast':return '超级终端'+pad('　▣　　　◎　　　▤')+pad('附近设备');
      case 'rotate':return mini;
      case 'banner':return '来电　　◉　　 ×';
      case 'loading':return pad('◌　正在加载')+pad('━━━━━━<br>━━━━<br>━━━━━')+pad('━━━━━━<br>━━━━');
      case 'keys':return '候选　　输入　　文字'+pad('Q W E R T Y U I O P<br>A S D F G H J K L<br>Z X C V B N M　⌫')+pad('123　　　空格　　　↵');
      case 'back':return '‹';
      case 'widget':return pad('晴　　24°<br>今天　　 明天')+pad(glyph(4));
      case 'drawer':return pad('⌕　搜索应用')+pad(icons);
      case 'lock':return '09:41'+pad('锁屏示意');
      case 'popup':return '系统提示'+pad('选择操作　　　›');
      case 'icon':return glyph(7);
      case 'window':return mini;
      case 'pip':return '<main>▶　　　▣</main>';
      case 'split':return mini+'<footer>━━━</footer>'+mini;
      case 'cards':return mini;
      case 'device':case 'home':case 'bounce':return sheet+pad(icons);
      case 'row':return pad('推荐　　　发现')+rows;
      default:return '';
    }
  }
  function pose(el,view,scene,u){
    let x=0,y=0,z=1,turn=0;
    const d=1-u;
    switch(view){
      case 'window':
        if(scene.includes('MINIMIZE')){x=62*u;y=34*u;z=1-.84*u;}
        else if(scene.includes('RESTORE')){x=62*d;y=34*d;z=1-.84*d;}
        else if(scene.includes('UNMAXIMIZE'))z=1.42-.42*u;
        else if(scene.includes('MAXIMIZE'))z=1+.42*u;
        else if(scene.includes('DRAG')||scene.includes('SNAP')){x=34*u-17;y=22*u-11;}
        else if(scene.includes('RESIZE'))z=.72+.32*u;
        else z=.18+.82*u;
        break;
      case 'pip':x=30*u;y=50*u;z=1.6-.6*u;break;
      case 'feed':x=-100*d;break;
      case 'back':x=-90*d;break;
      case 'drawer':case 'keys':y=100*d;break;
      case 'quick':case 'panel':case 'shade':y=-100*d;break;
      case 'cards':x=36*d;z=.95+.05*d;break;
      case 'row':x=20*d;break;
      case 'split':z=1-.08*d;break;
      case 'capture':z=1-.72*u;x=-30*u;y=48*u;break;
      case 'rotate':z=1-.45*u;break;
      case 'recording':case 'banner':y=-280*d;break;
      case 'device':
        if(scene.includes('ONE_HANDED'))y=65*u;
        else turn=65*(scene==='FOLD_ANIM'?u:d);
        break;
      case 'bounce':x=10*Math.sin(2*Math.PI*u)*d;break;
      default:z=.72+.28*u;
    }
    el.style.transform='perspective(380px) translate('+x+'%,'+y+'%) scale('+z+') rotateY('+turn+'deg)'+
      (view==='rotate'?' rotate('+90*u+'deg)':'');
  }
  return {lookup,catalog,illustration,desktop,glyph,system,pose};
})();
