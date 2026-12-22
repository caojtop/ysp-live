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


def _get_channels_from_module(module: ModuleType):
    """自动匹配hongkong.py的频道导出方式，兼容函数/变量"""
    # 依次尝试常见函数名
    for func_name in ["get_hongkong_channels", "get_channels", "get_channel_list"]:
        if hasattr(module, func_name):
            func = getattr(module, func_name)
            if callable(func):
                return func()
    # 依次尝试常见变量名
    for var_name in ["CHANNELS", "channels", "channel_list", "hongkong_channels"]:
        if hasattr(module, var_name):
            data = getattr(module, var_name)
            if isinstance(data, (list, tuple)):
                return list(data)
    raise AttributeError("无法从hongkong.py读取频道列表，请检查模块导出")


# ========== 配置区 ==========
# 凤凰直播流地址前缀
LIVE_URL_PREFIX = "https://live.fengshows.com/fhd/"

# EPG源列表（按优先级排序）
EPG_SOURCE_LIST = [
    "https://epg.wwwsta.com/download/hongkong.xml",
    "https://epg.pw/xmltv/epg.xml",
]
EPG_CHECK_TIMEOUT = 8

# 频道slug 与 EPG频道ID 精准映射（已匹配万维节目单）
EPG_ID_MAP = {
    "fsinfo": "625",       # 凤凰资讯台
    "fschinese": "628",    # 凤凰中文台
    "fshongkong": "1731"   # 凤凰香港台
}
# ========================


def _check_epg_alive(url: str) -> bool:
    """用GET+Range检测，避免HEAD被拦截导致误判"""
    try:
        req = Request(url, method="GET")
        req.add_header("User-Agent", "Mozilla/5.0 (compatible; EPG-Checker)")
        req.add_header("Range", "bytes=0-1023")
        resp = urlopen(req, timeout=EPG_CHECK_TIMEOUT)
        return resp.status in (200, 206)
    except Exception:
        return False


def _get_first_alive_epg() -> str:
    for idx, url in enumerate(EPG_SOURCE_LIST, 1):
        print(f"检测EPG源 [{idx}/{len(EPG_SOURCE_LIST)}]: {url}")
        if _check_epg_alive(url):
            print(f"  → 可用，已选中")
            return url
        else:
            print(f"  → 不可用，跳过")
    print("所有EPG源均不可用，将不加载节目单")
    return ""


# 启动时选定EPG源
CURRENT_EPG_URL = _get_first_alive_epg()

# 加载频道数据（兼容方式，不再硬写函数名）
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
        if CURRENT_EPG_URL:
            lines = [f'#EXTM3U x-tvg-url="{CURRENT_EPG_URL}"']
        else:
            lines = ["#EXTM3U"]

        for ch in CHANNELS:
            # 精准匹配你频道的字典字段
            slug = ch["slug"]
            name = ch["name"]
            group = ch.get("group", "香港")
            live_id = ch["live_id"]
            ext = ch.get("ext", ".flv")
            
            # 拼接完整播放地址
            stream_url = f"{LIVE_URL_PREFIX}{live_id}{ext}"
            
            # EPG匹配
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
        pass


def main() -> int:
    server = HTTPServer(("0.0.0.0", 8767), LiveHandler)
    print("\n" + "="*50)
    print("服务已启动 端口: 8767")
    print("订阅地址: http://127.0.0.1:8767/all.m3u")
    if CURRENT_EPG_URL:
        print(f"当前EPG: {CURRENT_EPG_URL}")
    else:
        print("当前EPG: 无可用源")
    print(f"已加载频道数: {len(CHANNELS)}")
    for ch in CHANNELS:
        print(f"  - {ch['name']} ({ch['slug']})")
    print("="*50)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
