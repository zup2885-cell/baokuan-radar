"""Observed creator and cross-creator statistics for Studio Research."""
from collections import Counter, defaultdict
from datetime import datetime
import math
import re
from statistics import mean, median

import creator_feed
import radar
import today_recommendations
import track_hot

TITLE_PATTERNS = ('疑问设问', '数字量化', '对比抉择', '痛点避坑', '常规/纯标签')
DURATION_BUCKETS = ('<60秒', '1–3分钟', '3–8分钟', '8分钟+', '未知')
HOUR_BUCKETS = ('早06-11', '午11-14', '下午14-18', '晚18-23', '深夜23-06')
WEEKDAYS = tuple('周' + day for day in '一二三四五六日')
NUMBER_PATTERN = r'\d|[一二三四五六七八九十百]+(?:个|种|条|步|款|招|分钟)'
QUESTION_PATTERN = r'[？?]|怎么|如何|为什么|吗(?:\s|$)|是否|值不值|要不要'
COMPARE_PATTERN = r'对比|区别|怎么选|哪个好|选哪个|还是|\bvs\b'
PITFALL_PATTERN = r'避坑|踩坑|缺点|误区|别买|不要买|别再|后悔'
VIDEO_FIELDS = (
    'id','title','author','pub','dur','play','like','cmt','fav','shares','finish_rate','sample_count','hook',
    'report','car_comments','comment_insights','transcript','idea_checks','url','source_note',
)


def _integer(value):
    return value if type(value) is int and value >= 0 else None


def _average(values, digits=1):
    known = [value for value in values if value is not None]
    return round(mean(known), digits) if known else None


def _percentage(current, previous):
    return round((current - previous) * 100 / previous, 1) if current is not None and previous else None


def _title_details(title):
    plain = re.sub(r'#[^#\s]+#?', '', title).strip()
    return dict(length=len(plain), question=bool(re.search(QUESTION_PATTERN, plain)),
                number=bool(re.search(NUMBER_PATTERN, plain)), tag_only=bool(title.strip() and not plain))


def _title_pattern(title, details):
    if re.search(COMPARE_PATTERN, title, re.I):
        return TITLE_PATTERNS[2]
    if re.search(PITFALL_PATTERN, title):
        return TITLE_PATTERNS[3]
    if details['question']:
        return TITLE_PATTERNS[0]
    if details['number']:
        return TITLE_PATTERNS[1]
    return TITLE_PATTERNS[4]


def _category(title, auto):
    if auto:
        rules = (
            ('选车建议', r'怎么选|值得买|买哪|预算|选车|购车'),
            ('实车试驾', r'试驾|驾驶体验|实车实测'),
            ('用车知识', r'保养|停车|用车|油耗|充电'),
            ('车型介绍', r'上市|亮相|发布|新车|实拍|配置'),
            ('观点讨论', QUESTION_PATTERN),
        )
    else:
        rules = (
            ('测评对比', COMPARE_PATTERN + r'|测评|实测|评测'),
            ('干货教程', PITFALL_PATTERN + r'|教程|步骤|指南|如何|怎么做|安装|入门'),
            ('行业热点', r'发布|更新|行业|新规|上线'),
            ('案例拆解', r'案例|拆解'),
            ('故事复盘', r'复盘|故事|经历'),
            ('观点讨论', QUESTION_PATTERN),
        )
    return next((label for label, pattern in rules if re.search(pattern, title, re.I)), '其他')


def _duration_bucket(duration):
    if duration is None:
        return DURATION_BUCKETS[-1]
    return DURATION_BUCKETS[sum(duration >= boundary for boundary in (60, 180, 480))]


def _hour_bucket(hour):
    if not 6 <= hour < 23:
        return HOUR_BUCKETS[-1]
    return HOUR_BUCKETS[sum(hour >= boundary for boundary in (11, 14, 18))]


def _video(raw, epoch, auto):
    item = {key: raw.get(key) for key in VIDEO_FIELDS}
    item['title'] = item['title'] or ''
    item['like'] = _integer(item['like'])
    item['cmt'] = _integer(item['cmt'])
    item['dur'] = today_recommendations.number(item['dur']) or None
    item['sample_count'] = item['sample_count'] or 0
    if epoch:
        try:
            clock = datetime.fromtimestamp(epoch, radar.CST)
        except (OverflowError, ValueError, OSError):
            clock, epoch = None, None
    else:
        clock = None
    if clock and not item['pub']:
        item['pub'] = clock.isoformat(timespec='seconds')
    details = _title_details(item['title'])
    inferred = _category(item['title'], auto)
    item.update(published_epoch=epoch, ratio=None,
                category=raw.get('category') or inferred, inferred_category=inferred,
                category_source='manual' if raw.get('category') else 'auto',
                title_pattern=_title_pattern(item['title'], details), title_details=details,
                has_transcript=bool(item['transcript']), has_report=bool(item['report']),
                duration_bucket=_duration_bucket(item['dur']))
    return item, clock


def _group_stats(items, field, order=()):
    groups = defaultdict(list)
    for item in items:
        groups[item[field]].append(item)
    return [dict(name=key, **{field:key}, count=len(groups[key]),
                 avg_likes=_average(v['like'] for v in groups[key]),
                 avg_ratio=_average((v['ratio'] for v in groups[key]), 2))
            for key in (order or sorted(groups))]


def _performance(item):
    return (item['ratio'] or 0, item['like'] or 0)


def _category_stats(items):
    stats = _group_stats(items, 'category')
    for group in stats:
        videos = [v for v in items if v['category'] == group['category']]
        group.update(max_ratio=max((v['ratio'] for v in videos if v['ratio'] is not None), default=None),
                     best_title=max((v for v in videos if v['like'] is not None), key=_performance,
                                    default={}).get('title', ''))
    return sorted(stats, key=lambda group: (-group['count'], group['category']))


def _timing(items, clocks):
    timed = [dict(v, hour_bucket=_hour_bucket(clocks[v['id']].hour),
                  weekday=WEEKDAYS[clocks[v['id']].weekday()]) for v in items if clocks.get(v['id'])]
    return dict(by_hour_bucket=_group_stats(timed, 'hour_bucket', HOUR_BUCKETS),
                by_weekday=_group_stats(timed, 'weekday', WEEKDAYS))


def _topics(items, clocks):
    timed = [dict(v, month=clocks[v['id']].strftime('%Y-%m')) for v in items if clocks.get(v['id'])]
    groups = _group_stats(timed, 'month')
    for group in groups:
        titles = [v['title'] for v in timed if v['month'] == group['month']]
        terms = Counter()
        for title in titles:
            matches = re.findall(r'#[^#\s]+|[A-Za-z][A-Za-z0-9.+-]{1,19}|[\u3400-\u9fff]{2,8}', title)
            terms.update({term.lstrip('#').casefold() for term in matches})
        group['top_keywords'] = [term for term, _ in sorted(terms.items(), key=lambda p: (-p[1],p[0]))[:5]]
    return groups


def _period(items, baseline):
    if not items:
        return None
    current = items[0]
    previous = items[1] if len(items) >= 2 else {}
    delta = round(current['dur'] - previous['dur'], 1) if current['dur'] is not None and previous.get('dur') is not None else None
    return dict(video_id=current['id'], prev_video=previous or None, median_likes=baseline,
                curr_title=current['title'], curr_likes=current['like'], curr_comments=current['cmt'],
                prev_likes=previous.get('like'), prev_comments=previous.get('cmt'),
                likes_diff_pct=_percentage(current['like'], previous.get('like')),
                comments_diff_pct=_percentage(current['cmt'], previous.get('cmt')),
                likes_vs_median_pct=_percentage(current['like'], baseline),
                duration_diff_s=delta, prev_title=previous.get('title',''),
                prev_hook=previous.get('hook',''), curr_hook=current.get('hook',''))


def _high_low(items):
    ranked = sorted((item for item in items if item['like'] is not None), key=_performance, reverse=True)
    if len(ranked) < 2:
        return None
    high, low = ranked[0], ranked[-1]
    duration = round(high['dur'] - low['dur'], 1) if high['dur'] is not None and low['dur'] is not None else None
    ratios = {}
    for field in ('play','like','cmt','fav','shares','finish_rate'):
        top = today_recommendations.number(high[field])
        bottom = today_recommendations.number(low[field])
        ratios[field] = round(top / bottom, 2) if top is not None and bottom else None
    bullets = [f"样本点赞分别为 {high['like']} 和 {low['like']}。",
               f"去掉话题标签后的标题分别为 {high['title_details']['length']} 字和 {low['title_details']['length']} 字。"]
    if duration is not None:
        bullets.append(f"两条作品的时长相差 {abs(duration):g} 秒。")
    return dict(high=high, low=low, like_ratio=ratios['like'], metric_ratios=ratios,
                high_ratio=high['ratio'], low_ratio=low['ratio'],
                title_compare=dict(high=high['title_details'], low=low['title_details']),
                duration_diff_s=duration, high_hook=high['hook'], low_hook=low['hook'], differences=bullets)


def _audience(items, originals):
    seen = set()
    quotes = []
    for item in items:
        for comment in originals[item['id']].get('comments') or []:
            if not isinstance(comment, dict):
                continue
            ident, value = comment.get('id'), comment.get('text')
            key = item['id'], str(ident)
            if ident is None or key in seen or not isinstance(value, str) or not value.strip():
                continue
            seen.add(key)
            quotes.append(dict(id=str(ident), video_id=item['id'], text=value, likes=_integer(comment.get('likes'))))
    signals = today_recommendations.comment_signals(q['text'] for q in quotes)
    return dict(total_samples=len(quotes), intent_breakdown=signals['intent_breakdown'],
                top_facets=signals['facet_counts'][:10],
                top_quotes=sorted(quotes, key=lambda q: q['likes'] if q['likes'] is not None else -1, reverse=True)[:8])


def _frequency(items):
    epochs = [v['published_epoch'] for v in items if v['published_epoch']]
    if len(epochs) < 2:
        return None, None
    span = (max(epochs) - min(epochs)) / 86400
    return round(len(epochs) / max(1, span/7), 1), round(span / (len(epochs)-1), 1)


def _account(db, account, items, selected):
    likes = [v['like'] for v in items if v['like'] is not None]
    baseline = median(likes) if len(likes) >= 3 else None
    threshold = round(baseline * 2, 1) if baseline is not None else None
    for item in items:
        item['ratio'] = round(item['like'] / baseline, 2) if baseline and item['like'] is not None else None
    viral = sum(value > 0 and value >= threshold for value in likes) if threshold is not None else 0
    high = sum(value > 0 and value >= baseline * 1.5 for value in likes) if baseline is not None else 0
    fans = _integer(account.get('followers'))
    if fans is None:
        fans = db.execute('''select max(v.followers) from monitored_videos m join videos v on v.aweme_id=m.video_id
            where m.creator_id=? and v.followers>0 and typeof(v.followers)='integer' ''', (account['id'],)).fetchone()[0]
    freq, gap = _frequency(items)
    return dict(account, fans=fans, signature=account.get('signature') or '',
                median_likes=baseline, avg_likes=_average(likes), viral_threshold=threshold,
                viral_count=viral, viral_rate=round(viral * 100 / len(likes), 1) if baseline is not None else None,
                high_count=high, weekly_freq=freq, avg_gap_days=gap, works_in_range=len(selected), creator_videos=items)


def _likelihood(items, high):
    ranked = sorted((v for v in items if v['ratio'] is not None), key=_performance, reverse=high)
    hits = [v for v in ranked if v['ratio'] >= 1.5] if high else [v for v in ranked if v['ratio'] <= 0.7]
    picked = hits[:8]
    details = [v['title_details'] for v in picked]
    categories = Counter(v['category'] for v in picked)
    durations = Counter(v['duration_bucket'] for v in picked if v['dur'] is not None)
    traits = dict(avg_title_len=_average(d['length'] for d in details))
    if high:
        traits.update(question_ratio_pct=round(100 * sum(d['question'] for d in details) / len(details), 1) if details else None,
                      top_duration_bucket=durations.most_common(1)[0][0] if durations else None,
                      top_categories=[label for label, _ in categories.most_common(3)])
    else:
        traits.update(tag_only_count=sum(d['tag_only'] for d in details),
                      short_or_sparse_traits=dict(short_title_count=sum(d['length'] <= 10 for d in details),
                                                  under_60s_count=sum(v['duration_bucket'] == '<60秒' for v in picked)),
                      disclaimer='这是样本内表现与形式的观察，单凭这些数据无法判断低表现的原因。')
    return dict(videos=picked, **traits)


def build(db, pid, creators, videos, range_days='0'):
    import studio_api

    if str(range_days) not in ('0','7','30','60'):
        raise ValueError('请选择全部、近 7 天、近 30 天或近 60 天')
    days = int(range_days)
    auto = track_hot.is_auto_profile(db, pid)
    originals = {v['id']: v for v in videos}
    clocks, by_creator = {}, defaultdict(list)
    for tracked in creator_feed.tracked_rows(db, pid):
        vid = tracked['video_id']
        if vid not in originals:
            originals[vid] = studio_api.video(db, pid, vid)
        item, clocks[vid] = _video(originals[vid], tracked['published_epoch'], auto)
        by_creator[tracked['creator_id']].append(item)
    now = radar.now().timestamp()
    accounts, reports, selected, frequency, growth = [], {}, [], [], []
    enabled = 0
    viral_count = 0
    for creator in creators:
        cid = creator['id']
        items = by_creator[cid]
        in_range = [v for v in items if not days or v['published_epoch'] and 0 <= now-v['published_epoch'] <= days*86400]
        account = _account(db, creator, items, in_range)
        baseline, fans = account['median_likes'], account['fans']
        accounts.append(account)
        reports[cid] = dict(period_compare=_period(items, baseline),
                            top_videos=sorted((v for v in items if v['like'] is not None), key=_performance, reverse=True)[:10],
                            audience_portrait=_audience(items, originals), category_stats=_category_stats(items),
                            high_low_pair=_high_low(items), rhythm_trends=dict(by_month=_topics(items, clocks), **_timing(items, clocks)))
        if not creator['enabled']:
            continue
        enabled += 1
        selected.extend(in_range)
        threshold = account['viral_threshold']
        if threshold is not None:
            viral_count += sum(bool(v['like']) and v['like'] >= threshold for v in in_range)
        freq, gap = _frequency(in_range)
        frequency.append(dict(id=cid, name=creator['name'], works=len(in_range), weekly_freq=freq,
                              avg_gap_days=gap, latest_pub=next((v['pub'] for v in in_range if v['published_epoch']), '')))
        growth.append(dict(id=cid, name=creator['name'], fans=fans, median_likes=baseline,
                           like_fan_ratio_pct=round(baseline * 100 / fans, 2) if baseline is not None and fans else None,
                           viral_rate=account['viral_rate'], position=creator.get('position',''), works=len(in_range)))
    counts = [v['like'] for v in selected if v['like'] is not None]
    patterns = _group_stats(selected, 'title_pattern', TITLE_PATTERNS)
    for group in patterns:
        group['examples'] = [v['title'] for v in selected if v['title_pattern']==group['title_pattern']][:3]
    summary = dict(overview=dict(creator_count=enabled, video_count=len(selected), range_days=days,
                                 comment_count=sum(v['sample_count'] for v in selected),
                                 overall_median_likes=median(counts) if counts else None,
                                 viral_count=viral_count),
                   likely_hit=_likelihood(selected, True), likely_flop=_likelihood(selected, False),
                   all_categories=_category_stats(selected), title_patterns=patterns,
                   duration_buckets=_group_stats(selected, 'duration_bucket', DURATION_BUCKETS),
                   topic_trends=_topics(selected, clocks), update_frequency=frequency,
                   publish_timing=_timing(selected, clocks), account_growth=growth)
    return dict(accounts=accounts, creator_reports=reports, summary_analytics=summary)
