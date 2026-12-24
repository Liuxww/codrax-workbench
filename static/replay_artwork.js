// Trusted offline artwork only. Neither package names nor UI strings from a trace
// are interpolated into markup. Identity selects decoration, never a trace event.
globalThis.PerfSageArtwork=(()=>{
  const catalog=[],aliases=new Map();
  for(const line of `chat|微信 09af63 com.tencent.mm com.tencent.wechat|QQ 009deb com.tencent.mobileqq com.tencent.mqq|企业微信 2682e8 com.tencent.wework|钉钉 147afb com.alibaba.android.rimet|飞书 276aff com.ss.android.lark|WhatsApp 098866 com.whatsapp|Messenger 635dfa com.facebook.orca|Telegram 2196da org.telegram.messenger|WeChat 0aa965|LINE 00b956 jp.naver.line.android|Discord 5764f2 com.discord
web|Google 356de5 com.google.android.googlequicksearchbox Google搜索
feed|豆瓣 15994b com.douban.frodo
chat|陌陌 1384fc momo com.immomo.momo
store|TapTap 079eae
shop|抖音商城 e53558|华为商城 c92336 com.vmall.client
short|红果免费短剧 f54d32 红果短剧 com.phoenix.read
web|QQ浏览器 1474f3 com.tencent.mtt
book|华为阅读 ca5435 com.huawei.hwireader
game|王者荣耀 244485 com.tencent.tmgp.sgame
@store|卓易通 376df8|主题 9a52dd com.huawei.android.thememanager
@desktop|华为桌面 4179cd com.huawei.android.launcher com.huawei.hmos.launcher|负一屏 2871bd
meet|腾讯会议 2566ea com.tencent.wemeet.app|Google_Meet 04936c com.google.android.apps.tachyon|Teams 654fb8 com.microsoft.teams|Zoom 206df5 us.zoom.videomeetings
feed|小红书 f52246 com.xingin.xhs|微博 f26422 com.sina.weibo|今日头条 e63838 com.ss.android.article.news|知乎 1369f7 com.zhihu.android|腾讯新闻 296ada com.tencent.news|Facebook 1675ef com.facebook.katana|Instagram d13477 com.instagram.android|X 222530 com.twitter.android|Reddit f4531d com.reddit.frontpage|Threads 20252b com.instagram.barcelona|Pinterest c81026 com.pinterest|LinkedIn 1265ae com.linkedin.android|Snapchat cc9900 com.snapchat.android
short|抖音 202435 com.ss.android.ugc.aweme|抖音极速版 212439 抖音极速 com.ss.android.ugc.aweme.lite|快手 ff5321 com.smile.gifmaker|TikTok 161723 com.zhiliaoapp.musically
movie|哔哩哔哩 f36d99 bilibili tv.danmaku.bili|爱奇艺 00a657 com.qiyi.video|腾讯视频 1389f3 com.tencent.qqlive|优酷 02a0e5 com.youku.phone|芒果TV ff7812 com.hunantv.imgo.activity|斗鱼 f27825 air.tv.douyu.android|虎牙 ea8811 com.duowan.kiwi|YouTube e91c25 com.google.android.youtube|Netflix b51c30 com.netflix.mediaclient|Disney+ 143c84 com.disney.disneyplus|Twitch 8645e0 tv.twitch.android.app|Prime_Video 0280bc com.amazon.avod.thirdpartyclient
music|网易云音乐 df2845 com.netease.cloudmusic 网易云|QQ音乐 0aaa78 com.tencent.qqmusic com.tencent.qqmusic.activity|酷狗音乐 107dde com.kugou.android|汽水音乐 232549 com.luna.music|喜马拉雅 f45b37 com.ximalaya.ting.android|Spotify 139f62 com.spotify.music|YouTube_Music e82a31 com.google.android.apps.youtube.music|Apple_Music ed4163 com.apple.android.music
shop|淘宝 fc6319 com.taobao.taobao|京东 e42136 com.jingdong.app.mall|拼多多 e12528 com.xunmeng.pinduoduo|闲鱼 d59600 咸鱼 com.taobao.idlefish|得物 00a4b4 com.shizhuang.duapp|唯品会 df2789 com.achievo.vipshop|京东到家 25a765 com.jingdong.pdj|Amazon 223755 com.amazon.mShop.android.shopping|eBay 2865cd com.ebay.mobile|Temu f56113 com.einnovation.temu|SHEIN 161821 com.zzkko|Shopee e64524 com.shopee.sg|Lazada 5554d3 com.lazada.android
food|美团 db9700 com.sankuai.meituan|饿了么 008dde me.ele|蜂鸟众包 0b83ec me.ele.crowdsource|大众点评 ff6719 com.dianping.v1|盒马 00a5ea com.wudaokou.hippo|瑞幸咖啡 204093 com.lucky.luckincoffee
map|高德地图 2171ed com.amap.hmapp com.autonavi.minimap 高德|百度地图 2961df com.baidu.BaiduMap|Google_Maps 18895e com.google.android.apps.maps|Waze 0ca5cc com.waze
taxi|滴滴出行 fc7418 com.sdu.didi.psnger 滴滴|哈啰 1896fc com.jingyao.easybike|Uber 22232b com.ubercab|Grab 00a560 com.grabtaxi.passenger
travel|携程旅行 1470dd ctrip.android.view 携程|铁路12306 196bcd com.MobileTicket|去哪儿 12aeb6 com.Qunar|飞猪 e8a100 com.taobao.trip|Booking 013d8f com.booking|Airbnb ef435d com.airbnb.android
book|番茄小说 f66929 番茄 com.dragon.read|微信读书 296bdf com.tencent.weread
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
gallery|Google_Photos 326bdc com.google.android.apps.photos GooglePhoto GooglePhotos Google_Photo 谷歌相册
store|Google_Play 029569 com.android.vending
@camera|相机 304363 com.huawei.hmos.camera com.android.camera com.android.camera2 com.huawei.camera
@gallery|图库 e55b88 com.huawei.hmos.photos com.android.gallery3d com.huawei.photos|图片查看器 158bc6
@phone|电话 19ae67 com.android.dialer com.huawei.hmos.callui|拨号盘 1cab60|通话界面 227966|来电悬浮窗 29ad79
@chat|联系人 326dec com.android.contacts com.huawei.hmos.contacts|短信 18b962 com.android.mms com.google.android.apps.messaging com.huawei.hmos.mms
@clock|时钟 f26846 com.android.deskclock com.huawei.hmos.clock|闹钟 e0622e|秒表 f78722|计时器 f07a27
@weather|天气 178fe9 com.huawei.hmos.weather com.huawei.android.totemweather
@calendar|日历 e93459 华为日历 com.android.calendar com.huawei.hmos.calendar
@drive|文件管理 2673ec com.android.documentsui com.huawei.hmos.filemanager com.huawei.hidisk|下载管理 2075d3 com.android.providers.downloads.ui|文件选择器 176ced|压缩包预览 f99913
@tools|计算器 346799 com.android.calculator2 com.huawei.hmos.calculator|指南针 1b2547 com.huawei.hmos.compass|手电筒 e39d27
@record|录音机 df4939 com.android.soundrecorder com.huawei.hmos.soundrecorder
@office|备忘录 e6a535 com.huawei.hmos.notepad com.huawei.notepad
@music|系统音乐 e14368 华为音乐 com.android.music com.huawei.hmos.music com.android.mediacenter
@movie|视频播放器 234abb 华为视频 com.huawei.hmos.video com.huawei.himovie
@edit|图片编辑器 8b59c7
@store|应用市场 2071eb com.huawei.appmarket com.huawei.hmos.appmarket
@settings|设置 627895 com.android.settings com.huawei.hmos.settings|手机管家 2775ec com.huawei.systemmanager|存储管理 1472e9|电池管理 159956|系统更新 266adb|WLAN 2471fc|蓝牙 207bf5|设备配对 146ddc|投屏 1d84d5|多屏协同 0a95ae|账号中心 2268ec
@lock|锁屏 2157bb com.android.systemui.keyguard|密码键盘 284678|指纹验证 2653b7|人脸验证 2254be|权限管理 3477f2 com.android.permissioncontroller
@ai|系统助手 2573fc 小艺 homs.vassistant com.huawei.hmos.vassistant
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
      for(const alias of [name,...ids])aliases.set((alias.includes('.')?alias:alias.replaceAll('_',' ')).toLowerCase(),profile);
    }
  }
  const lookup=id=>aliases.get(id?.trim().toLowerCase());
  // Only decoration may use a catalogue-only guess. Never feed it back to
  // ownership, timeline joins, page continuity or frame matching.
  const suffixes=new Map();
  for(const [id,profile] of aliases){
    if(id.length<15||!id.includes('.')||!/^[a-z0-9_.]+$/.test(id))continue;
    const tail=id.slice(-15);
    suffixes.set(tail,suffixes.has(tail)?null:profile);
  }
  // Android private processes retain the complete package before the colon.
  function processProfile(name){
    return lookup(name)??(name?.includes('.')&&name.includes(':')?lookup(name.split(':')[0]):undefined);
  }
  function forOperation(raw,fallback){
    const identity=raw?.application_identity;
    if(!identity){
      // Older projections may carry only the 15-character comm in app_name.
      // A scene label passed as fallback is not a process observation.
      return processProfile(raw?.app_name||fallback)??suffixes.get(raw?.app_name)??undefined;
    }
    if(!identity.name)return undefined;
    if(identity.basis==='short_name')return suffixes.get(identity.name)??undefined;
    return processProfile(identity.name);
  }
  // Replay route leaves are structural identifiers. Match entire identifiers,
  // never substrings of a screen name, operation label or control text.
  const routeIds=new Map(`通讯录:Contacts 发现:Discover 我:Me 聊天:Chat 服务:Services 微信:WeChat
搜索:Search 朋友圈:Moments 小程序:MiniPrograms 扫一扫:Scan 收付款:PayCollect 联系人:Contacts
消息:Messages 动态:Feed 频道:Channels 空间:Qzone 群聊:GroupChat 设置:Settings
图片:Images 语音:Voice 新闻:News 收藏:Favorites 电影:Movies 小组:Groups
书影音:BooksMoviesMusic 广播:Broadcast 读书:Books 音乐:Music 我的:Profile 附近:Nearby
直播:Live 更多:More 群组:Groups 关注:Following 排行榜:Rankings 下载:Downloads
预约:Reservation 社区:Community 购物车:Cart 订单:Orders 推荐:Recommend 分类:Categories
领券:Coupons 手机:Phones 首页:Home 电脑:Computers 穿戴:Wearables 剧场:Theater
追剧:FollowingShows 历史:History 文件:Files 书签:Bookmarks 资讯:News 视频:Video
阅读:Reader 听书:AudioBooks 书架:Bookshelf 书城:Bookstore 对战:Battle 英雄:Heroes
大厅:Lobby 排位:Ranked 皮肤:Skins 商城:Mall 好友:Friends 应用:Apps
管理:Manage 安装:Install 更新:Updates 壁纸:Wallpaper 字体:Fonts 主题:Themes
锁屏:LockScreen 铃声:Ringtones 文件夹:Folders 卡片:Cards 小工具:Widgets 负一屏:NegativeScreen
编辑:Edit 天气:Weather 日程:Schedule 快递:Express 快捷方式:Shortcuts 发布:Publish
同城:LocalCity 购物:Shopping 热门:Hot 热搜:HotSearch 热榜:Trending 回答:Answer
提问:Ask 要闻:Headlines 体育:Sports 热点:HotTopics 财经:Finance 朋友:Friends
评论:Comments 分享:Share 任务:Tasks 精选:Featured 番剧:Bangumi 会员购:MemberShop
播放:Player 电视剧:Series 综艺:Variety 动漫:Anime 会员:Membership 歌单:Playlist
播客:Podcast 音乐馆:MusicHall 电台:Radio 听歌识曲:SongRecognition 逛逛:Explore 详情:Details
秒杀:FlashSale 超市:Supermarket 商品:Product 拼单:GroupBuy 个人中心:PersonalCenter 百亿补贴:Subsidies
多多买菜:Grocery 特卖:Sale 品牌:Brands 外卖:FoodDelivery 酒店:Hotel 美食:Food
买药:Pharmacy 团购:GroupBuy 商家:Merchant 玩乐:Entertainment 榜单:Rankings 路线:Route
导航:Navigation 打车:RideHailing 公交:Bus 驾车:Driving 顺风车:Carpool 出租车:Taxi
代驾:Chauffeur 目的地:Destination 安全:Safety 机票:Flights 火车票:Train 旅游:Travel
用车:CarRental 行程:Itinerary 新建:Create 文档:Document 最近:Recent 表格:Spreadsheet
演示:Presentation 云文档:CloudDocs 好看:Haokan 出行:Transport 地铁:Metro 卡包:CardPack
转账:Transfer 转到银行卡:TransferToBank 理财:Wealth 生活:Life 银行卡:BankCard 账单:Bills
乘车码:RideCode 余额:Balance 行情:Quotes 自选:Watchlist 交易:Trading 问财:StockQuery
基金:Funds 剪辑:VideoEdit 导出:Export 开始创作:CreateProject 草稿:Drafts 模板:Templates
拍摄:Shoot 素材:Materials 新对话:NewChat 历史会话:ChatHistory 深度思考:DeepThink 联网搜索:WebSearch
附件:Attachments 发送:Send 智能体:Agents 设备:Devices 智能:Automation 我的家:MyHome
客厅:LivingRoom 卧室:Bedroom 场景:Scenes 拍照:Photo 录像:Record 人像:Portrait
夜景:Night 前后切换:SwitchCamera 闪光灯:Flash 相册:Albums 照片:Photos 时刻:Memories
城市:Cities 逐小时:Hourly 今日:Today 未来几天:Forecast 空气质量:AirQuality 预警:Alerts
指数:Indices 年:Year 月:Month 周:Week 日:Day 今天:Today
待办:Todo 笔记:Notes 扫描:Scan 本地:Local 少儿:Kids 游戏:Games
蓝牙:Bluetooth 显示:Display 无线网络:Wifi 移动网络:MobileNetwork 声音:Sound 通知:Notifications
电池:Battery 对话:Conversation 识屏:ScreenRecognition 翻译:Translate 技能:Skills 标签页:Tabs
工具箱:Toolbox`.split(/\s+/).map(x=>x.split(':')));
  // Host capability is independent of the normal home screen artwork.
  for(const name of ['微信','WeChat','支付宝','抖音','抖音极速版','百度','快手']){
    const host=lookup(name);
    host.miniHost=name==='WeChat'?'微信':name;
  }
  function miniRoute(host,component){
    if(!host||!component)return;
    const leaf=component.split(/[./]/).at(-1);
    if(/^(?:MiniPrograms|RecentMiniPrograms|最近小程序)$/.test(leaf))return '最近小程序';
    if(/^(?:小程序|Mini(?:App|Program)(?:Page|Activity|Container))$/.test(leaf)||
       host==='微信'&&/^AppBrand(?:Plugin)?UI\d*$/.test(leaf))return '小程序';
  }
  function panelFor(profile,component){
    if(!profile?.panels||!component)return;
    const leaf=component.split(/[./]/).at(-1);
    if(profile.panels.has('小程序')&&miniRoute(profile.miniHost,component))return '小程序';
    if(profile.panels.has(leaf))return leaf;
    const key=leaf.replace(/(?:Activity|Fragment|Page|Screen)$/,'').toLowerCase();
    return profile.routes.get(key);
  }
  // Fixed labels for simulated controls. A route can select a panel only
  // inside its own app. These labels never create input or navigation events.
  for(const line of `支付宝|扫一扫 收付款 出行 卡包 转账 理财 生活 我的|出行 公交 地铁 骑行 打车|地铁 乘车码 乘车记录 路线 站点|卡包 银行卡 会员卡 票券 证件|我的 账单 总资产 余额 设置|收付款 付款码 收钱 转账 记录|转账 转到支付宝 转到银行卡 手机号转账 转账记录|转到银行卡 收款人 银行卡号 开户银行 金额|扫一扫 扫码 识物 翻译 相册|理财 总资产 基金 保险 账单|生活 推荐 关注 视频 消息|银行卡 管理 添加 限额 详情|账单 收入 支出 筛选 详情|乘车码 地铁 公交 刷新 记录|余额 明细 充值 提现 说明
Google|搜索 图片 语音 Lens Discover 新闻 收藏 设置|搜索 全部 图片 视频 新闻|Lens 拍照 翻译 搜索 作业|图片 全部 相似 来源 保存|语音 麦克风 识别 重试 取消|Discover 推荐 关注 分享 反馈|新闻 头条 本地 科技 体育|收藏 网页 图片 地点 列表|设置 语言 地区 通知 隐私
Google Photos|Photos Collections Search Sharing Albums Favorites Archive Trash|Collections Albums People Places Documents|Search Photos Videos Screenshots Favorites|Albums Create Share Edit Sort|Photos Today Month Year Select|Sharing Albums Links Partner Invite|Favorites Open Share Remove Edit|Archive View Select Restore Delete|Trash Select Restore Delete Empty
Shopee|Search Mall Live Video Cart Orders Chat Me|Mall Brands Deals Categories Vouchers|Cart Items Voucher Total Checkout|Orders Unpaid Shipping Returns Reviews|Search Relevance Latest Sales Price|Live Following Stores Deals Chat|Video Like Comment Share Products|Chat Inbox Seller Support Image|Me Orders Likes Wallet Settings
应用市场|推荐 游戏 应用 排行榜 搜索 更新 管理 我的|应用 详情 评价 版本 下载|管理 应用更新 安装包 下载管理 卸载|推荐 新品 精选 专题 榜单|游戏 分类 排行 预约 下载|排行榜 热门 新品 应用 游戏|搜索 应用 游戏 结果 历史|更新 全部更新 应用列表 进度 记录|我的 下载管理 已购项目 服务 设置
负一屏|搜索 天气 日程 快递 服务 快捷方式 资讯 编辑|服务 出行 扫码 付款 快递|编辑 卡片 添加 排序 移除|搜索 应用 服务 热词 记录|天气 当前 气温 城市 预报|日程 今天 明天 详情 新建|快递 待取件 在途 物流 查询|快捷方式 扫码 支付 出行 编辑|资讯 推荐 刷新 详情 分享
高德地图|搜索 路线 打车 附近 导航 公交 收藏 我的|路线 驾车 公交 骑行 步行|导航 全览 路况 途经点 退出|附近 美食 酒店 加油 停车|搜索 地点 历史 详情 路线|打车 起点 终点 车型 订单|公交 站点 线路 到站 换乘|收藏 地点 家 公司 分组|我的 订单 足迹 离线地图 设置|驾车 路线 偏好 导航 分享
百度|搜索 热点 视频 图片 资讯 好看 关注 我的|搜索 综合 网页 图片 视频|图片 全部 高清 壁纸 收藏|热点 热搜 榜单 实时 详情|视频 推荐 播放 评论 分享|资讯 推荐 文章 刷新 收藏|好看 视频 关注 热门 互动|关注 作者 频道 动态 直播|我的 历史 收藏 下载 设置
备忘录|笔记 待办 文件夹 新建 扫描 收藏 搜索 设置|新建 标题 正文 图片 清单|待办 今天 时间 重复 提醒|笔记 标题 正文 附件 分享|文件夹 新建 移动 重命名 删除|扫描 拍摄 裁剪 识别 保存|收藏 笔记 待办 取消 管理|搜索 标题 正文 标签 历史|设置 字体 排序 同步 锁定
哔哩哔哩|推荐 热门 直播 番剧 动态 会员购 消息 我的|直播 分区 关注 画质 弹幕|番剧 追番 时间表 选集 缓存|动态 全部 投稿 话题 评论|推荐 播放 弹幕 评论 分享|热门 排行榜 每周必看 入站必刷 分区|会员购 手办 漫展 周边 订单|消息 回复 提及 点赞 私信|我的 历史 缓存 收藏 稍后再看|播放 进度 清晰度 倍速 全屏
浏览器|搜索 资讯 书签 历史 下载 标签页 工具箱 我的|标签页 新建 无痕 切换 关闭|工具箱 分享 收藏 刷新 设置|搜索 网页 图片 视频 历史|资讯 推荐 热点 刷新 分享|书签 添加 文件夹 编辑 删除|历史 今天 更早 搜索 清除|下载 文件 暂停 打开 删除|我的 收藏 阅读 工具 设置
相机|拍照 录像 人像 夜景 更多 前后切换 闪光灯 设置|拍照 焦距 快门 滤镜 实况|录像 分辨率 帧率 录制 暂停|更多 全景 慢动作 延时摄影 专业|人像 美颜 虚化 风格 快门|夜景 曝光 感光度 快门 倒计时|前后切换 前置 后置 焦距 预览|闪光灯 自动 开启 关闭 常亮|设置 比例 网格 水印 定时
大众点评|美食 附近 酒店 玩乐 榜单 团购 收藏 我的|美食 全部菜系 商圈 排序 筛选|团购 详情 评价 门店 套餐|附近 美食 商圈 距离 地图|酒店 区域 入住 离店 价格|玩乐 景点 娱乐 门票 攻略|榜单 热门 必吃 口碑 新店|收藏 店铺 笔记 榜单 分组|我的 点评 订单 足迹 设置
网易云音乐|发现 推荐 歌单 播客 排行榜 动态 搜索 我的|歌单 歌曲 收藏 评论 分享|我的 本地音乐 最近播放 喜欢 下载|发现 私人漫游 歌单 新歌 排行榜|推荐 播放 收藏 评论 分享|播客 节目 订阅 声音 下载|排行榜 飙升 新歌 热歌 原创|动态 关注 发布 话题 评论|搜索 单曲 歌手 专辑 歌单|播放 歌词 上一首 暂停 下一首
DeepSeek|新对话 历史会话 深度思考 联网搜索 附件 语音 发送 设置|新对话 输入 提问 思考 停止|历史会话 搜索 打开 重命名 删除|深度思考 开启 提问 思考过程 回答|联网搜索 开启 问题 来源 回答|附件 文件 图片 拍照 移除|语音 录入 转写 取消 发送|发送 问题 生成 停止 重试|设置 账号 外观 字号 隐私
抖音极速版|推荐 关注 同城 朋友 消息 任务 搜索 我的|任务 签到 活动 记录 规则|推荐 点赞 评论 收藏 分享|关注 动态 直播 视频 互动|同城 附近 探店 位置 排行|朋友 添加 关注 粉丝 消息|消息 互动 评论 私信 通知|搜索 视频 音乐 用户 直播|我的 作品 喜欢 收藏 设置
抖音商城|推荐 分类 直播 搜索 领券 购物车 订单 我的|购物车 编辑 选购 优惠 结算|订单 待付款 待发货 待收货 评价|推荐 商品 详情 店铺 购物车|分类 服饰 数码 美食 家居|直播 关注 商品 讲解 店铺|搜索 综合 销量 价格 筛选|领券 店铺券 平台券 已领取 使用|我的 订单 足迹 收货地址 售后
米家|我的家 客厅 卧室 设备 智能 场景 商城 我的|设备 开关 状态 定时 设置|智能 自动化 条件 动作 执行|我的家 房间 设备 添加 管理|客厅 灯光 空调 电视 插座|卧室 灯光 空调 窗帘 温度|场景 创建 条件 动作 保存|商城 分类 商品 搜索 订单|我的 家庭 共享 消息 设置
陌陌|附近 动态 直播 消息 更多 群组 关注 我的|附近 人 动态 筛选 地图|消息 会话 通知 好友 群聊|动态 附近 好友 评论 发布|直播 热门 附近 关注 聊天|更多 好友 群组 相册 设置|群组 附近 加入 成员 聊天|关注 动态 好友 互动 通知|我的 资料 相册 访客 设置
TapTap|发现 排行榜 动态 预约 搜索 下载 社区 我的|排行榜 热门 新游 预约 飙升|下载 安装 更新 管理 暂停|发现 推荐 新游 标签 专题|动态 关注 帖子 评论 发布|预约 新游 详情 提醒 取消|搜索 游戏 用户 论坛 帖子|社区 论坛 攻略 讨论 评价|我的 游戏 预约 收藏 设置
腾讯元宝|新对话 搜索 历史会话 智能体 文档 图片 语音 我的|新对话 模型 思考 联网 发送|文档 上传 总结 翻译 问答|搜索 联网 来源 摘要 追问|历史会话 查找 打开 置顶 删除|智能体 推荐 分类 详情 对话|图片 拍摄 选择 识别 上传|语音 录入 转写 取消 发送|我的 会话 收藏 账号 设置
卓易通|应用 搜索 下载 安装 管理 更新 服务 设置|应用 详情 打开 添加桌面 卸载|管理 存储 权限 更新 清理|搜索 应用 结果 详情 打开|下载 任务 进度 暂停 继续|安装 安装包 权限 进度 完成|更新 可更新 版本 进度 记录|服务 帮助 反馈 常见问题 关于|设置 权限 存储 通知 版本
滴滴出行|打车 顺风车 出租车 代驾 目的地 订单 安全 我的|打车 起点 终点 车型 呼叫|订单 进行中 已结束 行程 发票|顺风车 起点 终点 时间 人数|出租车 位置 目的地 预估 叫车|代驾 位置 时间 费用 呼叫|目的地 搜索 家 公司 历史|安全 行程分享 紧急联系人 录音 帮助|我的 订单 钱包 客服 设置
豆瓣|书影音 小组 广播 电影 读书 音乐 搜索 我的|电影 热映 片单 影评 想看|小组 加入 话题 讨论 收藏|书影音 电影 读书 电视 音乐|广播 关注 发布 评论 转发|读书 新书 书单 书评 想读|音乐 专辑 乐评 榜单 想听|搜索 电影 书籍 小组 用户|我的 动态 收藏 片单 豆列
抖音|推荐 关注 同城 商城 朋友 消息 搜索 我的|推荐 点赞 评论 收藏 分享|商城 搜索 商品 购物车 订单|消息 好友 私信 互动 通知|关注 直播 视频 朋友 互动|同城 城市 附近 美食 团购|朋友 动态 关注 通讯录 分享|搜索 综合 视频 用户 商品|我的 作品 收藏 喜欢 设置|评论 回复 点赞 表情 发送|分享 好友 链接 保存 更多
番茄小说|书城 书架 分类 排行榜 听书 搜索 阅读 我的|书架 最近阅读 书单 已下载 管理|阅读 目录 书签 亮度 字体|书城 推荐 热门 完结 新书|分类 都市 玄幻 言情 悬疑|排行榜 热读 新书 完结 热搜|听书 章节 音色 倍速 定时|搜索 书名 作者 分类 历史|我的 书签 历史 下载 设置
红果免费短剧|推荐 剧场 分类 排行榜 追剧 历史 搜索 我的|剧场 短剧 选集 倍速 收藏|追剧 更新 在看 已完结 管理|推荐 播放 选集 评论 收藏|分类 都市 古装 悬疑 喜剧|排行榜 热播 新剧 口碑 飙升|历史 继续播放 集数 清空 编辑|搜索 剧名 演员 热搜 历史|我的 收藏 追剧 历史 设置
日历|年 月 周 日 日程 新建 今天 搜索|新建 标题 时间 提醒 重复|日程 今天 明天 会议 生日|年 上一年 下一年 月份 今天|月 上月 下月 日期 日程|周 上周 下周 日期 时间|日 昨天 明天 日程 新建|今天 日期 节日 日程 提醒|搜索 关键字 事件 日期 详情
华为阅读|书架 书城 听书 分类 排行榜 阅读 搜索 我的|阅读 目录 进度 字体 夜间|听书 播放 章节 倍速 定时|书架 最近阅读 分组 下载 管理|书城 推荐 新书 出版 精品|分类 文学 历史 科技 小说|排行榜 热读 畅销 新书 完结|搜索 书名 作者 关键词 记录|我的 书签 笔记 阅读记录 设置
视频播放器|推荐 电影 电视剧 综艺 少儿 历史 下载 我的|电视剧 详情 选集 播放 缓存|下载 进行中 已完成 清晰度 管理|推荐 热门 新片 继续播放 专题|电影 分类 详情 播放 缓存|综艺 最新 分期 片段 收藏|少儿 动画 儿歌 教育 选集|历史 继续播放 编辑 删除 清空|我的 会员 追剧 收藏 设置
系统音乐|推荐 歌单 电台 排行榜 本地 播放 搜索 我的|播放 歌词 上一首 暂停 下一首|本地 单曲 专辑 歌手 文件夹|推荐 歌曲 歌单 新歌 电台|歌单 分类 播放 收藏 下载|电台 风格 场景 播放 切换|排行榜 热歌 新歌 飙升 特色|搜索 歌曲 歌手 专辑 歌单|我的 最近 喜欢 下载 设置
华为商城|首页 分类 手机 电脑 穿戴 购物车 订单 我的|手机 型号 颜色 版本 参数|购物车 商品 优惠 选中 结算|首页 新品 热销 优惠 以旧换新|分类 手机 平板 电脑 配件|电脑 型号 配置 参数 评价|穿戴 手表 手环 表带 选购|订单 付款 发货 物流 售后|我的 会员 积分 优惠券 服务
剪映|开始创作 草稿 模板 拍摄 素材 剪辑 导出 我的|剪辑 分割 音频 文字 特效|导出 分辨率 帧率 码率 保存|开始创作 视频 照片 选择 添加|草稿 项目 编辑 复制 删除|模板 推荐 收藏 预览 使用|拍摄 切换 相册 滤镜 录制|素材 贴纸 音频 特效 字体|我的 作品 收藏 云空间 设置
京东|首页 分类 秒杀 超市 搜索 购物车 订单 我的|分类 手机 家电 数码 生鲜|购物车 商品 优惠 全选 结算|订单 物流 售后 评价 发票|首页 推荐 搜索 频道 商品|秒杀 场次 预告 提醒 更多|超市 食品 个护 母婴 日用|搜索 综合 销量 价格 筛选|我的 订单 收藏 足迹 客服|商品 图片 评价 详情 加购
今日头条|推荐 关注 热榜 视频 资讯 搜索 消息 我的|资讯 正文 评论 收藏 分享|视频 推荐 热门 播放 全屏|推荐 刷新 文章 视频 反馈|关注 作者 动态 更新 评论|热榜 热搜 话题 事件 详情|搜索 综合 资讯 视频 用户|消息 通知 评论 点赞 私信|我的 历史 收藏 作品 设置
快手|发现 关注 同城 精选 直播 消息 搜索 我的|精选 点赞 评论 转发 收藏|直播 关注 热门 互动 分享|发现 推荐 直播 热门 更多|关注 视频 直播 互动 分组|同城 定位 作品 附近 切换|消息 通知 互动 私信 好友|搜索 综合 作品 用户 直播|我的 作品 私密 收藏 点赞
酷狗音乐|推荐 搜索 歌单 听歌识曲 排行榜 播放 直播 我的|播放 歌词 音效 播放列表 收藏|我的 本地 下载 最近播放 喜欢|推荐 新歌 热歌 歌单 电台|搜索 单曲 歌手 歌词 专辑|歌单 分类 收藏 播放 下载|听歌识曲 识别 哼唱 结果 历史|排行榜 热歌 新歌 飙升 本地|直播 推荐 关注 互动 分享
华为桌面|应用 文件夹 卡片 搜索 壁纸 小工具 负一屏 设置|文件夹 打开 添加 移除 重命名|卡片 添加 移动 堆叠 移除|应用 启动 长按 移动 整理|搜索 应用 联系人 文件 服务|壁纸 本地 预览 锁屏 应用|小工具 天气 时钟 日历 添加|负一屏 搜索 服务 卡片 编辑|设置 布局 图标 切换效果 角标
美团|外卖 美食 酒店 买药 团购 订单 消息 我的|外卖 附近 筛选 商家 购物车|酒店 城市 日期 入住 搜索|订单 全部 待使用 待评价 售后|美食 附近 榜单 店铺 评价|买药 药店 分类 搜索 订单|团购 套餐 详情 券码 评价|消息 商户 客服 物流 通知|我的 订单 优惠券 收藏 设置|商家 点菜 评价 信息 加购
图库|照片 相册 时刻 收藏 视频 搜索 编辑 更多|相册 相机 截图 下载 最近删除|编辑 裁剪 滤镜 调节 标注|照片 时间轴 缩放 选择 分享|时刻 推荐 合集 播放 分享|收藏 查看 取消 编辑 分享|视频 播放 拖动 剪辑 分享|搜索 人物 地点 时间 类型|更多 详情 移动 隐藏 删除
拼多多|推荐 分类 百亿补贴 多多买菜 搜索 拼单 聊天 个人中心|拼单 商品 规格 数量 地址|个人中心 订单 收藏 物流 售后|推荐 商品 优惠 拼单 收藏|分类 服饰 数码 日用 食品|百亿补贴 品牌 券包 商品 详情|多多买菜 自提点 蔬菜 水果 订单|搜索 综合 销量 价格 筛选|聊天 商家 客服 物流 通知
爱奇艺|推荐 电视剧 电影 综艺 动漫 会员 搜索 我的|电影 播放 清晰度 选集 分享|我的 历史 收藏 下载 追剧|推荐 热播 榜单 剧集 电影|电视剧 正片 选集 花絮 追剧|综艺 最新 一览 片段 收藏|动漫 番剧 国漫 更新 追番|会员 权益 片库 记录 设置|搜索 剧名 演员 分类 历史
QQ|消息 联系人 动态 频道 空间 搜索 群聊 设置|联系人 好友 群聊 设备 新朋友|消息 会话 语音 图片 文件|动态 空间 游戏 频道 附近|频道 发现 我的频道 子频道 通知|空间 好友动态 相册 说说 留言|搜索 联系人 群聊 文件 聊天记录|群聊 成员 公告 文件 相册|设置 账号 通知 隐私 通用
QQ浏览器|搜索 资讯 视频 文件 下载 书签 历史 我的|文件 文档 图片 压缩包 最近|书签 收藏 打开 编辑 删除|搜索 网页 视频 图片 资讯|资讯 推荐 关注 热点 刷新|视频 播放 全屏 倍速 分享|下载 任务 暂停 目录 删除|历史 今天 更早 搜索 清除|我的 书签 文件 工具 设置
QQ音乐|推荐 音乐馆 歌单 排行榜 电台 播放 搜索 我的|播放 歌词 音质 播放列表 更多|音乐馆 歌手 分类 新歌 数字专辑|推荐 每日推荐 新歌 雷达 电台|歌单 列表 收藏 播放 评论|排行榜 热歌 新歌 流行 飙升|电台 场景 风格 播放 喜欢|搜索 单曲 歌手 专辑 视频|我的 喜欢 本地 最近 歌单
设置|无线网络 蓝牙 移动网络 显示 声音 通知 应用 电池|蓝牙 开关 已配对 可用设备 搜索|显示 亮度 护眼 字体 休眠|应用 应用管理 权限 默认应用 启动管理|无线网络 开关 热点 连接 详情|移动网络 移动数据 流量管理 热点 卡管理|声音 音量 铃声 振动 勿扰|通知 应用 角标 锁屏 横幅|电池 电量 耗电排行 省电 充电
淘宝|推荐 分类 直播 逛逛 搜索 消息 购物车 我的|购物车 管理 选中 优惠 结算|我的 订单 收藏 足迹 物流|推荐 商品 店铺 详情 评价|分类 女装 数码 家电 美食|直播 关注 商品 回放 购物袋|逛逛 推荐 笔记 视频 点赞|搜索 综合 销量 价格 筛选|消息 客服 物流 通知 好友|详情 规格 领券 加购 购买
腾讯新闻|推荐 要闻 热点 视频 体育 财经 搜索 我的|要闻 正文 评论 分享 收藏|体育 赛程 直播 资讯 关注|推荐 文章 视频 关注 刷新|热点 排行榜 话题 专题 评论|视频 播放 全屏 分享 收藏|财经 市场 股票 商业 资讯|搜索 新闻 视频 话题 历史|我的 收藏 历史 消息 设置
腾讯视频|推荐 电视剧 电影 综艺 动漫 会员 搜索 我的|电视剧 选集 播放 弹幕 下载|我的 看单 缓存 历史 追剧|推荐 热门 预约 继续看 专题|电影 片库 预告 播放 收藏|综艺 节目 分期 花絮 评论|动漫 国漫 番剧 追番 更新|会员 权益 专享 片单 记录|搜索 综合 影视 明星 热门
主题|推荐 主题 壁纸 字体 锁屏 铃声 排行榜 我的|壁纸 静态 动态 预览 应用|字体 分类 预览 下载 使用|推荐 精选 套装 动态 新品|主题 分类 预览 下载 应用|锁屏 样式 时钟 预览 应用|铃声 来电 消息 试听 设置|排行榜 热门 最新 免费 精选|我的 下载 收藏 混搭 设置
同花顺|自选 行情 资讯 交易 问财 基金 搜索 我的|行情 沪深 港股 美股 板块|自选 分时 日线 周线 资料|资讯 要闻 快讯 公告 研报|交易 账户 委托 查询 持仓|问财 搜索 选股 问答 历史|基金 自选 估值 排行 资讯|搜索 股票 代码 板块 资讯|我的 消息 账户 关注 设置
王者荣耀|大厅 对战 排位 英雄 皮肤 商城 好友 设置|对战 组队 匹配 训练 房间|英雄 战士 法师 射手 辅助|大厅 对战 排位 好友 活动|排位 段位 组队 匹配 战绩|皮肤 筛选 预览 收藏 装扮|商城 推荐 英雄 皮肤 道具|好友 在线 邀请 组队 申请|设置 画面 操作 声音 网络
天气|今日 逐小时 未来几天 空气质量 城市 预警 指数 设置|城市 添加 搜索 定位 排序|逐小时 气温 降水 风力 湿度|今日 实况 体感 湿度 风力|未来几天 日期 高温 低温 降水|空气质量 指数 等级 趋势 建议|预警 类型 等级 时间 详情|指数 穿衣 紫外线 运动 洗车|设置 单位 更新 通知 定位
微博|关注 热门 发现 消息 热搜 视频 发布 我的|发现 热搜 话题 同城 榜单|消息 评论 赞 私信 通知|关注 分组 动态 转发 评论|热门 推荐 榜单 话题 热评|热搜 实时 上升 词条 更多|视频 播放 全屏 评论 分享|发布 文字 图片 视频 话题|我的 微博 粉丝 收藏 设置
唯品会|推荐 分类 特卖 品牌 搜索 收藏 购物车 我的|特卖 限时 品牌 折扣 筛选|购物车 商品 优惠 选中 结算|推荐 品牌 新品 折扣 更多|分类 女装 美妆 鞋包 运动|品牌 专场 关注 商品 上新|搜索 品牌 商品 价格 筛选|收藏 商品 品牌 降价 管理|我的 订单 优惠券 足迹 客服
微信|微信 通讯录 发现 我 搜索 聊天 朋友圈 服务|通讯录 新朋友 群聊 标签 公众号|发现 朋友圈 视频号 扫一扫 小程序|我 服务 收藏 设置 卡包|聊天 语音 图片 表情 发送|服务 收付款 钱包 出行 生活缴费|微信 会话 搜索 添加 扫一扫|搜索 联系人 聊天记录 公众号 小程序|朋友圈 拍摄 相册 点赞 评论|小程序 最近使用 搜索 收藏 管理|扫一扫 扫码 翻译 识物 相册|收付款 收款码 付款码 转账 记录
WPS|最近 文档 表格 演示 PDF 新建 云文档 我的|新建 文字 表格 演示 扫描|文档 编辑 插入 批注 分享|PDF 阅读 标注 转换 导出|最近 文件 共享 星标 本地|表格 单元格 公式 筛选 图表|演示 幻灯片 播放 主题 编辑|云文档 文件夹 上传 同步 分享|我的 账号 会员 回收站 设置
小红书|发现 关注 同城 搜索 发布 消息 购物 我|发现 推荐 穿搭 旅行 美食|发布 相册 拍摄 编辑 预览|关注 笔记 用户 直播 互动|同城 位置 附近 美食 攻略|搜索 综合 笔记 用户 商品|消息 赞 收藏 评论 私信|购物 商品 直播 购物车 订单|我 笔记 收藏 赞过 资料
闲鱼|推荐 附近 分类 搜索 发布 消息 订单 我的|发布 照片 描述 价格 发布|我的 在售 卖出 买到 收藏|推荐 商品 详情 想要 留言|附近 地点 距离 筛选 交易|分类 手机 数码 家具 服饰|搜索 综合 最新 价格 区域|消息 会话 通知 互动 物流|订单 买到 卖出 物流 评价
系统助手|对话 语音 搜索 识屏 翻译 日程 技能 设置|对话 输入 发送 历史 新对话|识屏 提取文字 翻译 搜索 分享|语音 唤醒 听写 取消 回答|搜索 本机 应用 网页 服务|翻译 原文 语言 译文 朗读|日程 查看 新建 时间 提醒|技能 推荐 分类 指令 管理|设置 唤醒 音色 权限 隐私
携程旅行|酒店 机票 火车票 旅游 用车 行程 订单 我的|酒店 目的地 入住 离店 查询|机票 出发 到达 日期 搜索|火车票 出发 到达 日期 查询|旅游 目的地 跟团 自由行 门票|用车 接机 送机 租车 打车|行程 日历 机票 酒店 添加|订单 待支付 待出行 退款 评价|我的 会员 收藏 旅客 设置
知乎|推荐 关注 热榜 搜索 回答 提问 消息 我的|回答 正文 赞同 评论 收藏|提问 标题 描述 话题 发布|推荐 问题 回答 文章 赞同|关注 问题 用户 专栏 话题|热榜 全站 科技 社会 更多|搜索 综合 问题 文章 用户|消息 通知 私信 邀请 评论|我的 创作 收藏 历史 设置`.split('\n')){
    const [name,home,...panels]=line.split('|');
    const profile=lookup(name);
    profile.shortcuts=home.split(' ');
    profile.panels=new Map(panels.map(panel=>{
      const [title,...controls]=panel.split(' ');
      return [title,controls];
    }));
    profile.routes=new Map();
    for(const title of profile.panels.keys()){
      const key=(routeIds.get(title)||title).toLowerCase();
      profile.routes.set(key,title);
    }
  }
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
  function illustration(p,landscape,offset,panel,mini){
    const {type,name}=p;
    const controls=p.panels?.get(panel);
    const items=controls||p.shortcuts||(name==='蜂鸟众包'?'工作台 配送任务 路线 消息 服务中心':topics[type]).split(' ');
    const grid=values=>'<section class="ra-tiles">'+values.split(' ').map(s=>'<label>'+s+'</label>').join('')+'</section>';
    const band=text=>'<section class="ra-band">'+text+'</section>';
    if(mini){
      const {view,category}=mini;
      const heading=band('<b class="ra-mini-title"></b><br><b class="ra-mini-view"></b> · 示意');
      if(view==='最近小程序')return heading+'<div class="ra-search">⌕　搜索小程序</div>'+
        grid('最近使用 我的小程序 收藏 更多')+'<section class="ra-strip">'+landscape(0)+landscape(3)+landscape(1)+'</section>';
      const home=view==='小程序',detail=view==='商品详情',pickup=view==='到店取'||view==='门店';
      const labels=home?'推荐 分类 订单 我的':pickup?'附近门店 常用门店':
        detail?'选择规格 商品介绍 商品评价 加入购物车':category==='出行'?'路线 乘车码 站点 行程':
        category==='服务'?'预约 办理 进度 我的':category==='点单'?'人气TOP 新品 推荐 全部':'全部 分类 购物车 订单';
      const unit=pickup?'门店':category==='出行'?'路线':category==='服务'?'服务':home?'推荐':'商品';
      let rows='';
      for(let i=0;i<9;i++){
        const n=((i+offset)%12+12)%12;
        const label=detail?['商品介绍','规格','详情','评价'][n%4]:unit+' '+(n+1);
        const icon=view==='人气TOP'?'<i class="ra-control">'+(n+1)+'</i>':landscape(n);
        rows+='<div class="ra-row">'+icon+'<div>'+label+'<small>'+(pickup?'到店自取':'—　—　—')+'</small></div>›</div>';
      }
      const banner=pickup?'<div class="ra-search">⌕　搜索门店</div>':
        view==='乘车码'?'<div class="ra-ticket">▥　码区示意　▥</div>':
        detail?'<section class="ra-cover">'+landscape(0)+'</section>':'';
      return heading+banner+grid(labels)+'<div class="ra-clip"><div class="ra-items">'+rows+'</div></div>';
    }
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
    if(controls){
      header=band('‹　'+panel);
      if(/^(搜索|Search|问财|目的地)$/.test(panel))header+='<div class="ra-search">⌕　'+panel+'　　　◉</div>';
      else if(/^(地铁|乘车码|收付款|扫一扫)$/.test(panel))header+='<div class="ra-ticket">▥　码区示意　▥</div>';
      else if(/^(转到银行卡|新建|提问|发布|新对话|对话|聊天|Chat)$/.test(panel))header+='<div class="ra-field">＋　　　│　　　　　　　➤</div>';
      else if(/^(路线|导航|附近|打车|驾车|公交|顺风车|代驾|出租车)$/.test(panel))header+='<div class="ra-road">◉　　　　　⚑</div>';
      else if(/^(购物车|Cart|订单|Orders|购物|拼单)$/.test(panel))header+='<div class="ra-field">◉　　 ▤　　　−　 1　 ＋</div>';
      else if(type==='music'||panel==='听书')header+='<div class="ra-field">♫　　 ◁　　 ▷　　 ▷│</div>';
      else if(['movie','short','gallery','camera','edit','game','feed','shop','food','book'].includes(type)){
        header+='<section class="ra-strip">'+landscape(0)+landscape(3)+landscape(1)+'</section>';
      }
    }
    else if(p.shortcuts||['smart','store','travel','wallet','meet','input','settings','drive','food'].includes(type))header+=grid(items.slice(0,4).join(' '));
    if(name==='来电悬浮窗'||name==='通话界面')header=band('◉　　联系人<br>●　接听　　　●　挂断');
    else if(type==='phone'||name==='密码键盘'||name==='计算器')header+=grid(name==='计算器'?'7 8 9 ÷ 4 5 6 × 1 2 3 − 0 . = ＋':'1 2 3 4 5 6 7 8 9 ✳ 0 ＃');
    if(name==='指南针'||name==='手电筒')header+=band(name==='指南针'?'北<br>西　　↑　　东<br>南':'☀<br>亮度　━━●──');
    if(!controls&&type==='calendar')header+=grid(Array.from({length:28},(_,i)=>i+1).join(' '));
    if(!controls&&(['short','movie','edit','book'].includes(type)||
        p.shortcuts&&['game','gallery','camera','feed','map','desktop'].includes(type)))header+='<section class="ra-cover">'+landscape(2)+'</section>';
    let rows='';
    for(let i=0;i<9;i++){
      const k=offset+i+(p.shortcuts&&!controls?4:0)+items.length*Math.ceil(Math.abs(offset)/items.length);
      const title=items[k%items.length];
      rows+='<div class="ra-row">'+(controls?'<i class="ra-control">'+title[0]+'</i>':landscape(k%12))+'<div>'+title+'<small>—　—　—</small></div>›</div>';
      if(controls&&i===controls.length-1)break;
    }
    return header+'<div class="ra-clip"><div class="ra-items'+(controls?' ra-panel':'')+'">'+rows+'</div></div>';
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
    const widgets=visual?.desktopCards||[];
    grid.innerHTML='';
    const names=['浏览器','相机','时钟','电话','天气','音乐','设置','图库','文件','信息','联系人','日历'];
    for(const {surface,left:x} of widgets){
      const [,,y,w,h]=surface[2][0];
      const tile=document.createElement('section');
      tile.style.cssText='left:'+100*x/display.width+'%;top:'+100*y/display.height+'%;width:'+100*w/display.width+'%;height:'+100*h/display.height+'%';
      tile.textContent=w/h>2.6?'♫　轻听　 ▷':w/h>1.6?'09:41　　星期四':'☀　24°';
      grid.append(tile);
    }
    const origin=visual?.icon?.coords[0],bounds=visual?.bounds;
    const icon=names.indexOf(profile?.name);
    // A launch or a card redraw may obscure a slot but never reorder the grid.
    const pages=visual?.desktopTrack?[0,visual.desktopTrack.side]:[0];
    for(const side of pages){
      const order=((visual?.desktopPage||0)+side)%2?[0,2,4,6,10,7,5,8]:[6,7,8,10,4,5,2,11];
      for(const [j,i] of order.entries()){
        const x=14+24*(j%4)+side*100,y=56+14*Math.floor(j/4);
        if(!side&&visual?.launchHint&&(!origin||!bounds)&&(i===icon||j===1))continue;
        if(!side&&origin&&bounds&&(i===icon||Math.abs(x/100-origin[1]/bounds.width)<.17&&
           Math.abs(y/100-origin[2]/bounds.height)<.1))continue;
        grid.insertAdjacentHTML('beforeend','<label class="desktop-item" style="left:'+x+'%;top:'+y+'%">'+glyph(i)+names[i]+'</label>');
      }
    }
    for(const [col,i] of [3,9,0,1].entries()){
      const x=14+24*col;
      if(origin&&bounds&&Math.abs(x/100-origin[1]/bounds.width)<.17&&origin[2]/bounds.height>.82)continue;
      grid.insertAdjacentHTML('beforeend','<label class="dock" style="left:'+x+'%;top:92%">'+glyph(i)+'</label>');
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
  return {lookup,forOperation,catalog,panelFor,miniRoute,illustration,desktop,glyph,system,pose};
})();
