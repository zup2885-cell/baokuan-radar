"""One requested public creator page, bounded to five works; human login only.

Uses the installed upstream runtime; does not persist cookies or call its
unbounded get_all_user_aweme_posts method. No media/comments are fetched here.
"""
import json
from pathlib import Path
import re
import sys


def main():
    request = json.loads(Path(sys.argv[1]).read_text())
    if request.get('purpose') != 'noncommercial-learning':
        raise ValueError('Noncommercial learning purpose required')
    uid = request['uid']
    if not re.fullmatch(r'MS4wLj[A-Za-z0-9_-]{10,200}', uid):
        raise ValueError('Invalid Douyin creator ID')
    limit = max(1, min(int(request.get('limit') or 5), 5))
    cursor = request.get('cursor') or {}
    if not isinstance(cursor, dict):
        raise ValueError('Invalid cursor')
    import config
    config.ENABLE_CDP_MODE = False
    config.SAVE_LOGIN_STATE = False
    config.MAX_CONCURRENCY_NUM = 1
    config.ENABLE_IP_PROXY = False
    config.ENABLE_GET_WORDCLOUD = False
    config.DISABLE_SSL_VERIFY = False
    config.ENABLE_GET_COMMENTS = False
    config.ENABLE_GET_MEDIA = False
    from media_platform.douyin.login import DouYinLogin
    from media_platform.douyin.core import DouYinCrawler

    async def wait_for_person(self, move_step=10, slider_level='easy'):
        await self.context_page.wait_for_selector('#captcha-verify-image', state='hidden', timeout=600000)

    async def one_page(self):
        info = (await self.dy_client.get_user_info(uid) or {}).get('user') or {}
        platform_cursor = str(cursor.get('max_cursor') or '')
        offset = max(0, min(int(cursor.get('offset') or 0), 50))
        response = await self.dy_client.get('/aweme/v1/web/aweme/post/', {
            'sec_user_id': uid, 'count': limit, 'max_cursor': platform_cursor,
            'locate_query': 'false', 'publish_video_strategy_type': 2})
        entries = response.get('aweme_list') or []
        selected = entries[offset:offset + limit]
        works = []
        for item in selected:
            stats = item.get('statistics') or {}
            video = item.get('video') or {}
            works.append({'video_id': str(item.get('aweme_id') or ''),
                'title': item.get('desc') or '', 'create_time': item.get('create_time'),
                'cover': ((video.get('cover') or {}).get('url_list') or [''])[0],
                'duration': video.get('duration') / 1000 if isinstance(video.get('duration'), (int, float)) else None,
                # Public responses often use 0 as a hidden play-count placeholder.
                'plays': stats.get('play_count') if isinstance(stats.get('play_count'), (int, float)) and stats['play_count'] > 0 else None,
                'likes': stats.get('digg_count'),
                'comments': stats.get('comment_count'), 'collects': stats.get('collect_count'),
                'shares': stats.get('share_count')})
        if not works or any(not re.fullmatch(r'\d{15,25}', w['video_id']) for w in works):
            raise RuntimeError('No matching public works returned')
        more_in_page = offset + limit < len(entries)
        next_cursor = {'max_cursor': platform_cursor, 'offset': offset + limit} if more_in_page else {
            'max_cursor': str(response.get('max_cursor') or ''), 'offset': 0}
        result = {'uid': uid, 'overview': {'name': info.get('nickname') or '',
            'bio': info.get('signature') or '', 'fans': info.get('follower_count'),
            'likes': info.get('total_favorited'), 'video_count': info.get('aweme_count'),
            'avatar': ((info.get('avatar_thumb') or {}).get('url_list') or [''])[0]},
            'works': works, 'has_more': more_in_page or bool(response.get('has_more')),
            'cursor': next_cursor, 'pages': 1, 'scope': '本次最多5条公开作品，不读评论或媒体；未公开指标保留未知'}
        Path(request['output']).write_text(json.dumps(result, ensure_ascii=False))

    DouYinLogin.check_page_display_slider = wait_for_person
    DouYinCrawler.get_creators_and_videos = one_page
    sys.argv = ['main.py', '--platform', 'dy', '--lt', 'qrcode', '--type', 'creator',
        '--creator_id', uid, '--headless', 'false', '--save_data_option', 'json',
        '--save_data_path', str(Path(request['output']).parent / 'crawler'),
        '--get_comment', 'false', '--get_sub_comment', 'false', '--get_media', 'false',
        '--crawler_max_notes_count', str(limit)]
    import runpy
    runpy.run_path('main.py', run_name='__main__')


if __name__ == '__main__':
    main()
