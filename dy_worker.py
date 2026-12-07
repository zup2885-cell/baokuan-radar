"""小号专用的抖音只读进程（改编自抖音创作台 research_dy_worker.py）。

只做三件事：扫码登录、在固定浏览器资料里打开搜索页读取结果、打开可见窗口让本人过验证。
不点赞、不评论、不关注，不读取其他浏览器的 Cookie。由 dy-cli 的独立 Python 运行。
"""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import sys
from urllib.parse import parse_qs, urlsplit

sys.dont_write_bytecode=True


class ReadFailure(Exception):
    def __init__(self, code):self.code=code


DOUYIN_DOMAINS=('douyin.com','www.douyin.com','creator.douyin.com')
def is_douyin_host(host):
    h=(host or '').lower().lstrip('.')
    return h=='douyin.com' or h.endswith('.douyin.com')
SEARCH_FEEDS=('/aweme/v1/web/search/item/','/aweme/v1/web/general/search/single/')
CAPTCHA='#captcha_container, .captcha_verify_container, .vc-captcha-verify'
BROWSER_APP='Google Chrome for Testing'


async def is_captcha(page):
    try:
        if await page.locator(CAPTCHA).count():
            return True
    except Exception:
        pass
    try:
        title = await page.title()
    except Exception:
        title = ''
    return any(tok in title for tok in ('验证码', '安全验证', '验证中间页'))


def isolate(root):
    from dy_cli.utils import config
    root.mkdir(parents=True,exist_ok=True,mode=0o700)
    os.chmod(root,0o700)
    config.CONFIG_DIR=str(root)
    config.CONFIG_FILE=str(root/'config.json')
    config.COOKIES_DIR=str(root/'cookies')
    config.DEFAULT_CONFIG['api']['cookie_file']=str(root/'cookies/default.json')
    return root/'cookies/default.json'


def counter(value):
    if isinstance(value,bool) or not isinstance(value,int) or not 0<=value<=9007199254740991:return None
    return value


def public_item(row):
    if not isinstance(row,dict):return None
    ident=str(row.get('aweme_id') or '')
    if not re.fullmatch(r'\d{10,24}',ident):return None
    stat=row.get('statistics') if isinstance(row.get('statistics'),dict) else {}
    author=row.get('author') if isinstance(row.get('author'),dict) else {}
    video=row.get('video') if isinstance(row.get('video'),dict) else {}
    def first_https(node):
        urls=node.get('url_list') or [] if isinstance(node,dict) else []
        if not isinstance(urls,list):return ''
        return next((u for u in urls if isinstance(u,str) and u.startswith('https://')),'')
    published=row.get('create_time')
    try:published=datetime.fromtimestamp(published,timezone.utc).isoformat() if type(published) is int and published>0 else ''
    except (ValueError,OverflowError,OSError):published=''
    duration=video.get('duration')
    return {'aweme_type':row.get('aweme_type'),'aweme_id':ident,'url':'https://www.douyin.com/video/'+ident,
            'desc':str(row.get('desc') or '')[:5000],
            'author':str(author.get('nickname') or '')[:150],
            'author_sec_uid':str(author.get('sec_uid') or author.get('sec_user_id') or author.get('secUid') or '')[:220],
            'followers':counter(author.get('follower_count')),
            'cover':first_https(video.get('cover') or video.get('origin_cover')),
            'play_url':first_https(video.get('play_addr')),
            'duration':duration/1000 if type(duration) is int and duration>0 else None,
            'published_at':published,
            'likes':counter(stat.get('digg_count')),'comments':counter(stat.get('comment_count')),
            'favorites':counter(stat.get('collect_count')),'shares':counter(stat.get('share_count')),
            # A zero in Douyin's public response is frequently a placeholder, not a verified play count.
            'views':counter(stat.get('play_count')) or None,
            'published_epoch':row.get('create_time') if type(row.get('create_time')) is int else None}


def creator_profile(user,uid,query_uid=''):
    """Only use profile data that belongs to the creator whose page we opened."""
    if not isinstance(user,dict) or not uid:return None
    actual=str(user.get('sec_uid') or user.get('sec_user_id') or user.get('secUid') or '')
    if actual and actual!=uid or not actual and query_uid!=uid:return None
    name=user.get('nickname') or user.get('nick_name') or ''
    if not isinstance(name,str):name=''
    avatar=''
    for key in ('avatar_thumb','avatar_medium','avatar_larger'):
        item=user.get(key)
        urls=item.get('url_list') if isinstance(item,dict) else None
        if isinstance(urls,list):
            avatar=next((x for x in urls if isinstance(x,str) and x.startswith('https://') and len(x)<=4096),'')
        if avatar:break
    followers = counter(user.get('follower_count'))
    if followers is None:
        followers = counter(user.get('mplatform_followers_count'))
    signature = str(user.get('signature') or '').strip()[:300]
    if not name.strip() and not avatar and followers is None and not signature:return None
    return {'name':name.strip()[:150],'avatar_url':avatar,'followers':followers,'signature':signature}


def feed_failure(body):
    if not isinstance(body,dict):return 'UPSTREAM_BROKEN'
    nil=body.get('search_nil_info') or {}
    if isinstance(nil,dict) and nil.get('search_nil_type')=='verify_check':return 'PLATFORM_BLOCKED'
    if body.get('verify_check') or body.get('verify_info'):return 'PLATFORM_BLOCKED'
    if body.get('status_code')==429:return 'RATE_LIMITED'
    if body.get('status_code') in (8,1105,1109,2483) or '登录' in str(body.get('status_msg') or ''):return 'NEED_LOGIN'
    if body.get('status_code') not in (None,0):return 'UPSTREAM_BROKEN'
    return None


def record_failure(state,code):
    # 已观察到的验证/限流不能被随后普通错误覆盖。
    if state['code']=='RATE_LIMITED':return
    if state['code'] in ('PLATFORM_BLOCKED','NEED_LOGIN') and code not in ('PLATFORM_BLOCKED','NEED_LOGIN','RATE_LIMITED'):return
    state['code']=code


def douyin_cookies(cookies):return [c for c in cookies if isinstance(c,dict) and is_douyin_host(c.get('domain',''))]


def save_cookies(cookie_file,cookies):
    keep=douyin_cookies(cookies)
    if keep:
        cookie_file.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
        cookie_file.write_text(json.dumps({'cookies':keep,'origins':[]}));os.chmod(cookie_file,0o600)
    return keep


async def open_profile(pw,root,cookie_file,headless):
    """小号固定用一个浏览器资料，让抖音每次看到的是同一台设备。"""
    profile=root/'browser-profile'
    profile.mkdir(mode=0o700,exist_ok=True);os.chmod(profile,0o700)
    global BROWSER_APP
    channel='chromium'
    if not Path(pw.chromium.executable_path).is_file():
        if not Path('/Applications/Google Chrome.app/Contents/MacOS/Google Chrome').is_file():
            raise ReadFailure('NEED_SETUP')
        channel='chrome';BROWSER_APP='Google Chrome'
    context=await pw.chromium.launch_persistent_context(str(profile),channel=channel,headless=headless,
                                                        locale='zh-CN',timezone_id='Asia/Shanghai',viewport={'width':1280,'height':860})
    if cookie_file.is_file():
        await context.add_cookies(douyin_cookies(json.loads(cookie_file.read_text()).get('cookies',[])))
    return context


def search_url(query,days,sort_type=1):
    from urllib.parse import quote
    # sort_type=1 是「最多点赞」，publish_time 是发布时间筛选（1/7/182 天）。
    return 'https://www.douyin.com/search/'+quote(query,safe='')+'?type=video&sort_type='+str(sort_type)+'&publish_time='+str(days)


def browser_search(root,cookie_file,query,limit,days,wait=35,sort_type=1):
    """打开抖音自己的视频搜索页，读取页面本身请求回来的结果；只滚动，不点击。"""
    import asyncio
    from playwright.async_api import async_playwright
    async def go():
        rows,seen,state=[],set(),{'code':None,'received':False}
        async with async_playwright() as pw:
            context=await open_profile(pw,root,cookie_file,headless=True)
            try:
                page=context.pages[0] if context.pages else await context.new_page()
                async def on_response(response):
                    if not any(f in response.url.split('?')[0] for f in SEARCH_FEEDS):return
                    if response.status==429:record_failure(state,'RATE_LIMITED');return
                    if response.status>=400:record_failure(state,'UPSTREAM_BROKEN');return
                    try:body=await response.json()
                    except Exception:
                        if await is_captcha(page):record_failure(state,'PLATFORM_BLOCKED')
                        else:record_failure(state,'UPSTREAM_BROKEN')
                        return
                    code=feed_failure(body)
                    if code:record_failure(state,code);return
                    data=body.get('data')
                    if not isinstance(data,list):record_failure(state,'UPSTREAM_BROKEN');return
                    state['received']=True
                    for r in data:
                        row=(r.get('aweme_info') or r) if isinstance(r,dict) else None
                        item=public_item(row)
                        if item and item['aweme_id'] not in seen:seen.add(item['aweme_id']);rows.append(row)
                page.on('response',on_response)
                await page.goto(search_url(query,days,sort_type),wait_until='domcontentloaded',timeout=30000)
                loop=asyncio.get_running_loop();deadline=loop.time()+wait;scrolls=0
                while loop.time()<deadline and not state['code'] and len(rows)<limit:
                    await page.wait_for_timeout(2500)
                    if await is_captcha(page):
                        record_failure(state,'PLATFORM_BLOCKED');break
                    if rows and scrolls<4:
                        await page.mouse.wheel(0,1400);scrolls+=1
                if await is_captcha(page):record_failure(state,'PLATFORM_BLOCKED')
                if not state['received'] and not state['code']:state['code']='TIMEOUT'
                save_cookies(cookie_file,await context.cookies())
            finally:
                await context.close()
        return rows,state['code']
    return asyncio.run(go())


def browser_detail(root,cookie_file,ident):
    """Read the detail response requested by the public video page itself."""
    import asyncio
    from playwright.async_api import async_playwright
    async def go():
        rows=[];state={'code':None}
        async with async_playwright() as pw:
            context=await open_profile(pw,root,cookie_file,headless=True)
            try:
                page=context.pages[0] if context.pages else await context.new_page()
                async def on_response(response):
                    if '/aweme/v1/web/aweme/detail/' not in response.url.split('?')[0]:return
                    if response.status==429:record_failure(state,'RATE_LIMITED');return
                    try:body=await response.json()
                    except Exception:return
                    code=feed_failure(body)
                    if code:record_failure(state,code);return
                    row=body.get('aweme_detail')
                    item=public_item(row)
                    if item and item['aweme_id']==ident:rows.append(row)
                page.on('response',on_response)
                await page.goto('https://www.douyin.com/video/'+ident,wait_until='domcontentloaded',timeout=30000)
                for _ in range(12):
                    if rows or state['code']:break
                    if await is_captcha(page):record_failure(state,'PLATFORM_BLOCKED');break
                    await page.wait_for_timeout(1500)
                save_cookies(cookie_file,await context.cookies())
            finally:await context.close()
        return rows,state['code']
    return asyncio.run(go())


def clean_comments(body, ident):
    """Keep only bounded comment text and counts, with no user identity fields."""
    if not isinstance(body,dict) or feed_failure(body):return None
    raw=body.get('comments')
    if not isinstance(raw,list):return None
    result=[]
    for row in raw:
        if not isinstance(row,dict):continue
        # Some responses also identify the work on each comment. Reject mismatches.
        owner=str(row.get('aweme_id') or ident)
        if owner!=ident:continue
        cid=str(row.get('cid') or '')
        value=row.get('text')
        if not re.fullmatch(r'\d{5,30}',cid) or not isinstance(value,str) or not value.strip():continue
        result.append({'id':cid,'text':value.strip()[:1000],
                       'likes':counter(row.get('digg_count')),
                       'replies':counter(row.get('reply_comment_total'))})
    return result


def browser_evidence(root,cookie_file,ident):
    """Observe only responses caused by opening the normal public video page."""
    import asyncio
    from playwright.async_api import async_playwright
    async def go():
        rows=[];comments=[];seen=set();pending=set()
        state={'code':None,'comments_received':False}
        async with async_playwright() as pw:
            context=await open_profile(pw,root,cookie_file,headless=True)
            try:
                page=context.pages[0] if context.pages else await context.new_page()
                async def capture(response):
                    parsed=urlsplit(response.url)
                    if parsed.scheme!='https' or not is_douyin_host(parsed.hostname):return
                    is_detail=parsed.path=='/aweme/v1/web/aweme/detail/'
                    is_comment=parsed.path=='/aweme/v1/web/comment/list/'
                    if not (is_detail or is_comment):return
                    if is_comment and parse_qs(parsed.query).get('aweme_id',[''])[0]!=ident:return
                    if response.status==429:record_failure(state,'RATE_LIMITED');return
                    if response.status>=400:return
                    try:body=await response.json()
                    except Exception:return
                    code=feed_failure(body)
                    if code:
                        if code in ('NEED_LOGIN','PLATFORM_BLOCKED','RATE_LIMITED'):record_failure(state,code)
                        return
                    if is_detail:
                        row=body.get('aweme_detail');item=public_item(row)
                        if item and item['aweme_id']==ident:rows.append(row)
                    else:
                        found=clean_comments(body,ident)
                        if found is None:return
                        state['comments_received']=True
                        for c in found:
                            if c['id'] not in seen and len(comments)<50:
                                seen.add(c['id']);comments.append(c)
                def on_response(response):
                    task=asyncio.create_task(capture(response));pending.add(task);task.add_done_callback(pending.discard)
                page.on('response',on_response)
                await page.goto('https://www.douyin.com/video/'+ident,wait_until='domcontentloaded',timeout=30000)
                for n in range(12):
                    if state['code']:break
                    if await is_captcha(page):record_failure(state,'PLATFORM_BLOCKED');break
                    await page.wait_for_timeout(1500)
                    if n in (2,4) and (not state['comments_received'] or len(comments)<20):
                        try:
                            await page.evaluate("() => { const el = document.querySelector('[data-e2e=\"comment-list\"]'); if (el) el.scrollTop += 1200; else window.scrollBy(0, 600); }")
                        except Exception:
                            pass
                    if (rows or n>=4) and state['comments_received'] and len(comments)>=20:break
                if pending:await asyncio.gather(*pending,return_exceptions=True)
                save_cookies(cookie_file,await context.cookies())
            finally:await context.close()
        return rows,comments,state
    return asyncio.run(go())


def browser_creator(root,cookie_file,url,since_epoch):
    """Read a creator's recent public work-list responses through the isolated browser.

    The detector is from douyin-ingest (Apache-2.0). No captured headers or
    cookies are returned, and pagination is left to the platform's own page.
    """
    import asyncio
    vendor=Path(__file__).resolve().parent/'vendor'/'douyin-ingest'
    sys.path[:0]=[str(vendor),str(vendor/'deps')]
    from project.detector import detect_pagination, response_matches_user
    from project.utils import get_by_path
    from playwright.async_api import async_playwright

    def uid_from(value):
        parsed=urlsplit(value)
        host=(parsed.hostname or '').lower()
        if host not in ('douyin.com','www.douyin.com','m.douyin.com','iesdouyin.com','www.iesdouyin.com'):return ''
        match=re.match(r'^/(?:share/)?user/(MS4wLjAB[A-Za-z0-9_-]{5,200})(?:/|$)',parsed.path)
        if match:return match.group(1)
        sec=(parse_qs(parsed.query).get('sec_uid') or [''])[0]
        return sec if re.fullmatch(r'MS4wLjAB[A-Za-z0-9_-]{5,200}',sec) else ''

    async def go():
        rows,seen,pending=[],set(),[]
        state={'code':None,'received':False,'complete':False,'old':0,'uid':uid_from(url),'profile':None}
        async with async_playwright() as pw:
            context=await open_profile(pw,root,cookie_file,headless=True)
            try:
                page=context.pages[0] if context.pages else await context.new_page()
                def consume(body,query,path):
                    uid=state['uid'] or uid_from(page.url)
                    if not uid:
                        if len(pending)<30:pending.append((body,query,path))
                        return
                    state['uid']=uid
                    if path=='/aweme/v1/web/user/profile/other/':
                        nested=body.get('data') if isinstance(body.get('data'),dict) else {}
                        user=body.get('user') or nested.get('user') or body.get('user_info')
                        profile=creator_profile(user,uid,query.get('sec_user_id',[''])[0])
                        if profile:state['profile']=profile
                    pagination=detect_pagination(body,query)
                    if not pagination or not response_matches_user(body,query,pagination,uid):return
                    try:
                        items=get_by_path(body,pagination.list_path)
                        more=get_by_path(body,pagination.has_more_path) if pagination.has_more_path else None
                    except (KeyError,IndexError,TypeError):return
                    if not isinstance(items,list):return
                    state['received']=True
                    for row in items:
                        item=public_item(row)
                        if not item or item['aweme_id'] in seen:continue
                        if not state['profile']:
                            profile=creator_profile(row.get('author') if isinstance(row,dict) else None,uid)
                            if profile:state['profile']=profile
                        seen.add(item['aweme_id']);rows.append(row)
                        ts=item['published_epoch']
                        if ts and ts<since_epoch and not (row.get('is_top') or row.get('is_pinned')):
                            state['old']+=1
                    # Enough older, non-pinned posts gives a practical boundary;
                    # an interrupted/short page remains explicitly incomplete.
                    if more in (False,0,'0') or state['old']>=8:state['complete']=True
                async def on_response(response):
                    parsed=urlsplit(response.url)
                    if not parsed.hostname or not (parsed.hostname=='douyin.com' or parsed.hostname.endswith('.douyin.com')):return
                    if '/aweme/' not in parsed.path:return
                    if response.status==429:record_failure(state,'RATE_LIMITED');return
                    if response.status>=400:return
                    try:body=await response.json()
                    except Exception:return
                    if not isinstance(body,dict):return
                    code=feed_failure(body)
                    if code in ('PLATFORM_BLOCKED','NEED_LOGIN','RATE_LIMITED'):
                        record_failure(state,code);return
                    consume(body,parse_qs(parsed.query,keep_blank_values=True),parsed.path)
                page.on('response',on_response)
                try:await page.goto(url,wait_until='domcontentloaded',timeout=45000)
                except Exception:
                    # A page may have delivered profile responses before navigation timed out.
                    if not (state['uid'] or uid_from(page.url)):raise
                state['uid']=state['uid'] or uid_from(page.url)
                if not state['uid']:raise ReadFailure('BAD_CREATOR')
                for body,query,path in pending:consume(body,query,path)
                pending.clear()
                cur_host=(urlsplit(page.url).hostname or '').lower()
                canonical_url='https://www.douyin.com/user/'+state['uid']
                if cur_host!='www.douyin.com' or ('/user/'+state['uid']) not in page.url:
                    try:await page.goto(canonical_url,wait_until='domcontentloaded',timeout=45000)
                    except Exception:
                        if not (state['received'] or uid_from(page.url)):raise
                for body,query,path in pending:consume(body,query,path)
                for step in range(16):
                    await page.wait_for_timeout(1800)
                    if await is_captcha(page):record_failure(state,'PLATFORM_BLOCKED');break
                    if state['code'] or state['complete']:break
                    if step<10 and (state['received'] or step in (1,3,5,7)):await page.mouse.wheel(0,1600)
                if not state['received'] and not state['code']:state['code']='TIMEOUT'
                save_cookies(cookie_file,await context.cookies())
            finally:
                await context.close()
        return rows,state
    return asyncio.run(go())


def challenge_window(root,cookie_file,query,seconds=300):
    """可见窗口打开搜索页，验证由本人完成；不替人点任何东西。"""
    import asyncio
    from playwright.async_api import async_playwright
    async def go():
        latest=None;state={'code':'PLATFORM_BLOCKED'}
        async with async_playwright() as pw:
            context=await open_profile(pw,root,cookie_file,headless=False)
            try:
                page=context.pages[0] if context.pages else await context.new_page()
                async def on_response(response):
                    if not any(f in response.url.split('?')[0] for f in SEARCH_FEEDS):return
                    if response.status==429:record_failure(state,'RATE_LIMITED');return
                    try:body=await response.json()
                    except Exception:return
                    code=feed_failure(body)
                    if code:record_failure(state,code)
                    elif state['code']!='RATE_LIMITED' and response.status==200 and isinstance(body.get('data'),list):state['code']=None
                page.on('response',on_response)
                await page.goto(search_url(query,7),wait_until='domcontentloaded')
                front()
                for _ in range(seconds//2):
                    if page.is_closed():break
                    latest=await context.cookies()
                    if await is_captcha(page):record_failure(state,'PLATFORM_BLOCKED')
                    elif state['code'] is None:break
                    await asyncio.sleep(2)
            except Exception:pass
            finally:
                try:await context.close()
                except Exception:pass
        return latest,state['code']
    return asyncio.run(go())


def front():
    """把扫码窗口切到最前面；从后台服务打开时它常被别的窗口挡住。"""
    import subprocess
    subprocess.run(['osascript','-e',f'tell application "{BROWSER_APP}" to activate'],capture_output=True,timeout=5)


def qr_login(root,cookie_file,seconds=300):
    """在小号固定的浏览器资料里打开抖音首页登录框，本人扫码。

    以出现登录 Cookie（sessionid）为准，不依赖跳转到哪个页面；最多等 5 分钟。
    """
    import asyncio
    from playwright.async_api import async_playwright
    async def go():
        async with async_playwright() as pw:
            context=await open_profile(pw,root,cookie_file,headless=False)
            try:
                page=context.pages[0] if context.pages else await context.new_page()
                await page.goto('https://www.douyin.com/',wait_until='domcontentloaded',timeout=30000)
                front()
                for _ in range(seconds//2):
                    if page.is_closed():return False
                    cookies=await context.cookies()
                    if any(c.get('name') in ('sessionid','sessionid_ss') and c.get('value') for c in cookies):
                        await page.wait_for_timeout(3000)
                        return bool(save_cookies(cookie_file,await context.cookies()))
                    await asyncio.sleep(2)
                return False
            finally:
                try:await context.close()
                except Exception:pass
    return asyncio.run(go())


def run(action,query,limit,root,days):
    cookie_file=isolate(root)
    os.umask(0o077)
    if action=='login':
        ok=bool(qr_login(root,cookie_file))
        return {'ok':ok,'error':None if ok else {'code':'LOGIN_TIMEOUT'}}
    if not cookie_file.is_file():raise ReadFailure('NEED_LOGIN')
    if not query or len(query)>(500 if action=='creator' else 100):raise ReadFailure('BAD_INPUT')
    if action=='challenge':
        cookies,code=challenge_window(root,cookie_file,query)
        keep=save_cookies(cookie_file,cookies) if cookies else []
        if code or not keep:return {'ok':False,'error':{'code':code or 'CHALLENGE_CLOSED'}}
        return {'ok':True}
    if action=='creator':
        parsed=urlsplit(query)
        if parsed.scheme!='https' or parsed.hostname not in ('www.douyin.com','douyin.com','v.douyin.com') or parsed.username or parsed.password:
            raise ReadFailure('BAD_CREATOR')
        rows,state=browser_creator(root,cookie_file,query,days)
        if state['code'] and not (state['code']=='TIMEOUT' and state.get('profile')):raise ReadFailure(state['code'])
        return {'ok':True,'items':[v for r in rows if (v:=public_item(r))],
                'complete':bool(state['complete']),
                'profile':state.get('profile'),
                'resolved_url':'https://www.douyin.com/user/'+state['uid']}
    if action not in ('search','research','detail','evidence') or not 1<=limit<=40 or days not in (1,7,182):raise ReadFailure('BAD_INPUT')
    if action=='evidence':
        if not re.fullmatch(r'\d{10,24}',query):raise ReadFailure('BAD_INPUT')
        rows,comments,state=browser_evidence(root,cookie_file,query)
        items=[v for r in rows if (v:=public_item(r))][:1]
        if state['code'] in ('PLATFORM_BLOCKED','NEED_LOGIN','RATE_LIMITED'):raise ReadFailure(state['code'])
        if not items and not comments:raise ReadFailure('NO_PUBLIC_DATA')
        return {'ok':True,'items':items,'comments':comments,
                'comments_received':state['comments_received']}
    if action=='detail':
        if not re.fullmatch(r'\d{10,24}',query):raise ReadFailure('BAD_INPUT')
        rows,code=browser_detail(root,cookie_file,query)
    elif action=='research':rows,code=browser_search(root,cookie_file,query,limit,days,sort_type=0)
    else:rows,code=browser_search(root,cookie_file,query,limit,days)
    items=[v for r in rows if (v:=public_item(r))][:limit]
    if code in ('PLATFORM_BLOCKED','NEED_LOGIN','RATE_LIMITED') or code and not items:raise ReadFailure(code)
    if not items:raise ReadFailure('NO_PUBLIC_DATA')
    return {'ok':True,'items':items}


if __name__=='__main__':
    try:result=run(sys.argv[1],sys.argv[2],int(sys.argv[3]),Path(sys.argv[4]),int(sys.argv[5]))
    except ReadFailure as error:result={'ok':False,'error':{'code':error.code}}
    except Exception as error:
        # 不输出原始异常：里面可能带有链接参数或请求头。
        result={'ok':False,'error':{'code':'TIMEOUT' if 'Timeout' in type(error).__name__ else 'UPSTREAM_BROKEN'}}
    print(json.dumps(result,ensure_ascii=False))
