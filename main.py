import sys
import importlib.util
from http.server import HTTPServer, BaseHTTPRequestHandler
from urllib.request import Request, urlopen


def _load_hongkong():
    spec = importlib.util.spec_from_file_location("hongkong", "hongkong.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["hongkong"] = module
    spec.loader.exec_module(module)
    return module


def _get_channels_from_module(module):
    for func_name in ["get_hongkong_channels", "get_channels", "get_channel_list"]:
        if hasattr(module, func_name):
            f = getattr(module, func_name)
            if callable(f):
                return list(f())
    for var_name in ["CHANNELS", "channels", "channel_list"]:
        if hasattr(module, var_name):
            data = getattr(module, var_name)
            if isinstance(data, (list, tuple)):
                return list(data)
    raise AttributeError("无法读取 hongkong.py 频道列表")


# ========== 配置 ==========
LIVE_URL_PREFIX = "https://live.fengshows.com/fhd/"

EPG_SOURCE_LIST = [
    "https://epg.wwwsta.com/download/hongkong.xml",
    "https://epg.pw/xmltv/epg.xml",
]
EPG_CHECK_TIMEOUT = 10

EPG_ID_MAP = {
    "fsinfo": "625",
    "fschinese": "628",
    "fshongkong": "1731",
}
GROUP_NAME = "香港"
# ==========================


def _check_epg_alive(url: str) -> bool:
    try:
        req = Request(url, method="GET")
        req.add_header("User-Agent", "Mozilla/5.0 (compatible; EPG-Checker)")
        resp = urlopen(req, timeout=EPG_CHECK_TIMEOUT)
        resp.read(512)
        resp.close()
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


CURRENT_EPG_URL = _get_first_alive_epg()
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
            slug = ""
            name = ""
            live_id = ""
            logo = ""
            ext = ".flv"

            if isinstance(ch, (list, tuple)) and len(ch) >= 3:
                # 修正：匹配你实际输出顺序：slug, name, live_id, logo
                slug = ch[0]
                name = ch[1]
                live_id = ch[2]
                if len(ch) > 3:
                    logo = ch[3]
                if len(ch) > 4:
                    ext = ch[4]
            elif isinstance(ch, dict):
                slug = ch.get("slug", "")
                name = ch.get("name", "")
                live_id = ch.get("live_id", "")
                logo = ch.get("logo", "")
                ext = ch.get("ext", ".flv")
            else:
                continue

            if not live_id or not name:
                continue

            stream_url = f"{LIVE_URL_PREFIX}{live_id}{ext}"
            tvg_id = EPG_ID_MAP.get(slug, "")

            if logo and tvg_id:
                inf = f'#EXTINF:-1 tvg-id="{tvg_id}" tvg-logo="{logo}" group-title="{GROUP_NAME}",{name}'
            elif tvg_id:
                inf = f'#EXTINF:-1 tvg-id="{tvg_id}" group-title="{GROUP_NAME}",{name}'
            elif logo:
                inf = f'#EXTINF:-1 tvg-logo="{logo}" group-title="{GROUP_NAME}",{name}'
            else:
                inf = f'#EXTINF:-1 group-title="{GROUP_NAME}",{name}'

            lines.append(inf)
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


def main():
    server = HTTPServer(("0.0.0.0", 8767), LiveHandler)
    print("\n" + "=" * 50)
    print("服务已启动 端口: 8767")
    print("订阅地址: http://127.0.0.1:8767/all.m3u")
    print(f"当前EPG: {CURRENT_EPG_URL or '无可用源'}")
    print(f"已加载频道数: {len(CHANNELS)}")
    print("=" * 50)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
