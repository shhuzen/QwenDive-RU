"""Parse local launch goals identically on the client and gateway."""
from __future__ import annotations

import re
import unicodedata
import urllib.parse

# Well-known websites & direct search URLs (cross-platform, zero-latency web navigation).
WEB_SITE_MAP: dict[str, str] = {
    "b站": "https://www.bilibili.com",
    "bilibili": "https://www.bilibili.com",
    "哔哩哔哩": "https://www.bilibili.com",
    "билибили": "https://www.bilibili.com",
    "百度": "https://www.baidu.com",
    "baidu": "https://www.baidu.com",
    "知乎": "https://www.zhihu.com",
    "zhihu": "https://www.zhihu.com",
    "github": "https://github.com",
    "гитхаб": "https://github.com",
    "гитхаб": "https://github.com",
    "谷歌": "https://www.google.com",
    "google": "https://www.google.com",
    "гугл": "https://www.google.com",
    "гугль": "https://www.google.com",
    "youtube": "https://www.youtube.com",
    "油管": "https://www.youtube.com",
    "ютуб": "https://www.youtube.com",
    "ютьюб": "https://www.youtube.com",
    "抖音": "https://www.douyin.com",
    "小红书": "https://www.xiaohongshu.com",
    "淘宝": "https://www.taobao.com",
    "京东": "https://www.jd.com",
    "微博": "https://weibo.com",
    "arxiv": "https://arxiv.org",
    "яндекс": "https://ya.ru",
    "yandex": "https://ya.ru",
    "вк": "https://vk.com",
    "vk": "https://vk.com",
    "вконтакте": "https://vk.com",
    "озон": "https://www.ozon.ru",
    "ozon": "https://www.ozon.ru",
    "авито": "https://www.avito.ru",
    "avito": "https://www.avito.ru",
    "вайлдберриз": "https://www.wildberries.ru",
    "wildberries": "https://www.wildberries.ru",
    "википедия": "https://ru.wikipedia.org",
    "wikipedia": "https://ru.wikipedia.org",
}

WEB_SEARCH_TEMPLATES: dict[str, tuple[str, str]] = {
    "b站": ("B站", "https://search.bilibili.com/all?keyword="),
    "bilibili": ("B站", "https://search.bilibili.com/all?keyword="),
    "哔哩哔哩": ("B站", "https://search.bilibili.com/all?keyword="),
    "билибили": ("B站", "https://search.bilibili.com/all?keyword="),
    "百度": ("百度", "https://www.baidu.com/s?wd="),
    "baidu": ("百度", "https://www.baidu.com/s?wd="),
    "知乎": ("知乎", "https://www.zhihu.com/search?q="),
    "zhihu": ("知乎", "https://www.zhihu.com/search?q="),
    "github": ("GitHub", "https://github.com/search?q="),
    "гитхаб": ("GitHub", "https://github.com/search?q="),
    "гитхаб": ("GitHub", "https://github.com/search?q="),
    "谷歌": ("Google", "https://www.google.com/search?q="),
    "google": ("Google", "https://www.google.com/search?q="),
    "гугл": ("Google", "https://www.google.com/search?q="),
    "гугль": ("Google", "https://www.google.com/search?q="),
    "youtube": ("YouTube", "https://www.youtube.com/results?search_query="),
    "油管": ("YouTube", "https://www.youtube.com/results?search_query="),
    "ютуб": ("YouTube", "https://www.youtube.com/results?search_query="),
    "ютьюб": ("YouTube", "https://www.youtube.com/results?search_query="),
    "小红书": ("小红书", "https://www.xiaohongshu.com/search_result?keyword="),
    "抖音": ("抖音", "https://www.douyin.com/search/"),
    "淘宝": ("淘宝", "https://s.taobao.com/search?q="),
    "微博": ("微博", "https://s.weibo.com/weibo?q="),
    "яндекс": ("Яндекс", "https://yandex.ru/search/?text="),
    "yandex": ("Яндекс", "https://yandex.ru/search/?text="),
    "википедия": ("Википедия", "https://ru.wikipedia.org/w/index.php?search="),
    "wikipedia": ("Википедия", "https://ru.wikipedia.org/w/index.php?search="),
}

_SITE_PATTERN = "|".join(sorted((re.escape(k) for k in WEB_SEARCH_TEMPLATES), key=len, reverse=True))
_POST_ACTION_RE = re.compile(r"(?:然后|接着|并且|并|再)?(?:点开|点进|播放|打开第|选第|看第|下载|点赞|评论|收藏)|"
                            r"(?:и\s+|потом\s+|затем\s+|потом\s+и\s+)?(?:открой|нажми|включи|запусти|прочитай|"
                            r"посмотри|поставь\s+лайк|лайкни|подпишись|напиши\s+коммент|оставь\s+коммент|скачай|"
                            r"перейди|кликни|найди\s+там|выбери)", re.I)


def resolve_web_site(name: str) -> str:
    """Return URL for well-known site aliases (e.g. B站 / 百度 / GitHub), or empty string."""
    key = unicodedata.normalize("NFKC", (name or "")).strip().lower()
    key = re.sub(r"(?:官网|首页|主页|网页版?|网站)$", "", key).strip()
    return WEB_SITE_MAP.get(key, "")


def resolve_web_search(text: str) -> tuple[str, str, str, bool] | None:
    """Parse direct web search in both word orders, returning (site_label, query, url, has_followup).

    Examples:
      - "打开B站，搜索何子桥" / "B站搜何子桥" / "去B站搜索一下何子桥"
      - "搜索何子桥，打开B站" / "搜何子桥在B站"
      - "打开B站搜索何子桥并播放第一个" -> has_followup=True
    """
    s = unicodedata.normalize("NFKC", (text or "")).strip(" \t。.!！？?，,")
    if not s or len(s) > 200 or "\n" in s or "\r" in s:
        return None
    s = _trim_prefix(s, _LEADING)
    # Strip trailing polite fillers only outside query when reversed
    m_fwd = re.fullmatch(
        rf"(?:(?:先)?(?:(?:открой(?:те)?|зайди(?:те)?(?:\s+на)?|перейди(?:те)?(?:\s+на)?|запусти(?:те)?|открыть|зайти\s+на)\s+)?"
        rf"(?:(?:打开|去|上|在|用|到)(?:一下)?\s*)?)({_SITE_PATTERN})"
        rf"(?:官网|首页|主页|网页版?|网站|сайте|сайт|официальный\s+сайт|\.рф|\.ру)?"
        rf"(?:里(?:面)?|中|上)?[\s，,。;；]*(?:然后|接着|再|并|并且|去|и|потом|затем|и\s+потом|и\s+затем)?\s*"
        rf"(?:搜索|搜一搜|搜一下|搜下|搜个|搜|查一下|查一查|查找|查|"
        rf"(?:поищи|поискать|найди|найти|ищи|поиск|искать|загугли|погугли)(?:\s+(?:пожалуйста|там|мне))?)\s*"
        rf"(?:一下|для\s+меня|мне)?\s*(.+)",
        s,
        re.I,
    )
    m_rev = None if m_fwd else re.fullmatch(
        rf"(?:搜索|搜一搜|搜一下|搜下|搜个|搜|查一下|查一查|查找|查|"
        rf"(?:поищи|поискать|найди|найти|ищи|искать|загугли|погугли)(?:\s+(?:пожалуйста|мне))?)\s*(?:一下)?\s*(.+?)"
        rf"[\s，,。;；]+(?:先)?(?:(?:открой(?:те)?|зайди(?:те)?(?:\s+на)?|перейди(?:те)?(?:\s+на)?)\s+|(?:打开|去|上|在|用|到)(?:一下)?\s*(?:в|во|на)?\s*|(?:в|во|на|через)\s+)"
        rf"({_SITE_PATTERN})(?:е|у|ом|и)?(?:官网|首页|主页|网页版?|网站|сайт|сайте)?",
        s,
        re.I,
    )
    if m_fwd:
        site_key, raw_q = m_fwd.group(1).lower(), m_fwd.group(2).strip()
    elif m_rev:
        raw_q, site_key = m_rev.group(1).strip(), m_rev.group(2).lower()
    else:
        return None
    site_key = site_key.lower()
    if site_key not in WEB_SEARCH_TEMPLATES:
        return None
    has_followup = bool(_POST_ACTION_RE.search(raw_q))
    q = _POST_ACTION_RE.split(raw_q, maxsplit=1)[0].strip(" \t，,。；;“”\"'「」")
    if not q:
        return None
    label, base = WEB_SEARCH_TEMPLATES[site_key]
    return label, q, base + urllib.parse.quote(q), has_followup

# Keep grammar around the app label separate from the label itself. In particular,
# a location needs a locative marker: “我的电脑” alone can be the actual target.
_LOCATION = (
    r"(?:(?:我的?)?(?:这台)?(?:电脑|笔记本|机器|设备|桌面|开始菜单)(?:上面?|里面?|中)"
    r"|本机(?:上面?|里面?|中)?|本地(?=的|已|安装|装))"
)
_REQUEST = r"请你?|麻烦你?|帮我|给我|帮忙|请帮忙|please\b|пожалуйста|будь\s+добр(?:а|ы)?|можешь|можете|помоги(?:те)?|мне"
_LEADING = re.compile(
    rf"(?:hey\b|qwendive|skydive|千跃|问跃|天问|小云|助手|我想(?:请你)?|{_REQUEST}|"
    rf"(?:你)?(?:能不能|可不可以|可以|能)(?=\s*(?:{_REQUEST}))|"
    rf"ассистент|помощник|квендайв|кьюэндайв|скайдайв|эй|слушай(?:те)?|ну|давай(?:те)?|"
    rf"сейчас|теперь|сначала|потом|затем|и\s+потом|и\s+затем|после\s+этого|ещё|еще|"
    rf"будь\s+добр(?:а|ы)?|можешь|можете|пожалуйста|помоги(?:те)?|подскажи(?:те)?|мне|нам|"
    rf"在{_LOCATION}|先|再|然后|接着|顺便|接下来|现在)[\s,:]*", re.I,
)
_OPEN = re.compile(
    r"(?:(?:打开|启动|开(?=一下|一个|个)|"
    r"(?:открой(?:те)?|открыть|запусти(?:те)?|запустить|включи(?:те)?|включить|"
    r"вызови(?:те)?|вызвать|покажи(?:те)?|показать|загрузи(?:те)?|загрузить|"
    r"разверни(?:те)?|развернуть|подними(?:те)?)\s+"
    r"(?:(?:на|в)\s+(?:компьютере|пк|ноутбуке|системе)\s+)?"
    r"(?:(?:мне|нам|пожалуйста|сейчас|быстро|быстренько)\s+)*|"
    r"(?:open|launch)\s+))(?:一下)?\s*(.+)", re.I)
_DISPOSE = re.compile(r"(?:把|将)\s*(.+?)\s*(?:打开|启动)(?:一下)?(.*)")
_QUALIFIER = re.compile(
    rf"(?:{_LOCATION}的?|(?:已经|已)?(?:安装|装)(?:好|了|着)?的|"
    r"一个|一款|个(?!人|性)|[这那][个款]|"
    r"установленн\w*|на\s+компьютере\s+|на\s+этом\s+пк\s+|"
    r"мо[йяеё]\s+|(?:приложение|программу|прогу|прилку|приклад)\s+)\s*", re.I
)
_COURTESY = re.compile(
    r"(?:吧|啊|呀|好吗|行吗|可以吗|谢谢你?|麻烦你了|"
    r"пожалуйста|плиз|пжлст|будь\s+добр(?:а|ы)?|если\s+можно|давай(?:те)?|сейчас|поскорее|побыстрее)\??$", re.I
)
_REQUEST_END = re.compile(r"(?:吗\??|\?|можешь\??|можно\??)$", re.I)
_APP_KIND = r"(?:应用(?:程序)?|软件|程序|客户端|app|приложение|программа|прогу|прилка|прил)"
_QUOTES = {'"': '"', '“': '”', '「': '」', '《': '》'}

# A connector can introduce an arbitrary new action. Without a connector require
# an actual verb, keeping nominal compounds like 播放器, 搜索引擎 and 输入法 intact.
_VERB = (
    r"(?:(?:搜索|输入|播放|点击|写入|写下|新建|查找)(?!引擎|工具|助手|平台|中心|法|器)|"
    r"搜(?!索)|看看|看一下|计算一下|算一下|(?:计算|算算|算)(?=\s*\d)|帮我|给我|"
    r"найди|поищи|найти|поискать|включи|включить|прочитай|прочитать|посмотри|посмотреть|"
    r"поставь|поставить|лайкни|подпишись|скачай|скачать|введи|ввести|впиши|вписать|"
    r"перейди|перейти|нажми|нажать|кликни|кликнуть|выбери|выбрать|открой|открыть|"
    r"запусти|запустить|напиши|написать|заполни|заполнить|переключи|переключить|"
    r"опубликуй|отправь|отправить|удали|удалить|сохрани|сохранить|закрой|закрыть)"
)
_SEQUENCE = re.compile(r"(?:[,;。]|然后|接着|先|再|并且|并|接下来|顺便|"
                       r"(?<=[,;\s])(?:потом|затем|дальше|после|и\s+потом|и\s+затем|и|ещё|еще|сначала|снова|опять)\b)\s*", re.I)
_BOUNDARY = re.compile(
    rf"[,;。]|然后|接着|并且|接下来|\s+(?:and\s+)?then\s+|"
    rf"(?:之后|以后|后|并|再|去)\s*(?=[,;。]|先|再|然后|接着|请|在|用|打开|启动|{_VERB})|"
    rf"(?:потом|затем|дальше|после\s+этого|и\s+потом|и\s+затем|и\s+ещё|и\s+еще|а\s+потом|а\s+затем)\s*|"
    rf"(?<=\S)\s*(?={_VERB})", re.I,
)
_CANCEL = re.compile(r"^(?:请)?(?:先)?(?:不要|别|不用|取消|不必|不对|算了|停下|说错了)|"
                     r"^(?:пожалуйста\s+)?(?:не\s+(?:надо|нужно|открывай|запускай|делай|сейчас)|нет[,\.\s]|отмена|отмени|"
                     r"стоп|хватит|не\s+стоит|не\s+хочу)", re.I)
_QUESTION = re.compile(
    r"为什么|怎么|如何|什么|是否|是不是|会不会|能不能|可不可以|有没有|"
    r"哪[个里儿]|在哪|多少钱|有问题|没反应|失败|不了|出错|报错|"
    r"^(?:之后|以后|时(?=会|的|有|没|间$)|后(?=会|的|有|没|$)|了|不[能行]|没[有启]|问题|参数)|"
    r"(?:吗|么|呢|了没|没有|了|[?])$|"
    r"почему|зачем|как\b|какой|какая|какое|какие|сколько|где\b|когда|куда|откуда|"
    r"что\s+(?:это|такое|случилось|произошло|не\s+так)|можно\s+ли|нельзя\s+ли|"
    r"разве|неужели|ошибк\w*|проблем\w*|не\s+(?:работает|открывается|запускается|получилось|сработало|удалось)|"
    r"(?:^|\s)(?:ли|ль)\b|(?:работ\w*|запуст\w*|откры\w*)\s+ли\b|[?？]$", re.I
)
_NOT_APP = re.compile(
    r"网页|网站|网址|链接|官网|首页|主页|网上|上网|在线版|搜索引擎|浏览器[中里]|文件夹|标签页|快捷方式|"
    r"(?:第|最后)[零一二三四五六七八九十百千万\d]+|^[上下]一|"
    r"^(?:当前|刚才|刚刚|你刚|我刚|上面|下面|左边|右边|选中|搜索结果|这里|那个|它)|"
    rf"^(?:(?:某[个款])?{_APP_KIND}|这个|一下)$|的(?:设置|位置|详情|属性)$|"
    r"(?:^|我的|新的?|的|一[个份张段])(?:文档|文件|视频|页面|图片|标签|窗口|附件|项目|报告|"
    r"按钮|搜索框|菜单|选项|开关|目录|结果|文章|评论|记录)$|"
    r"这(?:句|段|个词|几个字)|\b(?:website|webpage|url|link|first|second|current page|this page)\b|"
    r"сайт\w*|страниц\w*|вкладк\w*|ссылк\w*|файл\w*|папк\w*|документ\w*|поиск\w*|результат\w*|"
    r"\bокн[оаеу]\b|\bкнопк\w*|\bменю\b|\bпол[еяю]\b|\bтекст\w*|\bвидео\b|\bпесн\w*|\bмузык\w*|\bкартинк\w*|"
    r"фото|изображени\w*|истори\w*|тем[уы]\b|курс\w*|погод\w*|новост\w*|врем\w*|дату\b|"
    r"календар[ьяею]|^(?:этот|эта|эту|это|тот|ту|та|те|эти|его|её|ее|их|мой|моя|моё|мое|мою|"
    r"наш|наша|наше|нашу|текущ\w*|открыт\w*|нов[ыоа]й?|новое|новую|последн\w*|перв[ыоа]й?|втор[оа]й?|"
    r"сегодняшн\w*|вчерашн\w*|завтрашн\w*|следующ\w*|предыдущ\w*|верхн\w*|нижн\w*)\b", re.I,
)
_UNSAFE = re.compile(
    r"安装|卸载|下载|更新程序|修复程序|install(?:er)?|setup|unins\w*|updat(?:er|e)|"
    r"установ\w*|переустанов\w*|деинсталл\w*|удал[ияею]\w*|удалить|скача\w*|скачать|обнов[ияе]\w*|"
    r"взлом\w*|кряк\w*|"
    r"^\W|[\r\n]|[^\w .+()\-·]|(?:^|\s)-\S|\.\.|\.[a-z][a-z0-9-]+$", re.I,
)


def is_app_name(name: str) -> bool:
    """Names are labels only. Never treat user/model text as a path or command."""
    name = unicodedata.normalize("NFKC", name).strip()
    return 0 < len(name) <= 80 and not _UNSAFE.search(name)


def _trim_prefix(text: str, pattern: re.Pattern[str]) -> str:
    while prefix := pattern.match(text):
        text = text[prefix.end():]
    return text


def _split_goal(goal: str) -> tuple[str, str]:
    # Split only *outside* the label when the speaker explicitly quotes a name.
    closing = _QUOTES.get(goal[:1])
    start = goal.find(closing, 1) + 1 if closing else 1
    split = _BOUNDARY.search(goal, start)
    if not split:
        return goal, ""
    rest = goal[split.end():].strip()
    if not rest:
        return "", ""
    return goal[:split.start()].rstrip(), rest


def _label(text: str, polite: bool) -> str:
    text = _COURTESY.sub("", text).strip()
    if polite:
        text = _REQUEST_END.sub("", text).strip()
    if named := re.fullmatch(rf"叫(?:做)?(.+?)的{_APP_KIND}", text, re.I):
        text = named[1].strip()
    text = re.sub(rf"[这那][款个]{_APP_KIND}$", "", text, flags=re.I).strip()
    if text and _QUOTES.get(text[0]) == text[-1]:
        text = text[1:-1].strip()
    return text


def parse_launch_goal(text: str) -> tuple[str, str]:
    """Return (application, follow-up) or ('', '') for non-launch requests."""
    sentence = unicodedata.normalize("NFKC", text).strip(" \t。.!,")
    if not sentence or len(sentence) > 1024 or "\n" in sentence or "\r" in sentence:
        return "", ""
    command = _trim_prefix(sentence, _LEADING)
    command = re.sub(r"(?<=[а-яёa-z])\s*,\s*(?=[а-яёa-z])", " ", command)
    polite = bool(re.search(_REQUEST, sentence[:len(sentence) - len(command)], re.I))
    if match := _OPEN.fullmatch(command):
        app, tail = _split_goal(_trim_prefix(match[1].strip(), _QUALIFIER))
    elif match := _DISPOSE.fullmatch(command):
        app = _trim_prefix(match[1].strip(), _QUALIFIER)
        tail = re.sub(r"^(?:之后|以后|后)\s*", "", match[2].strip())
        if match[2].strip() and not tail:
            return "", ""
    else:
        return "", ""

    app = _label(app, polite)
    if (not is_app_name(app) or _NOT_APP.search(app) or _CANCEL.match(app)
            or _QUESTION.search(app) or _OPEN.match(app)):
        return "", ""
    # Keep search terms and typed text literal, including trailing polite words.
    tail = _trim_prefix(tail, _SEQUENCE)
    if _COURTESY.fullmatch(tail) or (polite and _REQUEST_END.fullmatch(tail)):
        tail = ""
    if _CANCEL.match(tail) or (not re.match(_VERB, tail) and _QUESTION.search(tail)):
        return "", ""
    return app, tail


def parse_open_request(text: str) -> str:
    """Only simple launches are eligible for a local shortcut."""
    app, follow_up = parse_launch_goal(text)
    return "" if follow_up else app
