"""Deterministic formula-based viral probability & priority scoring engine."""
from datetime import datetime, timezone
import math
import re

SIGNAL_WORDS_RE = re.compile(
    r'发布|上线|实测|对比|降价|新规|更新|开源|升级|曝光|调整|怎么|为什么|避坑|测评|销量|召回|停产|突破|教程|效率|神器|涨价|翻车'
)
CAR_SIGNAL_RE = re.compile(
    r'新车|降价|上市|交付|销量|试驾|评测|召回|续航|智驾|充电|油耗|补贴|比亚迪|小米|理想|问界|蔚来|小鹏|特斯拉|奔驰|宝马|奥迪|吉利|奇瑞|长城|长安|华为'
)


def _clamp_prob(score, low=18, high=95):
    return max(low, min(high, int(round(score))))


def _level(prob):
    if prob >= 75:
        return 'high'
    if prob >= 55:
        return 'mid'
    return 'low'


def _split_terms(raw):
    if isinstance(raw, list):
        parts = [str(x or '').strip() for x in raw]
    else:
        parts = [s.strip() for s in re.split(r'[、，,;；/\n]+', str(raw or '')) if s.strip()]
    seen = []
    for p in parts:
        if len(p) >= 2 and p not in seen:
            seen.append(p[:24])
    return seen


def extract_persona_terms(persona=None):
    """Extract positive track phrases and taboo phrases from the active persona."""
    p = persona if isinstance(persona, dict) else {}
    kws = _split_terms(p.get('keywords') or p.get('雷达关键词'))
    pillars = _split_terms(p.get('pillars') or p.get('内容支柱'))
    field_terms = _split_terms(p.get('field') or p.get('一句话定位'))
    fit_terms = _split_terms(p.get('fit_topics') or p.get('适合的选题'))
    taboos = _split_terms(p.get('constraints') or p.get('禁区'))

    positive = []
    for term in [*kws, *pillars, *field_terms, *fit_terms]:
        if term not in positive:
            positive.append(term)
    return {
        'keywords': kws[:10],
        'positive': positive[:16],
        'taboos': taboos[:10],
    }


def _match_persona_fit(text, terms, max_score=24, base_if_empty=10):
    hay = str(text or '').casefold()
    pos = terms.get('positive') or []
    taboos = terms.get('taboos') or []
    hit_taboo = [t for t in taboos if t.casefold() in hay]
    if not pos:
        score = base_if_empty - (8 if hit_taboo else 0)
        return max(0, min(max_score, score)), [], hit_taboo

    hits = [t for t in pos if t.casefold() in hay]
    raw = 0
    for idx, t in enumerate(hits):
        if idx == 0:
            raw += 12
        elif idx == 1:
            raw += 7
        else:
            raw += 4
    if not hits:
        # Fallback partial 2-char token match on keywords/pillars
        tokens = set()
        for t in pos[:6]:
            for w in re.findall(r'[a-z][a-z0-9.+-]{1,}|[\u4e00-\u9fff]{2}', t.casefold()):
                tokens.add(w)
        tok_hits = sum(1 for w in tokens if w in hay)
        raw = min(10, tok_hits * 3)
    if hit_taboo:
        raw = max(0, raw - 14)
    return max(0, min(max_score, raw)), hits[:4], hit_taboo


def _hours_since(ts_str):
    raw = str(ts_str or '').strip()
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(raw.replace('Z', '+00:00'))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        hrs = (datetime.now(timezone.utc) - dt.astimezone(timezone.utc)).total_seconds() / 3600.0
        return max(0.0, hrs)
    except (ValueError, TypeError, OverflowError):
        return None


def score_hot_event(ev, persona=None, is_auto=False):
    """Score a track hot event for priority ranking and viral probability."""
    terms = extract_persona_terms(persona)
    title = str(ev.get('title') or '')
    summary = str(ev.get('summary') or '')
    text = f'{title} {summary}'
    track_match = bool(ev.get('track_match', True))
    raw_track_score = float(ev.get('_track_score') or 0)

    # 1) 行业契合分 fit (0-38)
    hits, hit_taboo = [], []
    if not track_match:
        fit = 8
        fit_note = '跨界热点参考（未直接命中本行业关键词）'
    elif is_auto:
        hits = [m.group(0) for m in CAR_SIGNAL_RE.finditer(text)][:3]
        fit = 26 + min(12, len(hits) * 4 + (4 if ev.get('directions') else 0))
        fit_note = f'汽车赛道高度契合（命中 {"、".join(hits) if hits else "垂直车讯"}）'
    else:
        pos_fit, hits, hit_taboo = _match_persona_fit(text, terms, max_score=28, base_if_empty=16)
        density_bonus = min(10, int(round(raw_track_score / 2.2))) if raw_track_score > 0 else 4
        fit = min(38, max(12, pos_fit + density_bonus))
        if hit_taboo:
            fit = max(4, fit - 12)
            fit_note = f'命中禁区词（{"、".join(hit_taboo[:2])}）扣分'
        else:
            fit_note = f'命中人设词：{"、".join(hits)}' if hits else '命中当前行业方向词'

    # 2) 全网热度与多源共振 heat (0-30)
    hot_val = ev.get('hot_value')
    hot_rank = ev.get('hot_rank')
    src_cnt = max(1, int(ev.get('source_count') or 1))
    if isinstance(hot_val, (int, float)) and hot_val > 0:
        base_heat = min(20, max(7, int(round(math.log10(max(hot_val, 1000)) * 3.8 - 10))))
    elif isinstance(hot_rank, int) and hot_rank > 0:
        base_heat = max(6, min(20, 21 - hot_rank // 3))
    else:
        base_heat = 11
    resonance = 10 if src_cnt >= 3 else (7 if src_cnt == 2 else 3)
    heat = min(30, base_heat + resonance)
    heat_note = (
        f'热度值 {int(hot_val):,} / {src_cnt} 源共振'
        if isinstance(hot_val, (int, float)) and hot_val > 0
        else (f'热榜 #{hot_rank} / {src_cnt} 源' if hot_rank else f'{src_cnt} 个垂直媒体源')
    )

    # 3) 时效窗口 fresh (0-20)
    age_h = ev.get('age_hours')
    if age_h is None:
        age_h = _hours_since(ev.get('published_at') or ev.get('first_seen_at') or ev.get('collected_at'))
    if age_h is None:
        fresh = 14 if hot_rank else 10
        fresh_note = '实时热榜收录'
    elif age_h <= 6:
        fresh = 20
        fresh_note = f'{max(1, int(round(age_h)))} 小时内首发黄金期'
    elif age_h <= 24:
        fresh = 16
        fresh_note = f'{int(round(age_h))} 小时内新鲜热点'
    elif age_h <= 48:
        fresh = 12
        fresh_note = '48 小时内发酵期'
    elif age_h <= 168:
        fresh = 7
        fresh_note = '近 7 天余温期'
    else:
        fresh = 3
        fresh_note = '超过 7 天旧闻'

    # 4) 切口明确度 actionable (0-7)
    has_angles = bool(ev.get('angles'))
    has_sig = bool(SIGNAL_WORDS_RE.search(text))
    actionable = (5 if has_angles else 2) + (2 if has_sig else 1)
    actionable = min(7, actionable)
    act_note = '有可直接翻拍切口与明确事件信号' if (has_angles and has_sig) else '可提炼观点或跟进解读'

    raw_total = fit + heat + fresh + actionable
    prob = _clamp_prob(raw_total, low=22, high=49 if not track_match else 95)
    cap_tag = '；跨界未直击本行业封顶49%' if not track_match else '（封顶95%）'
    formula = f'爆款概率 {prob}% = 行业契合 {fit} + 热度共振 {heat} + 时效 {fresh} + 切口 {actionable}{cap_tag}'
    priority_score = round((1000.0 if track_match else 0.0) + prob * 4.0 + fit * 2.0 + heat + fresh * 0.5, 2)

    return {
        'viral_prob': prob,
        'viral_level': _level(prob),
        'priority_score': priority_score,
        'viral_formula': formula,
        'viral_factors': [
            {'label': '行业契合', 'score': fit, 'max': 38, 'note': fit_note},
            {'label': '热度与共振', 'score': heat, 'max': 30, 'note': heat_note},
            {'label': '时效窗口', 'score': fresh, 'max': 20, 'note': fresh_note},
            {'label': '切口可行性', 'score': actionable, 'max': 7, 'note': act_note},
        ],
    }


def score_low_fan_video(video, persona=None):
    """Score a searched video for low-follower high-like outlier viral potential."""
    terms = extract_persona_terms(persona)
    likes = video.get('likes')
    followers = video.get('followers')
    comments = video.get('comments') or 0
    favorites = video.get('favorites') or 0
    shares = video.get('shares') or 0
    title = str(video.get('title') or video.get('desc') or '')

    likes_i = int(likes) if isinstance(likes, (int, float)) and likes >= 0 else 0
    fans_i = int(followers) if isinstance(followers, (int, float)) and followers >= 0 else None

    if fans_i is not None and likes_i >= 0:
        ratio_exact = round(likes_i / max(fans_i, 1), 2)
        eff_ratio = likes_i / max(fans_i, 100)
        if eff_ratio >= 5.0:
            outlier = 30
        elif eff_ratio >= 2.0:
            outlier = 26
        elif eff_ratio >= 1.0:
            outlier = 22
        elif eff_ratio >= 0.3:
            outlier = 16
        elif eff_ratio >= 0.1:
            outlier = 11
        else:
            outlier = 6
        if fans_i <= 10000 and likes_i >= 1000:
            outlier = min(38, outlier + 8)
        elif fans_i <= 50000 and likes_i >= 3000:
            outlier = min(38, outlier + 5)
        out_note = f'{fans_i:,} 粉撬动 {likes_i:,} 赞（赞粉比 {ratio_exact:.2f} 倍）'
        is_low_fan_viral = bool(fans_i <= 50000 and likes_i >= 500 and eff_ratio >= 0.3)
    else:
        ratio_exact = None
        outlier = min(22, max(6, int(round(math.log10(max(likes_i, 100)) * 4.5))))
        out_note = f'粉丝数未公开，按点赞 {likes_i:,} 保守折算'
        is_low_fan_viral = False

    # 互动深度 engage (0-22)
    eng_rate = (comments * 2.0 + favorites * 1.5 + shares * 2.0) / max(likes_i, 1) if likes_i else 0.0
    if eng_rate >= 0.25:
        engage = 21
    elif eng_rate >= 0.12:
        engage = 16
    elif eng_rate >= 0.05:
        engage = 11
    else:
        engage = 7
    eng_note = f'评藏转综合互动比 {round(eng_rate * 100, 1)}%'

    # 行业契合 fit (0-23)
    fit, hits, _ = _match_persona_fit(title, terms, max_score=23, base_if_empty=13)
    fit_note = f'命中词：{"、".join(hits)}' if hits else '赛道关键词检索相关'

    # 时效分 fresh (0-12)
    age_h = _hours_since(video.get('published_at'))
    if age_h is None:
        fresh = 6
    elif age_h <= 48:
        fresh = 12
    elif age_h <= 168:
        fresh = 9
    else:
        fresh = 5
    fresh_note = '48小时内新黑马' if fresh == 12 else ('近7天新鲜样本' if fresh == 9 else '历史参考样本')

    prob = _clamp_prob(outlier + engage + fit + fresh, low=20, high=95)
    formula = f'爆款概率 {prob}% = 赞粉比黑马分 {outlier} + 互动深度 {engage} + 行业契合 {fit} + 时效 {fresh}'

    return {
        'like_follower_ratio': ratio_exact,
        'is_low_fan_viral': is_low_fan_viral,
        'viral_prob': prob,
        'viral_level': _level(prob),
        'viral_formula': formula,
        'viral_factors': [
            {'label': '赞粉黑马度', 'score': outlier, 'max': 38, 'note': out_note},
            {'label': '互动收藏比', 'score': engage, 'max': 22, 'note': eng_note},
            {'label': '行业契合', 'score': fit, 'max': 23, 'note': fit_note},
            {'label': '发布时效', 'score': fresh, 'max': 12, 'note': fresh_note},
        ],
    }


def score_creator_video(video, median_likes=None, persona=None):
    """Score a tracked competitor video using burst multiple over creator median."""
    terms = extract_persona_terms(persona)
    likes = video.get('likes')
    likes_i = int(likes) if isinstance(likes, (int, float)) and likes >= 0 else 0
    comments = video.get('comments') or 0
    favorites = video.get('favorites') or 0
    shares = video.get('shares') or 0
    title = str(video.get('title') or '')

    if isinstance(median_likes, (int, float)) and median_likes > 0 and likes is not None:
        burst_ratio = round(likes_i / max(float(median_likes), 1.0), 2)
        if burst_ratio >= 3.0:
            burst = 35
        elif burst_ratio >= 1.8:
            burst = 29
        elif burst_ratio >= 1.2:
            burst = 22
        elif burst_ratio >= 0.8:
            burst = 15
        else:
            burst = 9
        burst_note = f'较博主中位数({int(median_likes):,}赞) 爆发 {burst_ratio:.1f} 倍'
    else:
        burst_ratio = None
        burst = min(24, max(10, int(round(math.log10(max(likes_i, 100)) * 5.0))))
        burst_note = f'样本不足暂按绝对赞 {likes_i:,} 估算'

    eng_rate = (comments * 2.0 + favorites * 1.5 + shares * 2.0) / max(likes_i, 1) if likes_i else 0.0
    engage = 23 if eng_rate >= 0.25 else (18 if eng_rate >= 0.12 else (13 if eng_rate >= 0.05 else 8))
    fit, hits, _ = _match_persona_fit(title, terms, max_score=22, base_if_empty=14)
    age_h = _hours_since(video.get('published_at'))
    fresh = 13 if (age_h is not None and age_h <= 48) else (10 if (age_h is not None and age_h <= 168) else 6)

    prob = _clamp_prob(burst + engage + fit + fresh, low=18, high=95)
    formula = f'爆款概率 {prob}% = 同号爆发倍数 {burst} + 互动深度 {engage} + 契合 {fit} + 时效 {fresh}'

    return {
        'burst_ratio': burst_ratio,
        'viral_prob': prob,
        'viral_level': _level(prob),
        'viral_formula': formula,
        'viral_factors': [
            {'label': '较平时爆发力', 'score': burst, 'max': 36, 'note': burst_note},
            {'label': '评藏转深度', 'score': engage, 'max': 24, 'note': f'综合互动比 {round(eng_rate * 100, 1)}%'},
            {'label': '人设契合', 'score': fit, 'max': 22, 'note': f'命中：{"、".join(hits)}' if hits else '同赛道对标'},
            {'label': '首发时效', 'score': fresh, 'max': 13, 'note': '越新越适合抢跟拍'},
        ],
    }


def score_comment_cluster(cluster, total_valid=0, persona=None):
    """Score a mined comment pain-point cluster for standalone topic viral probability."""
    terms = extract_persona_terms(persona)
    cnt = max(1, int(cluster.get('count') or 1))
    top_likes = max(0, int(cluster.get('max_likes') or 0))
    kind = str(cluster.get('kind') or 'question')
    label = str(cluster.get('title') or cluster.get('label') or '')

    share = cnt / max(1, int(total_valid or cnt))
    density = min(32, max(12, int(round(share * 140)) + min(12, cnt * 2)))
    resonance = min(26, max(8, int(round(math.log10(max(top_likes, 10)) * 7.5))))
    gap_bonus = 18 if kind in ('question', 'critique') else 13
    fit, hits, _ = _match_persona_fit(label + ' ' + str(cluster.get('sample_text') or ''), terms, max_score=19, base_if_empty=12)

    prob = _clamp_prob(density + resonance + gap_bonus + fit, low=24, high=95)
    formula = f'爆款概率 {prob}% = 痛点密集度 {density} + 高赞共鸣 {resonance} + 需求/争议空档 {gap_bonus} + 契合 {fit}'
    return {
        'viral_prob': prob,
        'viral_level': _level(prob),
        'viral_formula': formula,
        'viral_factors': [
            {'label': '痛点密集度', 'score': density, 'max': 32, 'note': f'{cnt} 条同类声音（约占 {round(share * 100, 1)}%）'},
            {'label': '高赞共鸣度', 'score': resonance, 'max': 26, 'note': f'代表评论最高 {top_likes:,} 赞'},
            {'label': '空档刚需性', 'score': gap_bonus, 'max': 18, 'note': '提问与吐槽代表原片未讲透的空档'},
            {'label': '人设契合', 'score': fit, 'max': 19, 'note': f'命中：{"、".join(hits)}' if hits else '适合本账号解答'},
        ],
    }


def score_topic_suggestion(text, base_prob=66, persona=None, source_label='AI提炼'):
    """Score a topic idea based on upstream signal baseline + persona alignment."""
    terms = extract_persona_terms(persona)
    fit, hits, hit_taboo = _match_persona_fit(text, terms, max_score=22, base_if_empty=10)
    delta = (fit - 10) // 2 + (4 if SIGNAL_WORDS_RE.search(str(text or '')) else 0) - (16 if hit_taboo else 0)
    prob = _clamp_prob(int(base_prob or 66) + delta, low=25, high=93)
    formula = f'爆款概率 {prob}% = 上游基准 {int(base_prob or 66)} + 人设匹配调整 {delta:+d}（{source_label}）'
    if hits:
        formula += f'｜命中 {"、".join(hits)}'
    return {
        'viral_prob': prob,
        'viral_level': _level(prob),
        'viral_formula': formula,
    }
