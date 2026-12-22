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


def _ch_get(ch, *keys, default=""):
    """兼容字典/对象，按优先级尝试多个键名，返回第一个有效值"""
    for key in keys:
        if isinstance(ch, dict):
            val = ch.get(key)
        else:
            val = getattr(ch, key, None)
        if val is not None and str(val).strip() != "":
            return val
    return default


def _get_channels_from_module(module: ModuleType):
    """兼容多种常见的频道导出函数名"""
    for func_name in ["get_hongkong_channels", "get_channels", "get_channel_list"]:
        if hasattr(module, func_name):
            func = getattr(module, func_name)
            if callable(func):
                return func()
    for var_name in ["CHANNELS", "channels", "channel_list"]:
        if hasattr(module, var_name):
            data = getattr(module, var_name)
            if isinstance(data, (list, tuple)):
                return list(data)
    raise AttributeError("无法从 hongkong.py 读取频道列表")


# ========== EPG 源列表（按优先级排序） ==========
EPG_SOURCE_LIST = [
    "https://epg.wwwsta.com/download/hongkong.xml",
    "https://epg.pw/xmltv/epg.xml",
    "https://live.fanmingming.cn/e.xml",
    "http://epg.112114.xyz/epg.xml",
]
EPG_CHECK_TIMEOUT = 5

# 频道ID 与 EPG节目单ID 的对应关系
EPG_ID_MAP = {
    "phoenix": "628",          # 凤凰卫视中文台
    "phoenix-info": "625",     # 凤凰卫视资讯台
    "phoenix-hk": "1731"       # 凤凰卫视香港台
}
# ==============================================================


def _check_epg_alive(url: str) -> bool:
    try:
        req = Request(url, method="HEAD")
        req.add_header("User-Agent", "Mozilla/5.0 (compatible; EPG-Checker)")
        resp = urlopen(req, timeout=EPG_CHECK_TIMEOUT)
        return resp.status == 200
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

# 加载频道数据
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
            # 兼容多种字段名：id/slug 都尝试
            ch_id = _ch_get(ch, "slug", "id", "channel_id")
            # 兼容多种字段名：name/title 都尝试
            ch_name = _ch_get(ch, "name", "title", "channel_name")
            ch_group = _ch_get(ch, "group", "group_title", "category", default="香港")
            ch_url = _ch_get(ch, "url", "stream_url", "play_url", "source")

            # 用EPG映射表匹配节目单ID
            tvg_id = EPG_ID_MAP.get(ch_id, ch_id)
            
            lines.append(f'#EXTINF:-1 tvg-id="{tvg_id}" group-title="{ch_group}",{ch_name}')
            lines.append(ch_url)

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
    print("\n服务已启动 端口: 8767")
    print("订阅地址: http://127.0.0.1:8767/all.m3u")
    if CURRENT_EPG_URL:
        print(f"当前EPG: {CURRENT_EPG_URL}")
    else:
        print("当前EPG: 无可用源")
    
    # 启动时打印频道信息，确认加载正确
    print(f"\n已加载频道数: {len(CHANNELS)}")
    for i, ch in enumerate(CHANNELS, 1):
        ch_id = _ch_get(ch, "slug", "id", "channel_id")
        ch_name = _ch_get(ch, "name", "title", "channel_name")
        print(f"  [{i}] id={ch_id}  name={ch_name}")
    
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
