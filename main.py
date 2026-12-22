import sys
import socket
import importlib.util
from http.server import HTTPServer, BaseHTTPRequestHandler
from urllib.request import Request, urlopen
from urllib.error import URLError, HTTPError
from types import ModuleType


def _load_hongkong() -> ModuleType:
    spec = importlib.util.spec_from_file_location("hongkong", "hongkong.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["hongkong"] = module
    spec.loader.exec_module(module)
    return module


def _ch_attr(ch, key, default=""):
    if isinstance(ch, dict):
        return ch.get(key, default)
    return getattr(ch, key, default)


def _get_channels_from_module(module: ModuleType):
    """兼容多种常见的频道导出方式，自动匹配"""
    # 依次尝试不同的函数名
    for func_name in ["get_hongkong_channels", "get_channels", "get_channel_list"]:
        if hasattr(module, func_name):
            func = getattr(module, func_name)
            if callable(func):
                return func()
    
    # 尝试直接读取频道列表变量
    for var_name in ["CHANNELS", "channels", "channel_list"]:
        if hasattr(module, var_name):
            data = getattr(module, var_name)
            if isinstance(data, (list, tuple)):
                return list(data)
    
    # 都找不到则抛出明确错误
    raise AttributeError(
        "无法在 hongkong.py 中找到频道数据，"
        f"可用属性: {[x for x in dir(module) if not x.startswith('_')]}"
    )


# ========== EPG 源列表（按优先级排序） ==========
EPG_SOURCE_LIST = [
    "https://epg.wwwsta.com/download/hongkong.xml",
    "https://epg.pw/xmltv/epg.xml",
    "https://live.fanmingming.cn/e.xml",
    "http://epg.112114.xyz/epg.xml",
]
# 单个源检测超时时间（秒）
EPG_CHECK_TIMEOUT = 5

# 频道slug 与 EPG频道ID 的对应关系
EPG_ID_MAP = {
    "phoenix": "628",          # 凤凰卫视中文台
    "phoenix-info": "625",     # 凤凰卫视资讯台
    "phoenix-hk": "1731"       # 凤凰卫视香港台
}
# ==============================================================


def _check_epg_alive(url: str) -> bool:
    """检测单个EPG源是否可访问"""
    try:
        req = Request(url, method="HEAD")
        req.add_header("User-Agent", "Mozilla/5.0 (compatible; EPG-Checker)")
        resp = urlopen(req, timeout=EPG_CHECK_TIMEOUT)
        return resp.status == 200
    except (URLError, HTTPError, socket.timeout, Exception):
        return False


def _get_first_alive_epg() -> str:
    """按顺序检测，返回第一个可用的EPG源；都不可用返回空字符串"""
    for idx, url in enumerate(EPG_SOURCE_LIST, 1):
        print(f"检测EPG源 [{idx}/{len(EPG_SOURCE_LIST)}]: {url}")
        if _check_epg_alive(url):
            print(f"  → 可用，已选中")
            return url
        else:
            print(f"  → 不可用，跳过")
    print("所有EPG源均不可用，将不加载节目单")
    return ""


# 启动时一次性检测并选定EPG源
CURRENT_EPG_URL = _get_first_alive_epg()

# 加载3个香港台频道数据（自动兼容多种函数名）
HK_MODULE = _load_hongkong()
CHANNELS = _get_channels_from_module(HK_MODULE)


class LiveHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path.startswith("/all.m3u"):
            self._output_m3u()
        elif self.path == "/health":
            self._send_plain("ok")
        else:
            self.send_error(404)

    def _output_m3u(self):
        # 有可用EPG就挂载地址，没有就纯列表
        if CURRENT_EPG_URL:
            lines = [f'#EXTM3U x-tvg-url="{CURRENT_EPG_URL}"']
        else:
            lines = ["#EXTM3U"]

        for ch in CHANNELS:
            slug = _ch_attr(ch, "slug")
            name = _ch_attr(ch, "name", slug)
            group = _ch_attr(ch, "group", "香港")
            stream_url = _ch_attr(ch, "url")
            # 从映射表取对应EPG的tvg-id
            tvg_id = EPG_ID_MAP.get(slug, slug)
            lines.append(f'#EXTINF:-1 tvg-id="{tvg_id}" group-title="{group}",{name}')
            lines.append(stream_url)

        body = "\n".join(lines).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/vnd.apple.mpegurl")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_plain(self, text: str):
        body = text.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format, *args):
        pass  # 关闭访问日志，需要显示就注释掉本行


def main() -> int:
    server = HTTPServer(("0.0.0.0", 8767), LiveHandler)
    print("\n服务已启动 端口: 8767")
    print("订阅地址: http://127.0.0.1:8767/all.m3u")
    if CURRENT_EPG_URL:
        print(f"当前EPG: {CURRENT_EPG_URL}")
    else:
        print("当前EPG: 无可用源")
    print(f"已加载频道数: {len(CHANNELS)}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
