"""华视界（tvzb99 全量清单）provider —— 港澳台 / 海外 / 体育 / 电影 等扩展频道。

数据源是一个带 token 的纯文本清单（`#genre#` 分组 + `频道名,播放地址`）：
    http://<host>:1230/hsj_live.php?token=<token>

行为要点（均为实测结论）：
- 清单里约 1000 条线路，但**并发请求上游会被降级**：同时打太多，p3.php 会把 302 指向
  占位视频 d.jsy777.top/1119/jsy.mp4（16MB 的公告 mp4，不是直播）。串行请求时命中率正常。
  所以 resolve() 对占位跳转做有限次重试，并在网关侧做缓存，避免播放器并发打爆上游。
- 真正的直播地址是 `http://23.237.228.134/stream/s_xxx/index.m3u8`：标准明文 HLS，无 EXT-X-KEY，
  分片是普通 MPEG-TS，不需要 Referer/UA，任何 IPTV 播放器可直接播。
- token 属于用户凭据，不写进代码：通过环境变量 YSP_HSJ_URL（完整地址）或
  YSP_HSJ_TOKEN（配合默认地址）注入，也可放到 providers/huashijie.json（已 gitignore）。

可选增强（20261203-TMXK）：
- YSP_HSJ_PLAY_TTL：解析结果缓存秒数（默认 300，降低上游压力）。
- YSP_HSJ_RELAY：海外分组是否经网关中转（默认 overseas = 海外中转、国内直连跳转；
  1/all = 全部中转；0/off = 全部直连跳转）。
- YSP_HSJ_PROXY：海外分组中转时使用的 HTTP 代理（如 http://127.0.0.1:7890）。
  国内清单/解析/直连流一律不走代理，保证切国内海外互不影响。
- 台标与节目单：随仓库打包 providers/ccsh_index.json（华视界频道名 -> CCSH/IPTV 台标文件名 / EPG id），
  由网关 /hsj_logo/<slug>.png 与 /hsj_epg.xml 代理并缓存（多镜像回退），不把第三方地址写进订阅。

对外接口：
    enabled()                       -> bool
    catalog(force=False)            -> [{'name': 分类名, 'channels': [{'slug','name','url','logo','epg'}, ...]}, ...]
    resolve(slug)                   -> str   可直接播放的 m3u8 地址
    is_overseas_group(group_name)   -> bool
    should_relay(slug)              -> bool  该频道是否走网关中转
    relay_playlist(slug, proto, host) -> str 经网关中转的重写后 m3u8
    relay_segment(token)            -> bytes | None
    logo_bytes(slug)                -> bytes | None  频道台标 PNG（本地缓存）
    epg_xml()                       -> bytes | None  CCSH 节目单 XML（本地缓存）
    set_cache_dir(path)             -> None   设置台标/节目单磁盘缓存目录
    warm()                          -> None   预热清单与节目单
    status()                        -> dict
"""
from __future__ import annotations

import collections
import hashlib
import json
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

DEFAULT_ENDPOINT = 'http://39.103.61.252:1230/hsj_live.php'
UA = (
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
    'AppleWebKit/537.36 (KHTML, like Gecko) Chrome/148.0.0.0 Safari/537.36'
)
TIMEOUT = 12.0
CATALOG_TTL = 600.0          # 清单缓存 10 分钟
CATALOG_FAIL_COOLDOWN = 60.0
PLAY_TTL = 300.0             # 解析结果缓存 5 分钟（可用 YSP_HSJ_PLAY_TTL 覆盖）
PLACEHOLDER_HOST = 'jsy777'  # 占位/失效视频的跳转域名特征
RESOLVE_ATTEMPTS = 4         # 遇到占位跳转时的重试次数
RESOLVE_BACKOFF = 0.35
# 与现有央视频主线路重复（51 路）或纯测试用的分组，默认不输出到订阅里
SKIP_GROUPS = {'中国/China', '中國/China', '測試頻道_0799'}
# 分组名包含以下任一关键词时整组丢弃（防上游把成人/测试分组改名后混进来）
GROUP_BLOCK_KEYWORDS = ('測試', '测试', '成人', '情色', '色情', '福利', '午夜', '寫真', '写真', '18禁', '限制級')
# 频道名包含以下任一关键词时丢弃（兜底：上游把成人频道混进普通分组时也能拦掉）
# 注意：不用 "AV"、"SM"、"直播" 这类短词，避免误伤 Travel Channel / HitsMovies / NOW 直播台
ADULT_KEYWORDS = (
    '成人', '情色', '色情', '倫理', '伦理', '無碼', '无码', '女優', '女优', '寫真', '写真',
    '午夜', '福利', '偷拍', '18+', '18禁', '約炮', '约炮', '探花', '裸', '激情', '私房',
    'brazzers', 'hustler', 'playboy', 'penthouse', 'dorcel', 'fap tv', 'porn', 'xxx',
    'hentai', 'vivid red', 'redlight', 'babes tv', 'barely legal', 'erox', 'extasy',
    '松視', '香蕉台', '驚豔台', '彩虹e台', '潘朵啦',
)
# 海外分组关键词（简繁都列上），用于 /overseas.m3u 与海外中转判定
OVERSEAS_GROUP_KEYWORDS = (
    '韩国', '韓國', '日本', '马来', '馬來', '印度', '英国', '英國', '泰国', '泰國',
    '加拿大', '俄罗斯', '俄羅斯', '新加坡',
)
DEAD_TTL = 1800.0            # 解析失败（占位视频）后从订阅隐藏的秒数，到期自动恢复重试
RELAY_TTL = 900.0            # 中转地址登记有效期
RELAY_MAX_URLS = 20000
CONFIG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'huashijie.json')

# ---- CCSH/IPTV 台标与节目单 ----
CCSH_INDEX_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'ccsh_index.json')
CCSH_EPG_URL = 'https://cdn.jsdelivr.net/gh/CCSH/IPTV@main/e.xml'
CCSH_LOGO_BASE = 'https://cdn.jsdelivr.net/gh/CCSH/IPTV@main/logo/'
# 依次尝试的镜像：jsDelivr 对超大仓库有 50MB 限制，部分台标会 403，回退到其他节点与 GitHub 原始地址
CCSH_MIRRORS = (
    'https://cdn.jsdelivr.net/gh/CCSH/IPTV@main/',
    'https://fastly.jsdelivr.net/gh/CCSH/IPTV@main/',
    'https://gcore.jsdelivr.net/gh/CCSH/IPTV@main/',
    'https://raw.githubusercontent.com/CCSH/IPTV/main/',
)
LOGO_TIMEOUT = 6.0
LOGO_MAX_BYTES = 4 * 1024 * 1024
LOGO_MEM_MAX_BYTES = 32 * 1024 * 1024
EPG_TIMEOUT = 20.0
EPG_MAX_BYTES = 16 * 1024 * 1024
EPG_TTL = 1800.0             # 节目单缓存 30 分钟（CCSH 每天更新）
EPG_RETRY_COOLDOWN = 300.0   # 拉取失败后保留旧缓存，5 分钟后再试

_lock = threading.Lock()
_catalog = []            # [{'name','channels':[{'slug','name','url','logo','epg'}]}]
_catalog_at = 0.0
_catalog_failed_at = 0.0
_play_cache = {}         # slug -> (url, fetched_at)
_dead = {}               # slug -> 过期时间戳（无信号/占位，暂时从订阅隐藏）
_refreshing = False      # 后台刷新目录中的标记
_slug_index = {}         # slug -> (channel_name, group_name, url, logo_file, epg_id)
_last_error = ''
_loaded_source = ''
_filtered_stats = {'groups': 0, 'channels': 0}
_opener_cache = {}       # proxy_key -> opener
_relay_urls = {}         # token -> (url, expires_at, use_proxy)
_relay_lock = threading.Lock()
_relay_pl_cache = {}     # (slug, proto, host) -> (text, fetched_at)
_ccsh_index = None       # {频道名: {'logo': 文件名, 'epg': id, 'epg_name': 名称}}
_cache_dir = ''          # 台标/节目单磁盘缓存目录（主程序按 data_dir 设置）
_logo_mem = collections.OrderedDict()   # slug -> png bytes（LRU）
_logo_mem_bytes = 0
_epg_mem = None          # (xml bytes, fetched_at)
_epg_fetch_lock = threading.Lock()
_epg_refreshing = False


class HsjError(RuntimeError):
    pass


def _config():
    """返回 (清单地址, token)；未配置时返回 (None, '')。"""
    full = os.environ.get('YSP_HSJ_URL', '').strip()
    token = os.environ.get('YSP_HSJ_TOKEN', '').strip()
    if not full and os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, encoding='utf-8') as stream:
                data = json.load(stream)
            full = str(data.get('url') or '').strip()
            token = token or str(data.get('token') or '').strip()
        except (OSError, ValueError):
            pass
    if full:
        return full, token
    if token:
        return DEFAULT_ENDPOINT + '?token=' + urllib.parse.quote(token), token
    return None, ''


def enabled():
    url, _ = _config()
    return bool(url)


def _play_ttl():
    raw = os.environ.get('YSP_HSJ_PLAY_TTL', '').strip()
    if raw:
        try:
            return max(15.0, float(raw))
        except ValueError:
            pass
    return PLAY_TTL


def _proxy_url():
    proxy = os.environ.get('YSP_HSJ_PROXY', '').strip()
    if proxy and '://' not in proxy:
        proxy = 'http://' + proxy
    return proxy


def _relay_mode():
    raw = os.environ.get('YSP_HSJ_RELAY', 'overseas').strip().lower()
    if raw in ('0', 'off', 'false', 'no', 'none', 'disable', 'disabled'):
        return 'off'
    if raw in ('1', 'all', 'on', 'true', 'yes'):
        return 'all'
    return 'overseas'


def is_overseas_group(group_name):
    name = group_name or ''
    return any(k in name for k in OVERSEAS_GROUP_KEYWORDS)


def _slug(group, name):
    digest = hashlib.md5(('{}|{}'.format(group, name)).encode('utf-8')).hexdigest()
    return 'hsj_' + digest[:10]


def set_cache_dir(path):
    """设置台标/节目单磁盘缓存目录（主程序传入 <data_dir>/hsj-cache）。"""
    global _cache_dir
    _cache_dir = path or ''
    if _cache_dir:
        try:
            os.makedirs(_cache_dir, exist_ok=True)
        except OSError:
            _cache_dir = ''


def _ccsh_map():
    """加载随仓库打包的 CCSH 匹配表（频道名 -> 台标文件名 / EPG id）。"""
    global _ccsh_index
    if _ccsh_index is not None:
        return _ccsh_index
    data = {}
    try:
        with open(CCSH_INDEX_FILE, encoding='utf-8') as stream:
            raw = json.load(stream)
        channels = raw.get('channels') if isinstance(raw, dict) else None
        if isinstance(channels, dict):
            data = {k: v for k, v in channels.items() if isinstance(v, dict)}
    except (OSError, ValueError):
        data = {}
    _ccsh_index = data
    return data


def _meta_for(name):
    """按频道名取匹配表里的 (台标文件名, EPG id)，没有则返回 ('', '')。"""
    entry = _ccsh_map().get(name)
    if not entry:
        return '', ''
    return str(entry.get('logo') or ''), str(entry.get('epg') or '')


# 国内清单与解析固定直连（忽略系统代理环境变量），海外中转才按需走 YSP_HSJ_PROXY
_direct_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_direct_no_redirect = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect)


def _opener_for(use_proxy):
    proxy = _proxy_url() if use_proxy else ''
    key = proxy or '__direct__'
    with _lock:
        opener = _opener_cache.get(key)
        if opener is None:
            if proxy:
                opener = urllib.request.build_opener(
                    urllib.request.ProxyHandler({'http': proxy, 'https': proxy})
                )
            else:
                opener = _direct_opener
            if len(_opener_cache) > 8:
                _opener_cache.clear()
            _opener_cache[key] = opener
        return opener


def _fetch_list(url):
    req = urllib.request.Request(url, headers={'User-Agent': UA})
    try:
        with _direct_opener.open(req, timeout=TIMEOUT) as resp:
            raw = resp.read()
    except Exception as exc:
        raise HsjError('%s: %s' % (type(exc).__name__, exc)) from None
    text = None
    for encoding in ('utf-8', 'gb18030'):
        try:
            text = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    if not text:
        raise HsjError('list decode failed')
    if '#genre#' not in text:
        raise HsjError('list format unexpected')
    return text


def _env_list(name):
    return [x.strip().lower() for x in os.environ.get(name, '').split(',') if x.strip()]


def _group_blocked(group_name):
    """分组是否应整组丢弃：内置黑名单 + 关键词 + 环境变量白名单 YSP_HSJ_GROUPS。"""
    allow = _env_list('YSP_HSJ_GROUPS')
    if allow:
        return group_name.lower() not in allow
    if group_name in SKIP_GROUPS:
        return True
    return any(k in group_name for k in GROUP_BLOCK_KEYWORDS)


def _channel_blocked(channel_name):
    """频道名是否命中成人/敏感关键词（内置词表 + 环境变量 YSP_HSJ_BLOCK 追加）。"""
    low = channel_name.lower()
    for kw in ADULT_KEYWORDS:
        if kw in low:
            return True
    for kw in _env_list('YSP_HSJ_BLOCK'):
        if kw in low:
            return True
    return False


def _parse_list(text):
    groups, current = [], None
    skipped = {'groups': 0, 'channels': 0}
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        if line.endswith(',#genre#'):
            name = line[:-len(',#genre#')].strip()
            if not name or _group_blocked(name):
                current = None
                skipped['groups'] += 1
                continue
            current = {'name': name, 'channels': []}
            groups.append(current)
            continue
        if current is None or ',' not in line:
            continue
        name, url = line.split(',', 1)
        name, url = name.strip(), url.strip()
        if not name or not url.startswith(('http://', 'https://')):
            continue
        if _channel_blocked(name):
            skipped['channels'] += 1
            continue
        # 分类内同名去重，保留第一条
        if any(ch['name'] == name for ch in current['channels']):
            continue
        logo, epg = _meta_for(name)
        current['channels'].append({
            'slug': _slug(current['name'], name),
            'name': name,
            'url': url,
            'logo': logo,
            'epg': epg,
        })
    groups = [g for g in groups if g['channels']]
    if not groups:
        raise HsjError('no channels parsed')
    global _filtered_stats
    _filtered_stats = skipped
    return groups


def _refresh_now(url, now):
    global _catalog, _catalog_at, _catalog_failed_at, _last_error, _slug_index, _refreshing
    try:
        groups = _parse_list(_fetch_list(url))
    except HsjError as exc:
        with _lock:
            _catalog_failed_at = now
            _last_error = str(exc)
            _refreshing = False
        return _catalog
    index = {}
    for group in groups:
        for ch in group['channels']:
            index[ch['slug']] = (
                ch['name'], group['name'], ch['url'], ch.get('logo', ''), ch.get('epg', ''),
            )
    with _lock:
        _catalog = groups
        _catalog_at = now
        _catalog_failed_at = 0.0
        _last_error = ''
        _slug_index = index
        _refreshing = False
    return _catalog


def catalog(force=False):
    """返回分组后的频道目录。

    - 有缓存且未过期：直接返回；
    - 有缓存但已过期：立即返回旧目录，同时后台线程刷新（请求路径永不阻塞）；
    - 无缓存（首次/启动预热）：同步拉取一次，失败返回空列表。
    """
    global _refreshing
    url, _ = _config()
    if not url:
        return []
    now = time.time()
    with _lock:
        cached = _catalog
        fresh = bool(cached) and (now - _catalog_at < CATALOG_TTL)
        cooling = bool(_catalog_failed_at) and (now - _catalog_failed_at < CATALOG_FAIL_COOLDOWN)
        need_refresh = force or not fresh
    if cached and not force:
        if need_refresh and not cooling:
            with _lock:
                if not _refreshing:
                    _refreshing = True
                    threading.Thread(target=_refresh_now, args=(url, now), daemon=True, name='hsj-refresh').start()
        return cached
    with _lock:
        if _refreshing and not force:
            return _catalog
        _refreshing = True
    return _refresh_now(url, now)


def _resolve_once(channel_url):
    """请求一次播放地址，返回 302 Location；遇到占位视频或失败返回空串。"""
    try:
        resp = _direct_no_redirect.open(urllib.request.Request(channel_url, headers={'User-Agent': UA}), timeout=TIMEOUT)
        location = resp.headers.get('Location') or ''
    except urllib.error.HTTPError as exc:
        location = exc.headers.get('Location') or ''
    except Exception:
        return ''
    host = (urllib.parse.urlsplit(location).hostname or '').lower()
    if not host or PLACEHOLDER_HOST in host:
        return ''
    return location


def is_dead(slug):
    """该频道是否处于“无信号”隐藏期（到期自动恢复）。"""
    with _lock:
        expiry = _dead.get(slug)
        if not expiry:
            return False
        if expiry <= time.time():
            _dead.pop(slug, None)
            return False
        return True


def resolve(slug):
    """把 hsj_ 频道解析成真实 m3u8；占位跳转时自动重试，失败则标记无信号并回退旧地址。"""
    global _last_error
    if not _slug_index:
        catalog()
    with _lock:
        entry = _slug_index.get(slug)
        cached = _play_cache.get(slug)
    if not entry:
        raise HsjError('unknown channel')
    now = time.time()
    if cached and now - cached[1] < _play_ttl():
        return cached[0]
    channel_url = entry[2]
    for attempt in range(RESOLVE_ATTEMPTS):
        location = _resolve_once(channel_url)
        if location:
            with _lock:
                _play_cache[slug] = (location, now)
                _dead.pop(slug, None)
                _last_error = ''
            return location
        if attempt + 1 < RESOLVE_ATTEMPTS:
            time.sleep(RESOLVE_BACKOFF)
    ttl = DEAD_TTL
    try:
        ttl = max(60.0, float(os.environ.get('YSP_HSJ_DEAD_TTL', '') or DEAD_TTL))
    except ValueError:
        ttl = DEAD_TTL
    with _lock:
        _dead[slug] = now + ttl
        _last_error = 'no signal (placeholder), hidden for %ds' % int(ttl)
    if cached:
        return cached[0]
    raise HsjError('上游无信号（占位视频），已从订阅隐藏 %d 分钟' % int(ttl // 60))


def group_of(slug):
    if not _slug_index:
        catalog()
    with _lock:
        entry = _slug_index.get(slug)
    return entry[1] if entry else ''


def should_relay(slug):
    """该频道是否走网关中转：海外分组默认中转，国内分组直连 302。"""
    mode = _relay_mode()
    if mode == 'off':
        return False
    if mode == 'all':
        return True
    return is_overseas_group(group_of(slug))


def _relay_register(url, use_proxy):
    token = hashlib.md5(url.encode('utf-8')).hexdigest()[:16]
    now = time.time()
    with _relay_lock:
        if len(_relay_urls) >= RELAY_MAX_URLS:
            for key, value in list(_relay_urls.items()):
                if value[1] <= now:
                    _relay_urls.pop(key, None)
            if len(_relay_urls) >= RELAY_MAX_URLS:
                _relay_urls.clear()
        _relay_urls[token] = (url, now + RELAY_TTL, bool(use_proxy))
    return token


_URI_ATTR_RE = re.compile(r'URI="([^"]+)"')


def _rewrite_media_url(raw, base_url, proto, host, use_proxy):
    target = urllib.parse.urljoin(base_url, raw.strip())
    if not target.startswith(('http://', 'https://')):
        return raw
    token = _relay_register(target, use_proxy)
    return '%s://%s/hsj_s/%s.ts' % (proto, host, token)


def _rewrite_playlist(text, base_url, proto, host, use_proxy):
    out = []
    for line in text.splitlines():
        s = line.strip()
        if not s:
            continue
        if s.startswith('#'):
            if 'URI="' in s:
                s = _URI_ATTR_RE.sub(
                    lambda m: 'URI="%s"' % _rewrite_media_url(m.group(1), base_url, proto, host, use_proxy),
                    s,
                )
            out.append(s)
        else:
            out.append(_rewrite_media_url(s, base_url, proto, host, use_proxy))
    return '\n'.join(out) + '\n'


def relay_playlist(slug, proto, host):
    """拉取上游 m3u8 并把分片地址重写为网关中转地址。失败抛 HsjError。"""
    group = group_of(slug)
    use_proxy = is_overseas_group(group) and bool(_proxy_url())
    key = (slug, proto, host)
    now = time.time()
    with _lock:
        cached = _relay_pl_cache.get(key)
    if cached and now - cached[1] < 1.0:
        return cached[0]
    location = resolve(slug)
    opener = _opener_for(use_proxy)
    req = urllib.request.Request(location, headers={'User-Agent': UA})
    try:
        with opener.open(req, timeout=TIMEOUT) as resp:
            raw = resp.read(2 * 1024 * 1024)
    except Exception as exc:
        raise HsjError('relay playlist failed: %s' % type(exc).__name__) from None
    text = raw.decode('utf-8', 'replace')
    if '#EXTM3U' not in text:
        raise HsjError('relay playlist invalid')
    rewritten = _rewrite_playlist(text, location, proto, host, use_proxy)
    with _lock:
        if len(_relay_pl_cache) > 512:
            _relay_pl_cache.clear()
        _relay_pl_cache[key] = (rewritten, now)
    return rewritten


def relay_segment(token):
    """按中转令牌取回分片；令牌只来自已解析的上游播放列表。"""
    now = time.time()
    with _relay_lock:
        entry = _relay_urls.get(token)
        if entry and entry[1] <= now:
            _relay_urls.pop(token, None)
            entry = None
    if not entry:
        return None
    url, _expires, use_proxy = entry
    req = urllib.request.Request(url, headers={'User-Agent': UA})
    try:
        with _opener_for(use_proxy).open(req, timeout=15.0) as resp:
            return resp.read(20 * 1024 * 1024)
    except Exception:
        return None


def _channel_entry(slug):
    if not _slug_index:
        catalog()
    with _lock:
        return _slug_index.get(slug)


def logo_of(slug):
    """该频道在 CCSH 台标库里的文件名；未匹配返回空串。"""
    entry = _channel_entry(slug)
    return entry[3] if entry else ''


def epg_of(slug):
    """该频道在 CCSH e.xml 里的 EPG id；未匹配返回空串。"""
    entry = _channel_entry(slug)
    return entry[4] if entry else ''


def _http_get(url, timeout, max_bytes):
    """下载单个资源；任何异常（403/404/超时/超限）都返回 None。"""
    req = urllib.request.Request(url, headers={'User-Agent': UA})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = resp.read(max_bytes + 1)
    except Exception:
        return None
    if not data or len(data) > max_bytes:
        return None
    return data


def _logo_disk_path(slug):
    if not _cache_dir:
        return ''
    return os.path.join(_cache_dir, 'logos', slug + '.png')


def _logo_from_mem(slug):
    with _lock:
        data = _logo_mem.get(slug)
        if data is not None:
            _logo_mem.move_to_end(slug)
        return data


def _logo_to_mem(slug, data):
    global _logo_mem_bytes
    with _lock:
        old = _logo_mem.pop(slug, None)
        if old is not None:
            _logo_mem_bytes -= len(old)
        _logo_mem[slug] = data
        _logo_mem_bytes += len(data)
        while _logo_mem_bytes > LOGO_MEM_MAX_BYTES and _logo_mem:
            _, dropped = _logo_mem.popitem(last=False)
            _logo_mem_bytes -= len(dropped)


def logo_bytes(slug):
    """返回频道台标 PNG 字节；无匹配或拉取失败返回 None。内存 + 磁盘缓存，多镜像回退。"""
    filename = logo_of(slug)
    if not filename:
        return None
    data = _logo_from_mem(slug)
    if data:
        return data
    path = _logo_disk_path(slug)
    if path and os.path.isfile(path):
        try:
            with open(path, 'rb') as stream:
                data = stream.read(LOGO_MAX_BYTES + 1)
            if data.startswith(b'\x89PNG') and len(data) <= LOGO_MAX_BYTES:
                _logo_to_mem(slug, data)
                return data
        except OSError:
            pass
    quoted = urllib.parse.quote(filename)
    for base in CCSH_MIRRORS:
        data = _http_get(base + 'logo/' + quoted, LOGO_TIMEOUT, LOGO_MAX_BYTES)
        if data and data.startswith(b'\x89PNG'):
            _logo_to_mem(slug, data)
            if path:
                try:
                    os.makedirs(os.path.dirname(path), exist_ok=True)
                    tmp = path + '.tmp'
                    with open(tmp, 'wb') as stream:
                        stream.write(data)
                    os.replace(tmp, path)
                except OSError:
                    pass
            return data
    return None


def _epg_disk_path():
    return os.path.join(_cache_dir, 'epg.xml') if _cache_dir else ''


def _epg_valid(data):
    if not data:
        return False
    head = data[:4096].lower()
    return b'<tv' in head and (b'<channel' in head or b'<programme' in head)


def _epg_fetch_remote():
    for base in CCSH_MIRRORS:
        data = _http_get(base + 'e.xml', EPG_TIMEOUT, EPG_MAX_BYTES)
        if _epg_valid(data):
            return data
    return None


def _epg_save_disk(data):
    path = _epg_disk_path()
    if not path:
        return
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + '.tmp'
        with open(tmp, 'wb') as stream:
            stream.write(data)
        os.replace(tmp, path)
    except OSError:
        pass


def _epg_refresh():
    """拉取最新节目单并写入内存/磁盘缓存；失败时保留旧缓存并延后重试。"""
    global _epg_mem, _epg_refreshing
    with _epg_fetch_lock:
        try:
            with _lock:
                cached = _epg_mem
            if cached and time.time() - cached[1] < EPG_TTL:
                return cached[0]
            data = _epg_fetch_remote()
            if data:
                now = time.time()
                with _lock:
                    _epg_mem = (data, now)
                _epg_save_disk(data)
                return data
            with _lock:
                if _epg_mem is not None:
                    _epg_mem = (_epg_mem[0], time.time() - EPG_TTL + EPG_RETRY_COOLDOWN)
                    return _epg_mem[0]
            return None
        finally:
            with _lock:
                _epg_refreshing = False


def epg_xml():
    """返回 CCSH 节目单 XML 字节；优先内存/磁盘缓存，过期后台刷新，拉取失败回退旧缓存。"""
    global _epg_mem, _epg_refreshing
    now = time.time()
    with _lock:
        cached = _epg_mem
        need_refresh = cached is None or now - cached[1] >= EPG_TTL
    if cached is None:
        path = _epg_disk_path()
        if path and os.path.isfile(path):
            try:
                with open(path, 'rb') as stream:
                    data = stream.read(EPG_MAX_BYTES + 1)
                if _epg_valid(data):
                    with _lock:
                        _epg_mem = (data, 0.0)  # 磁盘缓存先返回，同时触发后台刷新
                    cached = _epg_mem
                    need_refresh = True
            except OSError:
                pass
    if cached is not None:
        if need_refresh:
            with _lock:
                if not _epg_refreshing:
                    _epg_refreshing = True
                    threading.Thread(target=_epg_refresh, daemon=True, name='hsj-epg').start()
        return cached[0]
    with _lock:
        _epg_refreshing = True
    data = _epg_refresh()
    if data:
        return data
    with _lock:
        return _epg_mem[0] if _epg_mem else None


def warm():
    """启动预热：拉取清单与节目单（失败静默，不影响启动）。"""
    try:
        catalog()
    except Exception:
        pass
    try:
        epg_xml()
    except Exception:
        pass


def status():
    url, _ = _config()
    now = time.time()
    with _lock:
        dead_now = sum(1 for v in _dead.values() if v > now)
        groups = len(_catalog)
        channels = sum(len(g['channels']) for g in _catalog)
        overseas_channels = sum(
            len(g['channels']) for g in _catalog if is_overseas_group(g['name'])
        )
        logo_matched = sum(1 for g in _catalog for ch in g['channels'] if ch.get('logo'))
        epg_matched = sum(1 for g in _catalog for ch in g['channels'] if ch.get('epg'))
        relay_urls = len(_relay_urls)
        return {
            'provider': 'huashijie',
            'enabled': bool(url),
            'groups': groups,
            'channels': channels,
            'overseas_channels': overseas_channels,
            'dead_hidden': dead_now,
            'filtered_groups': _filtered_stats.get('groups', 0),
            'filtered_channels': _filtered_stats.get('channels', 0),
            'cached_play_urls': len(_play_cache),
            'logo_matched': logo_matched,
            'epg_matched': epg_matched,
            'epg_cached': _epg_mem is not None,
            'relay_mode': _relay_mode(),
            'relay_proxy': bool(_proxy_url()),
            'relay_urls': relay_urls,
            'last_error': _last_error,
        }

