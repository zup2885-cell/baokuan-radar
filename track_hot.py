"""赛道热点（车圈事件 + 抖音近7天热门视频样本）。

坚持三个边界：
1. 事实出处、热度证据与创作建议严格分开，不编造热度趋势、爆款率或发布时间。
2. 不把首页对标博主的历史评论选题混入赛道热点。
3. 所有外部来源独立抓取、失败保留旧记录并如实展示上次成功时间与错误原因。
"""
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
import hashlib
import html
import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

import radar
import workbench

CST = timezone(timedelta(hours=8))
UA = 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36'
MAX_FEED_BYTES = 2 * 1024 * 1024
FEED_TIMEOUT = 10
RETENTION_DAYS = 14
_REFRESH_LOCK = threading.Lock()

DIRECTIONS = (
    {
        'id': 'brand_story',
        'short': '品牌故事',
        'label': '汽车品牌、人物与事件故事',
        'desc': '车企动向、创始人/高管表态、海外出海、技术事件与行业节点',
    },
    {
        'id': 'buy_use',
        'short': '选车用车',
        'label': '普通人的选车与用车知识',
        'desc': '油价、交付周期、价格配置、质量可靠性、召回与家用避坑',
    },
    {
        'id': 'test_drive',
        'short': '试驾评测',
        'label': '实车试驾与车型评测',
        'desc': '新车实拍、谍照曝光、上市车型、车机底盘与实车亮点',
    },
)

DIRECTION_MAP = {d['id']: d for d in DIRECTIONS}
GENERAL_DIRECTIONS = (
    dict(id='industry_news', short='行业动态', label='行业热点与新风向', desc='赛道最新动态、产品与平台变化'),
    dict(id='methodology', short='实操干货', label='方法论与实操拆解', desc='步骤教程、效率工具与实战案例'),
    dict(id='pitfalls', short='痛点避坑', label='对比评测与常见避坑', desc='选型对比、常见误区与真实体验'),
)
BILI_SOURCE = dict(id='bili_hot', name='哔哩哔哩热搜', kind='hot_list')

EVENT_SOURCES = (
    {
        'id': 'douyin_hot',
        'name': '抖音热榜',
        'kind': 'hot_list',
        'url': 'https://aweme.snssdk.com/aweme/v1/hot/search/list/?detail_list=1',
    },
    {
        'id': 'ithome_rss',
        'name': 'IT之家',
        'kind': 'news_rss',
        'url': 'https://www.ithome.com/rss/',
    },
    {
        'id': 'mydrivers_rss',
        'name': '快科技',
        'kind': 'news_rss',
        'url': 'https://rss.mydrivers.com/rss.aspx?Tid=1',
    },
    {
        'id': 'ifanr_rss',
        'name': '爱范儿',
        'kind': 'news_rss',
        'url': 'https://www.ifanr.com/feed',
    },
)

DEFAULT_VIDEO_QUERIES = (
    '新能源汽车',
    '选车避坑',
    '新车试驾评测',
    '汽车品牌故事',
)

# 明确属于汽车领域的无歧义品牌 / 车型 / 专业词
STRONG_AUTO_TERMS = (
    '汽车', '新车', '车型', '车企', '造车', '车展', '试驾', '车机', '智驾', '自动驾驶',
    '辅助驾驶', '新能源车', '纯电', '插混', '增程', '混动', '燃油车', '轿跑', '越野车',
    'SUV', 'MPV', '皮卡', '油价', '成品油', '92号汽油', '95号汽油', '车险', '年检', '召回', '车辆检测',
    '方向盘', '底盘', '动力电池', '换电站', '换电', '超充站', '充电桩', '交付周期', '交付计划',
    '实车', '谍照', '交强险', '购置税', '车轮', '轮胎', '刹车', '变速箱', '发动机', '涡轮',
    '零百', '百公里加速', '车长超', '轴距', '座舱', '智能驾驶', '华为乾崑', '华为智驾', '华为车BU',
    '比亚迪', '特斯拉', 'FSD', '小米汽车', '小米SU7', '小米YU7', 'SU7', 'YU7',
    '蔚来', '乐道', '理想汽车', '理想L6', '理想L7', '理想L8', '理想L9', '理想MEGA', '理想i',
    '小鹏', '问界', '鸿蒙智行', '智界', '享界', '尊界', '尚界',
    '极氪', '领克', '腾势', '方程豹', '仰望', '零跑', '深蓝汽车', '阿维塔', '岚图', '极狐',
    '智己', '飞凡', '昊铂', '埃安', '广汽', '奇瑞', '星途', '捷途', '吉利汽车', '长城汽车',
    '魏牌', '哈弗', '欧拉', '长安汽车', '东风汽车', '上汽', '一汽', '北汽', '赛力斯', '江淮汽车',
    '宝骏', '五菱', '宝马', '奔驰', '奥迪', '保时捷', '大众汽车', '一汽大众', '上汽大众',
    '丰田', '本田', '日产', '雷克萨斯', '沃尔沃', '马自达', '福特', '凯迪拉克', '别克', '雪佛兰',
    '法拉利', '兰博基尼', '迈凯伦', '劳斯莱斯', '宾利', '路虎', '捷豹', '现代汽车', '起亚',
    '欧宝', 'Stellantis', '猛士', '极星', '路特斯', '玛莎拉蒂', '阿尔法罗密欧',
    'F1', '维斯塔潘', '汉密尔顿', '勒克莱尔', '诺里斯', '拉塞尔', '车手', '摩托',
)

# 容易和日常词汇冲突的品牌名，需要同时出现汽车语境词才判为汽车
AMBIGUOUS_BRAND_TERMS = (
    '理想', '深蓝', '银河', '坦克', '长城', '大众', '现代', '红旗', '吉利', '长安', '蔚来',
)
AUTO_CONTEXT_TERMS = (
    '车', 'SUV', 'MPV', '纯电', '混动', '增程', '插混', '智驾', '续航', '交付', '上市',
    '谍照', '曝光', '配色', '方向盘', '底盘', '车机', '充电', '换电', '电池', '芯片',
    '座', '万元', '试驾', '评测', '品牌中心', '销量', '召回', '实拍', '零百', '开车', '驾驶',
)

# 明确非汽车内容（消费电子、游戏、影视等）
NON_AUTO_EXCLUSIONS = (
    '手机', 'AI手机', '新机', '麒麟90', 'Mate 90', '早报｜', '晚报｜', '火车', '列车', '高铁', '动车',
    '充电头', '充电宝', '氮化镓', '耳机', '降噪耳机', '笔记本', '游戏本', 'MacBook', 'iPhone',
    'iPad', '主板', '显卡', '固态硬盘', 'SSD', '路由器', '显示器', '无人机', '电视', '扫地机',
    '赛车游戏', '神力科莎', 'QQ飞车', '飞车', '地平线5', '极品飞车', 'GT赛车', 'Steam',
    'PS5', 'Switch', '手游', '电竞', '短剧', '电视剧', '演唱会', '综艺', '广场舞', '假睫毛',
)

BRAND_CANONICAL = (
    ('腾势', ('腾势',)),
    ('方程豹', ('方程豹',)),
    ('仰望', ('仰望',)),
    ('比亚迪', ('比亚迪',)),
    ('特斯拉', ('特斯拉', 'Tesla', '马斯克')),
    ('理想', ('理想汽车', '理想L', '理想MEGA', '理想i', '理想')),
    ('小鹏', ('小鹏',)),
    ('蔚来', ('蔚来', '乐道', '萤火虫')),
    ('小米汽车', ('小米汽车', '小米澎程', '小米SU7', '小米YU7', 'SU7', 'YU7')),
    ('张雪机车', ('张雪机车', '张雪骑摩托')),
    ('零跑', ('零跑',)),
    ('深蓝', ('深蓝汽车', '深蓝')),
    ('问界', ('问界', '鸿蒙智行')),
    ('智界', ('智界',)),
    ('享界', ('享界',)),
    ('尊界', ('尊界',)),
    ('极氪', ('极氪',)),
    ('领克', ('领克',)),
    ('阿维塔', ('阿维塔',)),
    ('岚图', ('岚图',)),
    ('极狐', ('极狐',)),
    ('智己', ('智己',)),
    ('昊铂', ('昊铂', '埃安', '广汽')),
    ('奇瑞', ('奇瑞', '星途', '捷途')),
    ('吉利', ('吉利', '银河')),
    ('长城', ('长城汽车', '坦克', '哈弗', '魏牌', '欧拉')),
    ('长安', ('长安汽车',)),
    ('红旗', ('红旗',)),
    ('奔驰', ('奔驰',)),
    ('宝马', ('宝马',)),
    ('奥迪', ('奥迪',)),
    ('保时捷', ('保时捷',)),
    ('大众', ('大众汽车', '一汽大众', '上汽大众', '大众')),
    ('丰田', ('丰田',)),
    ('本田', ('本田',)),
    ('雷克萨斯', ('雷克萨斯',)),
    ('法拉利', ('法拉利',)),
    ('沃尔沃', ('沃尔沃',)),
    ('欧宝', ('欧宝',)),
    ('油价', ('油价', '成品油')),
    ('F1', ('F1', '维斯塔潘', '汉密尔顿', '拉塞尔', '勒克莱尔', '诺里斯')),
)

ACTION_TOKENS = (
    '交付', '配色', '曝光', '谍照', '上市', '发布', '召回', '降价', '调价', '调整',
    '合作', '出海', '芯片', '油价', '可靠性', '检测', '车机', '方向盘', '品牌中心',
    '开业', '夺冠', '续航', '纯电', '插混', '增程', '混动', '底盘', '智驾', '换电', '推送', '实景',
)

MODEL_NAME_RE = re.compile(
    r'(?:Model\s?[3YSX]|FSD\s?v?\d+|FSD|SU7|YU7|G9L|G9|G6|P7\+?|X9|MONA|L[6789]|MEGA|ES|ET[579]|EC[67]|'
    r'N[789]|Z9|D9|S[0579]|M[5789]|R7|S7|296|911|E级|C级|S级|钛\s?\d|汉[L]?|唐[L]?|宋|秦|海鸥|海豚|海豹)',
    re.IGNORECASE,
)


def init_schema(db):
    db.executescript('''
    create table if not exists track_hot_events(
        id text primary key,
        profile_id text not null,
        title text not null,
        summary text not null default '',
        sources_json text not null default '[]',
        source_count integer not null default 1,
        primary_source text not null default '',
        primary_url text not null default '',
        published_at text not null default '',
        collected_at text not null default '',
        hot_rank integer,
        hot_value integer,
        directions_json text not null default '[]',
        angles_json text not null default '[]',
        search_keyword text not null default '',
        fingerprint text not null default '',
        day text not null default '',
        updated_at text not null default ''
    );
    create index if not exists idx_track_hot_events_profile
        on track_hot_events(profile_id, published_at desc, collected_at desc);
    create table if not exists track_hot_runs(
        profile_id text not null,
        kind text not null,
        status text not null default '',
        message text not null default '',
        last_attempt_at text not null default '',
        last_success_at text not null default '',
        sources_json text not null default '[]',
        query text not null default '',
        primary key(profile_id, kind)
    );
    ''')
    db.commit()


def now_cst():
    return datetime.now(CST)


def now_iso():
    return now_cst().isoformat(timespec='seconds')


def safe_url(value):
    if not isinstance(value, str):
        return ''
    url = value.strip()
    if not url:
        return ''
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme not in ('http', 'https') or not parsed.netloc:
        return ''
    return url[:1000]


def clean_html_text(value, limit=180):
    if not isinstance(value, str):
        return ''
    text = html.unescape(value)
    text = re.sub(r'<[^>]+>', ' ', text)
    text = re.sub(r'\s+', ' ', text).strip()
    text = re.sub(r'^(?:IT之家|快科技)\s*\d{1,2}\s*月\s*\d{1,2}\s*日消息[，,：:\s]*', '', text)
    text = re.sub(r'#欢迎关注爱范儿.*$', '', text).strip()
    if len(text) > limit:
        text = text[:limit - 1].rstrip('，,、；;：: ') + '…'
    return text


def parse_timestamp(raw, reject_future=False):
    if not raw or not isinstance(raw, str):
        return ''
    text = raw.strip()
    if not text:
        return ''
    try:
        dt = datetime.fromisoformat(text.replace('Z', '+00:00'))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=CST)
        normalized = dt.astimezone(CST)
        return '' if reject_future and normalized > now_cst() + timedelta(minutes=10) else normalized.isoformat(timespec='seconds')
    except ValueError:
        pass
    for fmt in ('%Y-%m-%d %H:%M:%S', '%Y-%m-%d %H:%M', '%Y/%m/%d %H:%M:%S'):
        try:
            dt = datetime.strptime(text, fmt).replace(tzinfo=CST)
            return '' if reject_future and dt > now_cst() + timedelta(minutes=10) else dt.isoformat(timespec='seconds')
        except ValueError:
            continue
    try:
        dt = parsedate_to_datetime(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=CST)
        normalized = dt.astimezone(CST)
        return '' if reject_future and normalized > now_cst() + timedelta(minutes=10) else normalized.isoformat(timespec='seconds')
    except (TypeError, ValueError, IndexError):
        return ''


def to_epoch(iso_text):
    if not iso_text:
        return None
    try:
        dt = datetime.fromisoformat(iso_text.replace('Z', '+00:00'))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=CST)
        return dt.timestamp()
    except ValueError:
        return None


def is_automotive_text(title, summary=''):
    """判断单条资讯或热词是否属于真实汽车赛道内容，避免电子产品和游戏误入。"""
    t = (title or '').strip()
    if not t:
        return False
    low_t = t.lower()
    for bad in NON_AUTO_EXCLUSIONS:
        if bad.lower() in low_t:
            return False
    for term in STRONG_AUTO_TERMS:
        if term.lower() in low_t:
            return True
    for brand in AMBIGUOUS_BRAND_TERMS:
        if brand in t and any(ctx in t for ctx in AUTO_CONTEXT_TERMS):
            return True
    if summary:
        s = summary[:140]
        if not any(bad.lower() in s.lower() for bad in NON_AUTO_EXCLUSIONS):
            if any(k in t for k in ('开车', '驾驶', '车机', '方向盘', '底盘', '续航')) and any(
                k in s for k in ('汽车', '车型', '新能源', '车企', '试驾', '纯电', '混动')
            ):
                return True
    return False


def is_auto_profile(db, pid):
    persona = workbench.persona(db, pid)
    pillars = persona.get('pillars', [])
    field = persona.get('field', '')
    keywords = persona.get('keywords', [])
    context = ' '.join([field, *keywords, *pillars])
    override = r'(?<![a-z])ai(?![a-z])|人工智能|大模型|效率工具|数码|科技|游戏|短剧|编程|美妆|职场|烹饪|美食|健身|摄影|理财|宠物|母婴|家居|读书|教育'
    if re.search(override, context, re.I) or any(term.casefold() in context.casefold() for term in NON_AUTO_EXCLUSIONS):
        return False
    automotive = lambda value: is_automotive_text(value) or bool(re.search(r'汽车|家用车|新能源汽车|摩托车|车评|车企|车型|买车|选车|试驾|用车|车主|车圈|燃油车', value))
    if pid == 'legacy' and pillars and not any(map(automotive, pillars)):
        return False
    return pid == 'legacy' or automotive(context)


def track_name(db, pid):
    return '汽车' if is_auto_profile(db, pid) else workbench.profile(db, pid)['field']


def track_key(db, pid):
    return '汽车' if is_auto_profile(db, pid) else 'general'


def _general_context(db, pid):
    p = workbench.persona(db, pid)
    pillars = p.get('pillars', [])[:4]
    directions = [dict(id=f'pillar_{i}', short=label[:12], label=label, desc=label)
                  for i, label in enumerate(pillars)] or list(GENERAL_DIRECTIONS)
    keywords = p.get('keywords', [])
    context = [*keywords, p.get('field', ''), *pillars, p.get('fit_topics', '')]
    return directions, keywords, _topic_terms(context)


def _topic_terms(values):
    words = set()
    for value in values:
        for token in re.findall(r'[a-z][a-z0-9.+-]*|[\u3400-\u9fff]+', value.casefold()):
            if re.fullmatch(r'[\u3400-\u9fff]+', token):
                words.update(_bigrams(token) - {'内容','方法','话题','相关','拆解','评测','实测','实操','技巧','效率','教程','新闻','工具','热点','避坑','推荐','如何','怎么','对比','案例'})
                if len(token) >= 2:
                    words.add(token)
            elif len(token) >= 2:
                words.add(token)
    return words


def _general_story(title, summary, context):
    directions, keywords, terms = context
    text = f'{title} {summary}'.casefold()
    def matches(term):
        if term.isascii():
            return bool(re.search(r'(?<![a-z0-9])' + re.escape(term) + r'(?![a-z0-9])', text))
        return term in text

    score = sum(min(len(term), 8) for term in terms if matches(term))
    ranked = sorted(directions, key=lambda d: sum(matches(t) for t in _topic_terms([d['label']])), reverse=True)
    if directions == list(GENERAL_DIRECTIONS):
        index = 2 if re.search(r'对比|评测|风险|选择|避坑', text) else 1 if re.search(r'教程|步骤|工具|方法|实操', text) else 0
        ranked = [directions[index]]
    direction = ranked[0]
    # Prefer visible product names and headline phrases over inferred entities.
    keyword = next((key for key in keywords if key.casefold() in text), '')
    names = re.findall(r'[A-Za-z][A-Za-z0-9.+-]{1,24}', title)
    noun = next((name for name in names if name.casefold() != keyword.casefold()), '')
    subject = (noun or re.split(r'[，。；：、！？]+', title.strip())[0])[:24]
    query = ' '.join(dict.fromkeys(filter(None, [keyword, subject])))[:60]
    treatment = {
        'industry_news': '先给出可核对的出处和变化，再说明观众可以持续关注哪一点。',
        'methodology': '录屏或实拍一个完整步骤，交代适用条件和验证方法。',
        'pitfalls': '选一个具体选择做对比，说明适用条件，并把未经验证的结果留待实测。',
    }.get(direction['id'], '用一项可核对的变化、操作或对比回应这个支柱下的观众问题。')
    angle = dict(direction_id=direction['id'], direction_short=direction['short'],
                 direction_label=direction['label'], kind='创作建议',
                 text=f'从「{direction["label"]}」切入，围绕「{subject}」展开。{treatment}')
    return score, [direction['id']], [angle], query


def _normalize_title(text):
    return re.sub(r'[\s\W_]+', '', (text or '').lower())


def _bigrams(text):
    norm = _normalize_title(text)
    if len(norm) < 2:
        return {norm} if norm else set()
    return {norm[i:i + 2] for i in range(len(norm) - 1)}


def _extract_entities(title):
    t = title or ''
    brands = set()
    for canon, aliases in BRAND_CANONICAL:
        for alias in aliases:
            if alias.lower() in t.lower():
                brands.add(canon)
                break
    models = {re.sub(r'\s+', '', m.group(0)).upper() for m in MODEL_NAME_RE.finditer(t)}
    actions = {tok for tok in ACTION_TOKENS if tok in t}
    return brands, models, actions


def _events_same_story(a_title, a_time, b_title, b_time):
    ea, eb = to_epoch(a_time), to_epoch(b_time)
    if ea is not None and eb is not None and abs(ea - eb) > 48 * 3600:
        return False
    na, nb = _normalize_title(a_title), _normalize_title(b_title)
    if not na or not nb:
        return False
    if na == nb or (min(len(na), len(nb)) >= 8 and (na in nb or nb in na)):
        return True
    ba, ma, aa = _extract_entities(a_title)
    bb, mb, ab = _extract_entities(b_title)
    shared_brands = ba & bb
    shared_models = ma & mb
    shared_actions = aa & ab
    bg_a, bg_b = _bigrams(a_title), _bigrams(b_title)
    jaccard = len(bg_a & bg_b) / max(1, len(bg_a | bg_b))
    if shared_brands and shared_models:
        if shared_actions or jaccard >= 0.26:
            return True
    if shared_brands and len(shared_actions) >= 2 and jaccard >= 0.18:
        return True
    if shared_brands and jaccard >= 0.30:
        return True
    if jaccard >= 0.45:
        return True
    return False


def classify_directions(title, summary=''):
    text = f'{title} {summary}'
    matched = []
    brand_signals = (
        '谈', '称', '回应', '合作', '出海', '泰国', '印尼', '海外', '欧宝', '品牌中心', '开业',
        '自研芯片', '芯片', '台积电', '检测报告', '可靠性', '垫底', '榜单', '销量', '爆单',
        '发布会', '战略', '创始人', '总裁', '副总裁', 'CEO', '高管', '法拉利', 'F1', '维斯塔潘',
        '夺冠', '召回', '停产', '合并', '裁员', '融资', '财报', '历史', '事件',
    )
    buy_use_signals = (
        '油价', '成品油', '汽油', '交付', '售价', '万元', '起', '续航', '充电', '换电', '电池',
        '可靠性', '检测', '质量', '故障', '召回', '保养', '家用', '六座', '五座', '买车',
        '降价', '优惠', '配置', '插混', '纯电', '混动', '增程', '性价比', '购置税', '车险',
    )
    test_drive_signals = (
        '实车', '曝光', '谍照', '上市', '发布', '车机', '上手', '方向盘', '底盘', '零百',
        '加速', '纯电版', '新款', '全新一代', '轿跑', 'SUV', 'MPV', '试驾', '评测', '实拍',
        '配色', '车长', '体验', '外观', '内饰', '智驾',
    )
    if any(k in text for k in brand_signals):
        matched.append('brand_story')
    if any(k in text for k in buy_use_signals):
        matched.append('buy_use')
    if any(k in text for k in test_drive_signals):
        matched.append('test_drive')
    if not matched:
        matched.append('brand_story')
    return matched[:2]


def build_search_keyword(title):
    brands, models, _ = _extract_entities(title)
    parts = []
    for canon, _ in BRAND_CANONICAL:
        if canon in brands:
            parts.append(canon)
            break
    if models:
        m = sorted(models, key=lambda x: (-len(x), x))[0]
        if not any(m.lower() in p.lower() for p in parts):
            parts.append(m)
    if len(parts) < 2:
        for tok in ('油价', '交付', '新款', '上市', '曝光', '召回', '车机', '方向盘', '可靠性', '芯片', '合作', '夺冠'):
            if tok in (title or '') and tok not in parts:
                parts.append(tok)
                break
    kw = ' '.join(parts).strip()
    if len(kw) >= 2:
        return kw[:24]
    cleaned = re.sub(r'[【】\[\]（）()《》“”"\'！!？?：:，,。.\-]+', ' ', title or '').strip()
    return cleaned[:16]


def build_angles(title, directions, summary=''):
    """生成明确的「创作建议」，不冒充新闻事实或未测数据。"""
    kw = build_search_keyword(title)
    subject = kw or (title or '')[:14]
    angles = []
    for did in directions:
        d = DIRECTION_MAP.get(did)
        if not d:
            continue
        if did == 'brand_story':
            text = f'围绕「{subject}」讲清这次动作背后的品牌逻辑或行业信号，先用一句话交代事实出处，再帮观众听懂为什么这件事值得关注。'
        elif did == 'buy_use':
            text = f'站在普通车主或准备买车的人视角，拆解「{subject}」对价格、交付、用车成本或可靠性有什么实际影响，帮大家避坑或判断是否值得等。'
        else:
            text = f'结合公开信息梳理「{subject}」看实车时最值得重点核对的 2–3 个点（配置、空间、车机或底盘变化）；没有亲测前只讲公开变化，不编造试驾感受。'
        angles.append({
            'direction_id': did,
            'direction_short': d['short'],
            'direction_label': d['label'],
            'kind': '创作建议',
            'text': text,
        })
    return angles


def _http_get(url, timeout=FEED_TIMEOUT):
    req = urllib.request.Request(url, headers={
        'User-Agent': UA,
        'Accept': 'application/json, application/xml, text/xml, */*',
    })
    with urllib.request.urlopen(req, timeout=timeout) as response:
        data = response.read(MAX_FEED_BYTES + 1)
    if len(data) > MAX_FEED_BYTES:
        raise ValueError('来源数据超过 2MB 上限，已停止读取')
    return data


def _fetch_douyin_hot_source(db_hot_rows=None, fetcher=None, auto=True):
    fetched_at = now_iso()
    rows = (fetcher() if fetcher else radar.fetch_hot())
    items = []
    for r in rows:
        word = (r.get('word') or '').strip()
        if not word:
            continue
        rank = r.get('rank')
        heat = r.get('hot_value')
        extra = (db_hot_rows or {}).get((rank, word)) or {}
        classified_auto = extra.get('track') == '汽车' or extra.get('related') is True
        if auto and not (is_automotive_text(word) or (classified_auto and not any(b.lower() in word.lower() for b in NON_AUTO_EXCLUSIONS))):
            continue
        items.append({
            'source_id': 'douyin_hot',
            'source': '抖音热榜',
            'source_kind': 'hot_list',
            'title': word,
            'summary': f'抖音实时热榜第 {rank} 位词条，可查看抖音搜索讨论或抓取近 7 天相关视频样本。',
            'url': 'https://www.douyin.com/search/' + urllib.parse.quote(word),
            'published_at': '',
            'collected_at': fetched_at,
            'rank': rank,
            'hot_value': heat,
        })
    return {
        'id': 'douyin_hot',
        'name': '抖音热榜',
        'ok': True,
        'total_count': len(rows),
        'matched_count': len(items),
        'error': '',
        'fetched_at': fetched_at,
        'raw_hot_rows': rows,
        'items': items,
    }


def _parse_rss_xml(raw_bytes, source_id, source_name, fetched_at, auto=True):
    text = raw_bytes.decode('utf-8', 'ignore').strip()
    root = ET.fromstring(text)
    entries = root.findall('.//item') + root.findall('.//{http://www.w3.org/2005/Atom}entry')
    items = []
    for entry in entries:
        title = clean_html_text(entry.findtext('title') or entry.findtext('{*}title') or '', limit=120)
        atom_link = entry.find('{*}link')
        link = safe_url(entry.findtext('link') or (atom_link.get('href') if atom_link is not None else '') or '')
        pub = parse_timestamp(entry.findtext('pubDate') or entry.findtext('{*}published') or '', reject_future=True)
        desc = clean_html_text(entry.findtext('description') or entry.findtext('{*}summary') or '', limit=180)
        if not title or not link:
            continue
        if auto and not is_automotive_text(title, desc):
            continue
        items.append({
            'source_id': source_id,
            'source': source_name,
            'source_kind': 'news_rss',
            'title': title,
            'summary': desc or title,
            'url': link,
            'published_at': pub,
            'first_seen_at': fetched_at,
            'collected_at': fetched_at,
            'rank': None,
            'hot_value': None,
        })
    return len(entries), items


def _fetch_rss_source(source, http_get=None, auto=True):
    fetched_at = now_iso()
    raw = (http_get or _http_get)(source['url'])
    total, items = _parse_rss_xml(raw, source['id'], source['name'], fetched_at, auto)
    return {
        'id': source['id'],
        'name': source['name'],
        'ok': True,
        'total_count': total,
        'matched_count': len(items),
        'error': '',
        'fetched_at': fetched_at,
        'items': items,
    }


def _hot_list_entries(rows, source):
    fetched_at = now_iso()
    return [dict(source_id=source['id'], source=source['name'], source_kind='hot_list',
                 title=row['word'], summary=row['word'], url=source['search'] + urllib.parse.quote(row['word']),
                 published_at='', collected_at=fetched_at, rank=row['rank'], hot_value=row['hot_value'])
            for row in rows if isinstance(row.get('word'), str) and row['word'].strip()]


def _local_hot_entries(db, day):
    platforms = {
        'douyin': ('douyin_hot', '抖音热榜', 'https://www.douyin.com/search/'),
        'bilibili': ('bili_hot', '哔哩哔哩热搜', 'https://search.bilibili.com/all?keyword='),
        'youtube': ('youtube_hot', 'YouTube 热榜', 'https://www.youtube.com/results?search_query='),
        'x': ('x_hot', 'X 热榜', 'https://x.com/search?q='),
    }
    entries = []
    for row in db.execute('select * from hot where day=? order by rank,platform', (day,)):
        platform = row['platform']
        ident, name, search = platforms.get(platform, (platform, platform, ''))
        entries.extend(_hot_list_entries([dict(row)], dict(id=ident, name=name, search=search)))
    return entries


def _choose_best_title(sources):
    def score(s):
        t = s.get('title') or ''
        s_pref = {'ithome_rss': 3, 'ifanr_rss': 3, 'mydrivers_rss': 2, 'douyin_hot': 1}.get(s.get('source_id'), 1)
        penalty = t.count('！') + t.count('!')
        return (s_pref, -penalty, len(t))
    return max(sources, key=score)['title']


def _choose_best_summary(sources):
    ranked = sorted(
        sources,
        key=lambda s: (
            1 if s.get('source_kind') == 'news_rss' else 0,
            len(s.get('summary') or ''),
        ),
        reverse=True,
    )
    return (ranked[0].get('summary') or ranked[0].get('title') or '').strip()


def _dedup_sources(sources):
    seen = {}
    for s in sources:
        key = (s.get('source_id') or s.get('source'), s.get('url') or _normalize_title(s.get('title')))
        prev = seen.get(key)
        if not prev:
            seen[key] = dict(s, first_seen_at=s.get('first_seen_at') or s.get('collected_at') or '')
        else:
            first_seen = min(filter(None, [prev.get('first_seen_at') or prev.get('collected_at'),
                                           s.get('first_seen_at') or s.get('collected_at')]), default='')
            chosen = dict(s if (s.get('collected_at') or '') >= (prev.get('collected_at') or '') else prev)
            chosen['first_seen_at'] = first_seen
            seen[key] = chosen
    return sorted(
        seen.values(),
        key=lambda s: (
            0 if s.get('source_id') == 'douyin_hot' else 1,
            s.get('published_at') or '9999',
            s.get('source') or '',
        ),
    )


def _event_fingerprint(title, day):
    base = _normalize_title(title)[:80] + '|' + (day or '')
    return hashlib.sha1(base.encode('utf-8')).hexdigest()[:14]


def _make_event_record(pid, sources, existing_id=None, general=None):
    merged = _dedup_sources(sources)
    title = _choose_best_title(merged)
    summary = _choose_best_summary(merged)
    pub_times = [s['published_at'] for s in merged if s.get('published_at')]
    col_times = [s['collected_at'] for s in merged if s.get('collected_at')]
    published_at = min(pub_times) if pub_times else ''
    collected_at = max(col_times) if col_times else now_iso()
    first_seen_at = min((s.get('first_seen_at') or s.get('collected_at') for s in merged if s.get('first_seen_at') or s.get('collected_at')), default=collected_at)
    day = (published_at or first_seen_at)[:10]
    hot_src = next((s for s in merged if s.get('rank') is not None), None)
    primary = next((s for s in merged if s.get('source_kind') == 'news_rss'), merged[0])
    if general is None:
        directions = classify_directions(title, summary)
        angles = build_angles(title, directions, summary)
        kw = build_search_keyword(title)
    else:
        _, directions, angles, kw = _general_story(title, summary, general)
    fp = _event_fingerprint(title, day)
    profile_tag = hashlib.sha1(pid.encode('utf-8')).hexdigest()[:8]
    ident = existing_id or ('hot-event:' + profile_tag + ':' + fp)
    return {
        'id': ident,
        'profile_id': pid,
        'title': title,
        'summary': summary,
        'sources_json': json.dumps(merged, ensure_ascii=False),
        'source_count': len({s.get('source') for s in merged if s.get('source')}),
        'primary_source': primary.get('source') or '',
        'primary_url': primary.get('url') or '',
        'published_at': published_at,
        'collected_at': collected_at,
        'hot_rank': hot_src.get('rank') if hot_src else None,
        'hot_value': hot_src.get('hot_value') if hot_src else None,
        'directions_json': json.dumps(directions, ensure_ascii=False),
        'angles_json': json.dumps(angles, ensure_ascii=False),
        'search_keyword': kw,
        'fingerprint': fp,
        'day': day,
        'updated_at': now_iso(),
    }


def merge_raw_items(existing_rows, raw_items, pid, general=None):
    """将新抓到的多源条目按同一事件合并，并保留已有事件 ID（维持收藏状态）。"""
    clusters = []
    for row in existing_rows:
        try:
            srcs = json.loads(row['sources_json'] or '[]')
        except ValueError:
            srcs = []
        if not srcs:
            continue
        clusters.append({
            'existing_id': row['id'],
            'title': row['title'],
            'ref_time': row['published_at'] or row['collected_at'],
            'sources': list(srcs),
        })

    for item in raw_items:
        item_time = item.get('published_at') or item.get('collected_at')
        matched_cluster = None
        for cluster in clusters:
            if any(
                s.get('url') and s.get('url') == item.get('url') and s.get('source_id') == item.get('source_id')
                for s in cluster['sources']
            ):
                matched_cluster = cluster
                break
            if _events_same_story(cluster['title'], cluster['ref_time'], item['title'], item_time):
                matched_cluster = cluster
                break
        if matched_cluster is not None:
            matched_cluster['sources'].append(item)
            matched_cluster['title'] = _choose_best_title(matched_cluster['sources'])
            if item_time and (not matched_cluster['ref_time'] or item_time < matched_cluster['ref_time']):
                matched_cluster['ref_time'] = item_time
        else:
            clusters.append({
                'existing_id': None,
                'title': item['title'],
                'ref_time': item_time,
                'sources': [item],
            })

    records = []
    used_ids = set()
    for cluster in clusters:
        rec = _make_event_record(pid, cluster['sources'], existing_id=cluster['existing_id'], general=general)
        if rec['id'] in used_ids:
            suffix = hashlib.sha1((rec['title'] + rec['primary_url']).encode('utf-8')).hexdigest()[:6]
            rec['id'] = f"{rec['id']}-{suffix}"
        used_ids.add(rec['id'])
        records.append(rec)
    return records


def refresh_events(db, pid, fetchers=None, classify_douyin=False):
    if not _REFRESH_LOCK.acquire(blocking=False):
        raise ValueError('赛道热点正在刷新，请等本轮完成。')
    try:
        return _refresh_events_unlocked(db, pid, fetchers, classify_douyin)
    finally:
        _REFRESH_LOCK.release()


def _refresh_events_unlocked(db, pid, fetchers=None, classify_douyin=False):
    """手动刷新车圈热点：并发拉取 4 个公开来源，合并去重后写入本地表。"""
    init_schema(db)
    attempt_at = now_iso()
    fetchers = fetchers or {}

    general = None if is_auto_profile(db, pid) else _general_context(db, pid)
    sources = EVENT_SOURCES if general is None else (*EVENT_SOURCES, BILI_SOURCE)
    label = track_name(db, pid)
    today_str = radar.today()
    local_items = _local_hot_entries(db, today_str) if general is not None else []
    prev_hot = {
        (r['rank'], r['word']): r
        for r in radar.hot_items(db, today_str, radar.hot_context(db), 'douyin')
    }

    def run_source(src):
        sid = src['id']
        try:
            if sid == 'douyin_hot':
                return _fetch_douyin_hot_source(prev_hot, fetcher=fetchers.get('douyin_hot'), auto=general is None)
            if sid == 'bili_hot':
                import platforms
                rows = (fetchers.get(sid) or platforms.bili_hot)()
                items = _hot_list_entries(rows, dict(src, search='https://search.bilibili.com/all?keyword='))
                return dict(id=sid, name=src['name'], ok=True, total_count=len(rows),
                            matched_count=len(items), error='', fetched_at=now_iso(), items=items)
            return _fetch_rss_source(src, http_get=fetchers.get(sid), auto=general is None)
        except Exception as exc:
            err = str(exc).strip() or type(exc).__name__
            return {
                'id': sid,
                'name': src['name'],
                'ok': False,
                'total_count': 0,
                'matched_count': 0,
                'error': err[:120],
                'fetched_at': now_iso(),
                'items': [],
            }

    results_by_id = {}
    with ThreadPoolExecutor(max_workers=len(sources)) as pool:
        futs = {pool.submit(run_source, src): src['id'] for src in sources}
        for fut in as_completed(futs):
            res = fut.result()
            results_by_id[res['id']] = res

    ordered = [results_by_id[s['id']] for s in sources if s['id'] in results_by_id]

    dy_res = results_by_id.get('douyin_hot')
    if dy_res and dy_res.get('ok') and dy_res.get('raw_hot_rows'):
        radar.save_hot(db, today_str, dy_res['raw_hot_rows'], 'douyin')
        if classify_douyin and general is None:
            radar.try_classify_hot(db, today_str, 'douyin')
            refreshed_hot = {
                (r['rank'], r['word']): r
                for r in radar.hot_items(db, today_str, radar.hot_context(db), 'douyin')
            }
            dy_res = _fetch_douyin_hot_source(refreshed_hot, fetcher=lambda: dy_res['raw_hot_rows'])
            results_by_id['douyin_hot'] = dy_res
            ordered = [results_by_id[s['id']] for s in sources if s['id'] in results_by_id]

    raw_items = [item for res in ordered for item in (res.get('items') or [])] + local_items
    ok_sources = [res for res in ordered if res['ok']]
    failed_sources = [res for res in ordered if not res['ok']]

    prev_run = db.execute(
        "select last_success_at from track_hot_runs where profile_id=? and kind='events'",
        (pid,),
    ).fetchone()
    last_success_at = prev_run['last_success_at'] if prev_run else ''

    source_summary = [
        {
            'id': r['id'],
            'name': r['name'],
            'ok': r['ok'],
            'total_count': r['total_count'],
            'matched_count': r['matched_count'],
            'error': r['error'],
            'fetched_at': r['fetched_at'],
        }
        for r in ordered
    ]

    if not ok_sources and not local_items:
        status = 'failed'
        message = '本次所有热点来源读取失败，已保留之前保存的记录。'
    else:
        cutoff = (now_cst() - timedelta(days=RETENTION_DAYS)).strftime('%Y-%m-%d')
        existing = [
            dict(r)
            for r in db.execute(
                'select * from track_hot_events where profile_id=? and day>=?',
                (pid, cutoff),
            )
        ]
        merged_records = merge_raw_items(existing, raw_items, pid, general=general)
        with db:
            # Keep saved events so the user's source and collection remain reviewable.
            db.execute('''delete from track_hot_events where profile_id=? and day<? and id not in (
                select s.source_id from studio_topic_sources s
                join production_topics t on t.id=s.topic_id
                where s.profile_id=? and t.stage!='parked')''', (pid, cutoff, pid))
            for rec in merged_records:
                db.execute('''
                    insert into track_hot_events(
                        id, profile_id, title, summary, sources_json, source_count,
                        primary_source, primary_url, published_at, collected_at,
                        hot_rank, hot_value, directions_json, angles_json,
                        search_keyword, fingerprint, day, updated_at
                    ) values(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                    on conflict(id) do update set
                        title=excluded.title,
                        summary=excluded.summary,
                        sources_json=excluded.sources_json,
                        source_count=excluded.source_count,
                        primary_source=excluded.primary_source,
                        primary_url=excluded.primary_url,
                        published_at=excluded.published_at,
                        collected_at=excluded.collected_at,
                        hot_rank=excluded.hot_rank,
                        hot_value=excluded.hot_value,
                        directions_json=excluded.directions_json,
                        angles_json=excluded.angles_json,
                        search_keyword=excluded.search_keyword,
                        fingerprint=excluded.fingerprint,
                        day=excluded.day,
                        updated_at=excluded.updated_at
                    where track_hot_events.profile_id=excluded.profile_id
                ''', (
                    rec['id'], rec['profile_id'], rec['title'], rec['summary'], rec['sources_json'],
                    rec['source_count'], rec['primary_source'], rec['primary_url'], rec['published_at'],
                    rec['collected_at'], rec['hot_rank'], rec['hot_value'], rec['directions_json'],
                    rec['angles_json'], rec['search_keyword'], rec['fingerprint'], rec['day'],
                    rec['updated_at'],
                ))
        last_success_at = attempt_at
        if not ok_sources:
            last_success_at = prev_run['last_success_at'] if prev_run else ''
            status = 'failed'
            message = '本次公开来源读取失败，已合并本地热榜记录。'
        elif not raw_items:
            status = 'empty'
            message = f'已检查 {len(ok_sources)}/{len(ordered)} 个来源，本轮暂无新的「{label}」热点，旧记录已保留。'
        elif failed_sources:
            status = 'partial'
            bad_names = '、'.join(r['name'] for r in failed_sources)
            message = f'已更新 {len(raw_items)} 条「{label}」线索（{bad_names} 暂未读到，已保留旧记录）。'
        else:
            status = 'ok'
            message = f'已从 {len(ok_sources)} 个来源更新 {len(raw_items)} 条「{label}」线索，合并后共 {len(merged_records)} 件热点事件。'

    db.execute('''
        insert into track_hot_runs(profile_id, kind, status, message, last_attempt_at, last_success_at, sources_json, query)
        values(?,?,?,?,?,?,?,?)
        on conflict(profile_id, kind) do update set
            status=excluded.status,
            message=excluded.message,
            last_attempt_at=excluded.last_attempt_at,
            last_success_at=excluded.last_success_at,
            sources_json=excluded.sources_json
    ''', (pid, 'events', status, message, attempt_at, last_success_at, json.dumps(source_summary, ensure_ascii=False), ''))
    db.commit()
    return build(db, pid)


def _clean_track_items(raw_rows, auto=True):
    """按 7 天发布时间过滤、按视频 ID 去重、按公开点赞倒序整理抖音搜索样本。"""
    if not isinstance(raw_rows, list) or not raw_rows:
        return [], 0
    current = radar.now()
    cutoff = current - timedelta(days=7)
    found = {}
    excluded = 0
    for raw in raw_rows:
        item = radar.search_item(raw)
        if not item:
            excluded += 1
            continue
        try:
            pub = datetime.fromisoformat(item['published_at'].replace('Z', '+00:00'))
            if pub.tzinfo is None:
                pub = pub.replace(tzinfo=CST)
            if not cutoff <= pub <= current + timedelta(minutes=10):
                raise ValueError()
        except (ValueError, TypeError, OverflowError):
            excluded += 1
            continue
        ident = item['aweme_id']
        item['url'] = 'https://www.douyin.com/video/' + ident
        item['desc'] = (item.get('desc') or '')[:5000]
        item['author'] = (item.get('author') or '')[:150]
        if auto and not is_automotive_text(item['desc']):
            excluded += 1
            continue
        # 保留有效的公开收藏/转发数（缺失仍留 None，不补 0）
        if isinstance(raw, dict):
            for extra_key in ('favorites', 'shares'):
                val = raw.get(extra_key)
                if type(val) is int and 0 <= val <= 9007199254740991:
                    item[extra_key] = val
                else:
                    item.setdefault(extra_key, None)
        if ident not in found:
            found[ident] = item
    rows = sorted(found.values(), key=lambda x: (x.get('likes') is None, -(x.get('likes') or 0), x['aweme_id']))
    return rows, excluded


def search_videos(db, pid, query, reader=None):
    """手动搜索抖音近 7 天赛道视频样本（按点赞排序去重）。"""
    init_schema(db)
    query = workbench.text(query, '搜索词', 60, True)
    track = track_key(db, pid)
    auto = track == '汽车'
    run_kind = 'videos' if auto else 'videos:general'
    if auto and any(bad.lower() in query.lower() for bad in NON_AUTO_EXCLUSIONS):
        raise ValueError('汽车赛道请搜索车企、车型或用车相关词。')
    account = radar.account(db)
    attempt_at = now_iso()

    def save_run(status, message, success_at=None):
        prev = db.execute(
            "select last_success_at from track_hot_runs where profile_id=? and kind=?",
            (pid, run_kind),
        ).fetchone()
        keep_success = success_at if success_at is not None else (prev['last_success_at'] if prev else '')
        db.execute('''
            insert into track_hot_runs(profile_id, kind, status, message, last_attempt_at, last_success_at, sources_json, query)
            values(?,?,?,?,?,?,?,?)
            on conflict(profile_id, kind) do update set
                status=excluded.status,
                message=excluded.message,
                last_attempt_at=excluded.last_attempt_at,
                last_success_at=excluded.last_success_at,
                query=excluded.query
        ''', (pid, run_kind, status, message, attempt_at, keep_success, '[]', query))
        db.commit()

    if not account.get('logged_in'):
        msg = '还没有登录抖音小号，请先点击「登录抖音小号」完成扫码后再搜索。'
        save_run('need_login', msg)
        raise ValueError(msg)
    if account.get('status') == 'RATE_LIMITED':
        if time.time() - (account.get('blocked_at') or 0) < 24 * 3600:
            msg = account.get('message') or radar.MESSAGES['RATE_LIMITED']
            save_run('rate_limited', msg)
            raise ValueError(msg)
    if account.get('status') == 'PLATFORM_BLOCKED':
        msg = '抖音搜索触发了安全验证，请点击「打开抖音验证窗口」由你本人滑一下验证，通过后再点搜索。'
        save_run('blocked', msg)
        raise ValueError(msg)

    # Share the same minimum interval as every other Douyin search in this app.
    workbench.track_read_guard(db)

    started = workbench.stamp()
    db.execute('''
        insert into track_video_searches(profile_id, track, query, status, message, started_at)
        values(?, ?, ?, 'running', ?, ?)
        on conflict(profile_id, track) do update set
            query=excluded.query, status='running', message=excluded.message,
            started_at=excluded.started_at, finished_at=''
    ''', (pid, track, query, f'正在搜索抖音近 7 天「{track_name(db,pid)}」视频样本…', started))
    db.commit()
    # Reserve the interval before the request; a failed request still counts.
    radar.set_account(db, last_search_at=time.time(), last_read_kind='hot_video_search')

    try:
        response = (reader or radar.dy)('search', query, 30, 7)
        if not isinstance(response, dict) or not response.get('ok'):
            code = (response.get('error') or {}).get('code', 'UPSTREAM_BROKEN') if isinstance(response, dict) else 'UPSTREAM_BROKEN'
            if code in ('NEED_LOGIN', 'PLATFORM_BLOCKED', 'RATE_LIMITED'):
                radar.set_account(db, status=code, blocked_at=time.time(), message=radar.MESSAGES[code])
            messages = {
                'NEED_LOGIN': '抖音小号登录已失效，请点击「登录抖音小号」重新扫码。',
                'PLATFORM_BLOCKED': '抖音搜索弹出了安全验证，请点击「打开抖音验证窗口」本人完成验证后重试；之前保存的结果仍保留。',
                'RATE_LIMITED': radar.MESSAGES['RATE_LIMITED'],
                'TIMEOUT': '抖音搜索超时，无法确认结果。已有记录已保留，请稍后再试。',
                'NO_PUBLIC_DATA': f'本次搜索「{query}」在近 7 天内未读到公开视频样本，可以换个更常见的赛道关键词。',
            }
            msg = messages.get(code, '抖音搜索暂时不可用，已保留之前的视频样本，请稍后再试。')
            db.execute('''
                update track_video_searches set status='failed', message=?, finished_at=?
                where profile_id=? and track=?
            ''', (msg, workbench.stamp(), pid, track))
            db.commit()
            save_run('blocked' if code == 'PLATFORM_BLOCKED' else 'failed', msg)
            raise ValueError(msg)

        items, excluded = _clean_track_items(response.get('items'), auto=auto)
        observed = workbench.stamp()
        radar.set_account(
            db, status='ready', blocked_at=0, last_search_at=time.time(),
            last_read_kind='hot_video_search', message='已完成抖音赛道视频搜索。',
        )
        if not items:
            msg = f'近 7 天内按「{query}」没有找到符合条件的公开视频，之前保存的结果已保留。'
            db.execute('''
                update track_video_searches set status='done', message=?, finished_at=?
                where profile_id=? and track=?
            ''', (msg, observed, pid, track))
            db.commit()
            save_run('empty', msg, success_at=attempt_at)
            return msg

        with db:
            db.execute("delete from track_video_results where profile_id=? and track=?", (pid, track))
            for pos, item in enumerate(items, 1):
                db.execute('''
                    insert into track_video_results(profile_id, track, video_id, position, document, observed_at)
                    values(?, ?, ?, ?, ?, ?)
                ''', (pid, track, item['aweme_id'], pos, json.dumps(item, ensure_ascii=False), observed))
            msg = f'按「{query}」读到 {len(items)} 条近 7 天抖音公开视频样本（按点赞排序，仅作搜索样本参考）。'
            if excluded:
                scope = '或非汽车内容' if auto else ''
                msg += f'另有 {excluded} 条资料不全、超出时间范围{scope}未展示。'
            db.execute('''
                update track_video_searches
                set status='done', message=?, finished_at=?, last_success_at=?, last_success_query=?
                where profile_id=? and track=?
            ''', (msg, observed, observed, query, pid, track))
        save_run('ok', msg, success_at=attempt_at)
        return msg
    except ValueError:
        raise
    except Exception:
        msg = '读取抖音赛道视频时出现异常，已有结果已保留。'
        db.execute('''
            update track_video_searches set status='failed', message=?, finished_at=?
            where profile_id=? and track=?
        ''', (msg, workbench.stamp(), pid, track))
        db.commit()
        save_run('failed', msg)
        raise ValueError(msg) from None


def _saved_topic_map(db, pid):
    rows = db.execute('''
        select s.source_id, s.topic_id
        from studio_topic_sources s
        join production_topics t on t.id = s.topic_id
        where s.profile_id = ? and t.stage != 'parked'
    ''', (pid,)).fetchall()
    return {r['source_id']: r['topic_id'] for r in rows}


def _library_comment_map(db, pid):
    rows = db.execute('''
        select r.video_id, e.comments, e.comments_status
        from research_refs r
        left join reference_evidence e on e.profile_id=r.profile_id and e.video_id=r.video_id
        where r.profile_id=?
    ''', (pid,)).fetchall()
    out = {}
    for r in rows:
        count = 0
        if r['comments']:
            try:
                count = len(json.loads(r['comments']))
            except ValueError:
                count = 0
        out[r['video_id']] = {
            'in_library': True,
            'comment_sample_count': count,
            'comments_status': r['comments_status'] or '',
        }
    return out


def _event_sort_key(ev):
    ts = ev.get('published_at') or ev.get('first_seen_at') or ev.get('collected_at') or ''
    ep = to_epoch(ts) or 0
    recent = 0 <= now_cst().timestamp() - ep <= 48 * 3600
    tier = 2 if (recent and ev.get('hot_rank') is not None) else (1 if (recent and ev.get('source_count', 1) >= 2) else 0)
    return (tier, ep)


def videos_payload(db, pid):
    import viral_prob
    init_schema(db)
    track = track_key(db, pid)
    persona = workbench.persona(db, pid)
    general = None if track == '汽车' else _general_context(db, pid)
    direction_map = DIRECTION_MAP if general is None else {d['id']: d for d in general[0]}
    now_ep = now_cst().timestamp()
    saved_map = _saved_topic_map(db, pid)
    lib_map = _library_comment_map(db, pid)
    search_row = db.execute(
        "select * from track_video_searches where profile_id=? and track=?",
        (pid, track),
    ).fetchone()
    run_row = db.execute(
        "select * from track_hot_runs where profile_id=? and kind=?",
        (pid, 'videos' if general is None else 'videos:general'),
    ).fetchone()
    items = []
    for row in db.execute(
        "select document, observed_at from track_video_results where profile_id=? and track=? order by position",
        (pid, track),
    ):
        try:
            raw = json.loads(row['document'])
        except ValueError:
            continue
        vid = str(raw.get('aweme_id') or '')
        if not vid:
            continue
        published_at = parse_timestamp(raw.get('published_at') or '', reject_future=True)
        pub_ep = to_epoch(published_at)
        in_7d = pub_ep is not None and 0 <= now_ep - pub_ep <= 7 * 86400
        ident = 'hot-video:' + vid
        title = (raw.get('desc') or '').strip() or '无标题抖音视频'
        author = (raw.get('author') or '').strip() or '未知博主'
        lib_info = lib_map.get(vid) or {'in_library': False, 'comment_sample_count': 0, 'comments_status': ''}
        if general is None:
            directions = classify_directions(title)
            angles = build_angles(title, directions)
        else:
            _, directions, angles, _ = _general_story(title, '', general)
        item = {
            'id': ident,
            'aweme_id': vid,
            'title': title,
            'one': title,
            'author': author,
            'author_sec_uid': raw.get('author_sec_uid') or '',
            'followers': raw.get('followers'),
            'cover': safe_url(raw.get('cover')) or '',
            'url': safe_url(raw.get('url')) or ('https://www.douyin.com/video/' + vid),
            'likes': raw.get('likes'),
            'comments': raw.get('comments'),
            'favorites': raw.get('favorites'),
            'shares': raw.get('shares'),
            'views': raw.get('views'),
            'duration': raw.get('duration'),
            'published_at': published_at,
            'collected_at': parse_timestamp(row['observed_at'] or '') or (row['observed_at'] or ''),
            'in_7d': in_7d,
            'directions': [direction_map[d] for d in directions if d in direction_map],
            'direction_ids': directions,
            'angles': angles,
            'angle': '[创作建议] ' + (angles[0]['text'] if angles else ''),
            'why': f'抖音搜索样本 · {author} · https://www.douyin.com/video/{vid}' + (f" · 点赞 {raw.get('likes')}" if raw.get('likes') is not None else ''),
            'source': '抖音近7天搜索样本' if in_7d else '历史抖音搜索样本',
            'in_library': lib_info['in_library'],
            'comment_sample_count': lib_info['comment_sample_count'],
            'fav': ident in saved_map,
            'saved_id': saved_map.get(ident),
        }
        item.update(viral_prob.score_low_fan_video(item, persona=persona))
        items.append(item)
    account = radar.account(db)
    return {
        'items': items,
        'search': dict(search_row) if search_row else None,
        'run': dict(run_row) if run_row else None,
        'account': {
            'logged_in': bool(account.get('logged_in')),
            'status': account.get('status') or ('ready' if account.get('logged_in') else 'NEED_LOGIN'),
            'message': account.get('message') or '',
        },
        'note': '按关键词搜索时筛选近 7 天公开视频；保存后超过 7 天的条目会标为历史样本。按点赞排序，不代表官方赛道榜或爆款率。',
    }


def build(db, pid):
    import viral_prob
    init_schema(db)
    auto = is_auto_profile(db,pid)
    persona = workbench.persona(db, pid)
    general = None if auto else _general_context(db,pid)
    directions = list(DIRECTIONS) if auto else general[0]
    direction_map = {d['id']: d for d in directions}
    saved_map = _saved_topic_map(db, pid)
    rows = db.execute(
        'select * from track_hot_events where profile_id=? order by coalesce(nullif(published_at, ""), collected_at) desc',
        (pid,),
    ).fetchall()

    if general is not None:
        local = _local_hot_entries(db, radar.today())
        if local:
            rows = merge_raw_items(rows, local, pid, general=general)
    now_ep = now_cst().timestamp()
    events = []
    for r in rows:
        try:
            sources = json.loads(r['sources_json'] or '[]')
        except ValueError:
            sources = []
        try:
            dir_ids = json.loads(r['directions_json'] or '[]')
        except ValueError:
            dir_ids = []
        try:
            angles = json.loads(r['angles_json'] or '[]')
        except ValueError:
            angles = []
        if auto and dir_ids and not any(d in DIRECTION_MAP for d in dir_ids):
            if not is_automotive_text(r['title'], r['summary']):
                continue
            dir_ids = classify_directions(r['title'], r['summary'])
            angles = build_angles(r['title'], dir_ids, r['summary'])
        score = 0
        keyword = r['search_keyword'] or build_search_keyword(r['title'])
        if general is not None:
            score, dir_ids, angles, keyword = _general_story(r['title'], r['summary'], general)
        first_seen_at = min((s.get('first_seen_at') or s.get('collected_at') for s in sources if s.get('first_seen_at') or s.get('collected_at')), default=r['collected_at'])
        published_at = parse_timestamp(r['published_at'], reject_future=True)
        ref_ep = to_epoch(published_at or first_seen_at) or 0
        age_hours = (now_ep - ref_ep) / 3600.0 if ref_ep and ref_ep <= now_ep + 600 else None
        ev = {
            'id': r['id'],
            'title': r['title'],
            'one': r['title'],
            'summary': r['summary'] or r['title'],
            'sources': sources,
            'source_count': r['source_count'],
            'source_names': list(dict.fromkeys(s.get('source') for s in sources if s.get('source'))),
            'primary_source': r['primary_source'],
            'url': r['primary_url'],
            'published_at': published_at,
            'first_seen_at': first_seen_at,
            'collected_at': r['collected_at'],
            'day': r['day'],
            'age_hours': round(age_hours, 1) if age_hours is not None else None,
            'in_48h': age_hours is not None and age_hours <= 48.0,
            'in_7d': age_hours is not None and age_hours <= 168.0,
            'hot_rank': r['hot_rank'],
            'hot_value': r['hot_value'],
            'direction_ids': dir_ids,
            'directions': [direction_map[d] for d in dir_ids if d in direction_map],
            'angles': angles,
            'angle': '[创作建议] ' + (angles[0]['text'] if angles else ''),
            'why': (
                f"{r['primary_source']}"
                + (f" · 发布于 {published_at[:16].replace('T', ' ')}" if published_at else f" · 首次采集 {first_seen_at[:16].replace('T', ' ')}")
                + (f" · {r['primary_url']}" if r['primary_url'] else '')
            ),
            'search_keyword': keyword,
            'track_match': auto or score > 0,
            'track_match_label': '赛道相关' if auto or score else '跨界参考',
            '_track_score': score,
            'fav': r['id'] in saved_map,
            'saved_id': saved_map.get(r['id']),
        }
        ev.update(viral_prob.score_hot_event(ev, persona=persona, is_auto=auto))
        events.append(ev)

    if auto:
        events.sort(key=lambda e: (e['priority_score'], *_event_sort_key(e)), reverse=True)
    else:
        matched = sorted((e for e in events if e['track_match']),
                         key=lambda e: (e['priority_score'], e['_track_score'], *_event_sort_key(e)), reverse=True)
        cross_track = sorted((e for e in events if not e['track_match']),
                             key=lambda e: (e['priority_score'], *_event_sort_key(e), -(e['hot_rank'] or 1000)), reverse=True)
        shortlist = matched + cross_track[:max(0, 8-len(matched))]
        included = {e['id'] for e in shortlist}
        events = shortlist + [e for e in events if e['fav'] and e['id'] not in included]
    for event in events:
        event.pop('_track_score', None)

    run_row = db.execute(
        "select * from track_hot_runs where profile_id=? and kind='events'",
        (pid,),
    ).fetchone()
    event_run = None
    if run_row:
        try:
            src_status = json.loads(run_row['sources_json'] or '[]')
        except ValueError:
            src_status = []
        event_run = {
            'status': run_row['status'],
            'message': run_row['message'],
            'last_attempt_at': run_row['last_attempt_at'],
            'last_success_at': run_row['last_success_at'],
            'sources': src_status,
        }

    vids = videos_payload(db, pid)

    suggested = []
    for ev in events:
        kw = (ev.get('search_keyword') or '').strip()
        if kw and kw not in suggested:
            suggested.append(kw)
        if len(suggested) >= 4:
            break
    for q in (DEFAULT_VIDEO_QUERIES if auto else general[1]):
        if q not in suggested:
            suggested.append(q)

    return {
        'track_name': track_name(db,pid),
        'is_auto_track': auto,
        'directions': directions,
        'sources': [{'id': s['id'], 'name': s['name'], 'kind': s['kind']} for s in (EVENT_SOURCES if auto else (*EVENT_SOURCES, BILI_SOURCE))],
        'events': events,
        'event_run': event_run,
        'videos': vids['items'],
        'video_search': vids['search'],
        'video_run': vids['run'],
        'video_account': vids['account'],
        'video_note': vids['note'],
        'suggested_queries': suggested[:8],
    }
