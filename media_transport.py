"""HTTPS media download with public-address pinning and normal TLS validation.

Some local proxies answer DNS with 198.18/15 fake IPs. Resolve the allowlisted
public hostname through authenticated DoH in that case, then connect ONLY to
the verified public IP while retaining the original hostname for SNI/certs.
No system/proxy settings are modified; private targets remain forbidden.
"""
from contextlib import contextmanager
import http.client
import ipaddress
import json
from pathlib import Path
import socket
import ssl
import time
from urllib.parse import urlsplit, urljoin, urlencode

HOSTS=('douyin.com','douyinvod.com','bytecdn.cn','byteimg.com','ibytedtos.com','snssdk.com','bytedance.com','pstatp.com')
FAKE_NET=ipaddress.ip_network('198.18.0.0/15')
_CACHE={}


def public(value):
    try:return ipaddress.ip_address(value).is_global
    except ValueError:return False


class PinnedHTTPS(http.client.HTTPSConnection):
    def __init__(self,host,address,timeout=30):
        if not public(address):raise ValueError('拒绝连接非公网媒体地址。')
        super().__init__(host,443,timeout=timeout,context=ssl.create_default_context())
        self.address=address

    def connect(self):
        raw=socket.create_connection((self.address,443),self.timeout)
        try:self.sock=self._context.wrap_socket(raw,server_hostname=self.host)
        except Exception:
            raw.close();raise


def doh(host):
    # Cloudflare's authenticated JSON DoH endpoint, bootstrapped at its public
    # anycast IP. Both the resolver and subsequent origin certificates validate.
    connection=PinnedHTTPS('cloudflare-dns.com','1.1.1.1',timeout=15)
    try:
        connection.request('GET','/dns-query?'+urlencode({'name':host,'type':'A'}),headers={'Accept':'application/dns-json'})
        response=connection.getresponse()
        if response.status!=200:raise ValueError('公网域名解析暂时不可用。')
        raw=response.read(65537)
        if len(raw)>65536:raise ValueError('域名解析响应过大。')
        doc=json.loads(raw)
        if doc.get('Status')!=0 or not any(q.get('name','').rstrip('.').lower()==host and q.get('type')==1 for q in doc.get('Question',[])):
            raise ValueError('公网域名解析未通过核对。')
        addresses=[a.get('data') for a in doc.get('Answer',[]) if a.get('type')==1]
        if not addresses or not all(public(a) for a in addresses):
            raise ValueError('域名解析没有返回可信公网地址。')
        return list(dict.fromkeys(addresses))
    finally:connection.close()


def resolve(host):
    cached=_CACHE.get(host)
    if cached and cached[0]>time.monotonic():return cached[1]
    addresses=list(dict.fromkeys(a[4][0] for a in socket.getaddrinfo(host,443,type=socket.SOCK_STREAM)))
    if addresses and all(public(a) for a in addresses):result=addresses
    elif addresses and all(ipaddress.ip_address(a) in FAKE_NET for a in addresses):result=doh(host)
    else:raise ValueError('媒体域名解析到非公网地址，已拒绝读取。')
    _CACHE[host]=(time.monotonic()+60,result)
    return result


def target(url):
    if not isinstance(url,str) or len(url)>16000 or any(ord(c)<33 for c in url):raise ValueError('媒体链接格式不正确。')
    parsed=urlsplit(url);host=(parsed.hostname or '').lower()
    if parsed.scheme!='https' or parsed.username or parsed.password or parsed.port not in (None,443):
        raise ValueError('媒体地址必须使用正常的 HTTPS 端口。')
    if not any(host==d or host.endswith('.'+d) for d in HOSTS):raise ValueError('媒体地址不在抖音域名白名单中。')
    return parsed,resolve(host)


@contextmanager
def open_media(url,headers=None,max_redirects=5):
    current=url
    connection=None
    try:
        for _ in range(max_redirects+1):
            parsed,addresses=target(current)
            last=None
            for address in addresses[:3]:
                try:
                    connection=PinnedHTTPS(parsed.hostname,address,timeout=30)
                    connection.request('GET',parsed.path+('?' + parsed.query if parsed.query else ''),headers=headers or {})
                    response=connection.getresponse();break
                except (OSError,http.client.HTTPException) as exc:
                    last=exc;connection.close();connection=None
            else:raise ValueError('媒体服务器连接失败，稍后可以重试。') from last
            if response.status in (301,302,303,307,308):
                location=response.getheader('Location')
                connection.close();connection=None
                if not location:raise ValueError('媒体跳转缺少目标地址。')
                current=urljoin(current,location)
                continue  # Every redirect is checked and pinned again.
            if response.status not in (200,206):raise ValueError('媒体服务器未返回视频（HTTP '+str(response.status)+'）。')
            yield response
            return
        raise ValueError('媒体地址跳转次数过多。')
    finally:
        if connection:connection.close()


def download(url,path,max_bytes=120*1024*1024,user_agent='Mozilla/5.0'):
    with open_media(url,{'User-Agent':user_agent,'Referer':'https://www.douyin.com/'}) as response:
        kind=(response.getheader('Content-Type') or '').lower()
        if any(t in kind for t in ('text/html','application/json','text/plain')):
            raise ValueError('媒体服务器返回网页或提示信息，没有返回音视频。')
        length=response.getheader('Content-Length')
        if length and length.isdigit() and int(length)>max_bytes:raise ValueError('视频超过本轮大小限制。')
        total=0
        with Path(path).open('wb') as out:
            while chunk:=response.read(256*1024):
                total+=len(chunk)
                if total>max_bytes:raise ValueError('视频超过本轮大小限制。')
                out.write(chunk)
        if not total:raise ValueError('媒体服务器返回空文件。')
    return total
