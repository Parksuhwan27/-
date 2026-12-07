#!/usr/bin/env python3
"""여우 계단 APK 빌더.

Android SDK 없이 Maven Central의 도구만으로 ../index.html 게임을 APK로 만든다.
  - dalvik-dx: Java 클래스 -> classes.dex
  - apksig:    v2 서명과 검증 (Android 7.0 이상)
  - AndroidManifest.xml(바이너리 XML)과 resources.arsc는 이 스크립트가 직접 쓴다.

필요: python3 + Pillow, JDK(javac, keytool), 인터넷(첫 실행 때 도구·폰트 다운로드)
실행: python3 build.py  ->  dist/fox-stairs.apk
"""
import os, re, shutil, struct, subprocess, sys, urllib.request, zipfile
from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
GAME = os.path.join(HERE, "..", "index.html")
TOOLS = os.path.join(HERE, ".tools")
BUILD = os.path.join(HERE, "build")
DIST = os.path.join(HERE, "dist")
KEYSTORE = os.path.join(HERE, "release.p12")   # git에 올리지 않는다(.gitignore)
KS_PASS, KS_ALIAS = os.environ.get("FOX_KS_PASS", "foxstairs"), "foxstairs"

PACKAGE = "com.foxstairs.game"
APP_LABEL = "여우 계단"
VERSION_CODE, VERSION_NAME = 1, "1.0"
MIN_SDK, TARGET_SDK = 24, 34  # 24 = Android 7.0: v2 서명만으로 설치 가능

M = "https://repo1.maven.org/maven2"
DEPS = {
    "android.jar": f"{M}/com/google/android/android/4.1.1.4/android-4.1.1.4.jar",
    "dx.jar": f"{M}/com/jakewharton/android/repackaged/dalvik-dx/16.0.1/dalvik-dx-16.0.1.jar",
    "apksig.jar": f"{M}/com/android/tools/build/apksig/2.3.0/apksig-2.3.0.jar",
    "Jua.ttf": "https://fonts.gstatic.com/s/jua/v18/co3KmW9ljjAjcw.ttf",  # SIL OFL 1.1
}


def run(*cmd):
    print("$", " ".join(cmd))
    subprocess.run(cmd, check=True)


def fetch():
    os.makedirs(TOOLS, exist_ok=True)
    for name, url in DEPS.items():
        path = os.path.join(TOOLS, name)
        if not os.path.exists(path):
            print("download", url)
            urllib.request.urlretrieve(url, path)


# ---------------------------------------------------------------- 바이너리 XML / 리소스 테이블
def string_pool(strings):
    """UTF-16 ResStringPool 청크."""
    offs, data = [], b""
    for s in strings:
        offs.append(len(data))
        u = s.encode("utf-16-le")
        n = len(u) // 2
        data += struct.pack("<H", n) + u + b"\0\0"
    while len(data) % 4:
        data += b"\0"
    hdr = 28
    start = hdr + 4 * len(strings)
    body = b"".join(struct.pack("<I", o) for o in offs) + data
    return struct.pack("<HHIIIIII", 0x0001, hdr, hdr + len(body), len(strings), 0, 0, start, 0) + body


ANDROID_NS = "http://schemas.android.com/apk/res/android"
ATTR_IDS = {
    "theme": 0x01010000, "label": 0x01010001, "icon": 0x01010002, "name": 0x01010003,
    "exported": 0x01010010, "launchMode": 0x0101001D, "screenOrientation": 0x0101001E,
    "configChanges": 0x0101001F, "minSdkVersion": 0x0101020C, "versionCode": 0x0101021B,
    "versionName": 0x0101021C, "targetSdkVersion": 0x01010270, "allowBackup": 0x01010280,
    "hardwareAccelerated": 0x010102D3,
}
T_REF, T_STR, T_DEC, T_HEX, T_BOOL = 0x01, 0x03, 0x10, 0x11, 0x12


def axml(root):
    """(tag, [(attr, type, value)], [children]) 트리를 바이너리 AndroidManifest.xml로 만든다.
    attr 이름이 ATTR_IDS에 있으면 android: 네임스페이스 속성."""
    attrs_used = []
    def walk(n):
        for a, _, _ in n[1]:
            if a in ATTR_IDS and a not in attrs_used:
                attrs_used.append(a)
        for c in n[2]:
            walk(c)
    walk(root)
    attrs_used.sort(key=ATTR_IDS.get)
    strings = list(attrs_used)  # 리소스 맵과 순서가 같아야 한다
    def idx(s):
        if s not in strings:
            strings.append(s)
        return strings.index(s)
    idx("android"); idx(ANDROID_NS)

    nodes = b""
    def elem(n, line=[1]):
        nonlocal nodes
        tag, attrs, kids = n
        attrs = sorted(attrs, key=lambda a: ATTR_IDS.get(a[0], 0))
        ab = b""
        for name, typ, val in attrs:
            ns = idx(ANDROID_NS) if name in ATTR_IDS else 0xFFFFFFFF
            if typ == T_STR:
                raw = data = idx(val)
            else:
                raw, data = 0xFFFFFFFF, (0xFFFFFFFF if (typ == T_BOOL and val) else int(val))
            ab += struct.pack("<IIIHBBI", ns, idx(name), raw, 8, 0, typ, data)
        ext = struct.pack("<IIHHHHHH", 0xFFFFFFFF, idx(tag), 20, 20, len(attrs), 0, 0, 0)
        body = struct.pack("<II", line[0], 0xFFFFFFFF) + ext + ab
        nodes += struct.pack("<HHI", 0x0102, 16, 8 + len(body)) + body
        line[0] += 1
        for k in kids:
            elem(k)
        nodes += struct.pack("<HHIIIII", 0x0103, 16, 24, line[0], 0xFFFFFFFF, 0xFFFFFFFF, idx(tag))
        line[0] += 1

    elem(root)
    ns_start = struct.pack("<HHIIIII", 0x0100, 16, 24, 1, 0xFFFFFFFF, idx("android"), idx(ANDROID_NS))
    ns_end = struct.pack("<HHIIIII", 0x0101, 16, 24, 1, 0xFFFFFFFF, idx("android"), idx(ANDROID_NS))
    pool = string_pool(strings)
    rmap = struct.pack("<HHI", 0x0180, 8, 8 + 4 * len(attrs_used)) + b"".join(struct.pack("<I", ATTR_IDS[a]) for a in attrs_used)
    body = pool + rmap + ns_start + nodes + ns_end
    return struct.pack("<HHI", 0x0003, 8, 8 + len(body)) + body


def arsc(type_name, entry_name, file_path):
    """리소스 하나(0x7f010000 = @<type>/<entry> -> file_path)짜리 resources.arsc."""
    gpool = string_pool([file_path])
    tpool, kpool = string_pool([type_name]), string_pool([entry_name])
    spec = struct.pack("<HHIBBHI", 0x0202, 16, 16 + 4, 1, 0, 0, 1) + struct.pack("<I", 0)
    config = struct.pack("<I", 64) + b"\0" * 60
    t_hdr = 20 + len(config)
    entries = struct.pack("<HHI", 8, 0, 0) + struct.pack("<HBBI", 8, 0, T_STR, 0)
    typ = struct.pack("<HHIBBHII", 0x0201, t_hdr, t_hdr + 4 + len(entries), 1, 0, 0, 1, t_hdr + 4) + config + struct.pack("<I", 0) + entries
    name = PACKAGE.encode("utf-16-le").ljust(256, b"\0")
    p_hdr = 288
    pkg_body = tpool + kpool + spec + typ
    pkg = struct.pack("<HHII", 0x0200, p_hdr, p_hdr + len(pkg_body), 0x7F) + name + struct.pack(
        "<IIIII", p_hdr, 1, p_hdr + len(tpool), 1, 0) + pkg_body
    body = gpool + pkg
    return struct.pack("<HHII", 0x0002, 12, 12 + len(body), 1) + body


# ---------------------------------------------------------------- 아이콘
def make_icon(path, size=512):
    S = size * 4
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle([0, 0, S - 1, S - 1], radius=S * 0.22, fill="#2f4a32")
    d.ellipse([S * .14, S * .2, S * .86, S * .92], fill="#ffb27a")
    k, ox, oy = S / 52, S / 2, S * 0.53
    P = lambda pts: [(ox + (x - 20) * k, oy + (y - 20) * k) for x, y in pts]
    d.polygon(P([(6, 4), (15, 14), (25, 14), (34, 4), (32, 22), (20, 34), (8, 22)]), fill="#f26b1d")
    d.polygon(P([(9, 9), (14, 14), (10, 17)]), fill="#3a2216")
    d.polygon(P([(31, 9), (26, 14), (30, 17)]), fill="#3a2216")
    d.polygon(P([(8, 22), (14, 25), (20, 34)]), fill="#fff4e4")
    d.polygon(P([(32, 22), (26, 25), (20, 34)]), fill="#fff4e4")
    d.polygon(P([(14, 26), (20, 34), (26, 26), (20, 28)]), fill="#fff4e4")
    for cx, cy, r in [(15, 20.5, 2), (25, 20.5, 2), (20, 31.5, 1.8)]:
        (x0, y0), (x1, y1) = P([(cx - r, cy - r), (cx + r, cy + r)])
        d.ellipse([x0, y0, x1, y1], fill="#2a1a12")
    im.resize((size, size), Image.LANCZOS).save(path)


# ---------------------------------------------------------------- 빌드
def main():
    fetch()
    shutil.rmtree(BUILD, ignore_errors=True)
    cls = os.path.join(BUILD, "classes")
    os.makedirs(cls); os.makedirs(DIST, exist_ok=True)
    android_jar = os.path.join(TOOLS, "android.jar")

    srcs = [os.path.join(r, f) for r, _, fs in os.walk(os.path.join(HERE, "src")) for f in fs if f.endswith(".java")]
    run("javac", "-encoding", "UTF-8", "--release", "8", "-nowarn", "-cp", android_jar, "-d", cls, *srcs)
    dex = os.path.join(BUILD, "classes.dex")
    run("java", "-cp", os.path.join(TOOLS, "dx.jar"), "com.android.dx.command.Main", "--dex",
        f"--min-sdk-version={MIN_SDK}", f"--output={dex}", cls)

    # 게임 HTML: 구글 폰트 대신 앱에 넣은 Jua.ttf 사용 (오프라인 동작)
    html = open(GAME, encoding="utf-8").read()
    html = re.sub(r'<link rel="preconnect"[^>]*>\n?', "", html)
    html = re.sub(r'<link href="https://fonts.googleapis.com[^>]*>\n?', "", html)
    html = html.replace("<style>", "<style>\n@font-face{font-family:Jua;src:url(Jua.ttf) format('truetype');font-display:block}", 1)

    icon = os.path.join(BUILD, "ic_launcher.png")
    make_icon(icon)

    manifest = axml(("manifest", [("versionCode", T_DEC, VERSION_CODE), ("versionName", T_STR, VERSION_NAME),
                                  ("package", T_STR, PACKAGE)], [
        ("uses-sdk", [("minSdkVersion", T_DEC, MIN_SDK), ("targetSdkVersion", T_DEC, TARGET_SDK)], []),
        ("application", [("label", T_STR, APP_LABEL), ("icon", T_REF, 0x7F010000),
                         ("allowBackup", T_BOOL, True), ("hardwareAccelerated", T_BOOL, True)], [
            ("activity", [("name", T_STR, PACKAGE + ".MainActivity"), ("exported", T_BOOL, True),
                          ("theme", T_REF, 0x01030007),           # Theme.NoTitleBar.Fullscreen
                          ("screenOrientation", T_DEC, 1),        # portrait
                          ("launchMode", T_DEC, 2),               # singleTask
                          ("configChanges", T_HEX, 0x04B0)], [    # orientation|keyboard|keyboardHidden|screenSize
                ("intent-filter", [], [
                    ("action", [("name", T_STR, "android.intent.action.MAIN")], []),
                    ("category", [("name", T_STR, "android.intent.category.LAUNCHER")], []),
                ]),
            ]),
        ]),
    ]))
    table = arsc("mipmap", "ic_launcher", "res/mipmap/ic_launcher.png")

    unsigned = os.path.join(BUILD, "unsigned.apk")
    with zipfile.ZipFile(unsigned, "w") as z:
        def add(name, data, store=False):
            zi = zipfile.ZipInfo(name, (2026, 1, 1, 0, 0, 0))
            zi.compress_type = zipfile.ZIP_STORED if store else zipfile.ZIP_DEFLATED
            if store:  # zipalign: 압축 안 한 데이터를 4바이트 경계에 맞춘다
                off = z.fp.tell() + 30 + len(name.encode())
                pad = (-(off + 6)) % 4
                zi.extra = struct.pack("<HHH", 0xD935, 2 + pad, 4) + b"\0" * pad
            z.writestr(zi, data)
        add("AndroidManifest.xml", manifest)
        add("resources.arsc", table, store=True)
        add("classes.dex", open(dex, "rb").read())
        add("res/mipmap/ic_launcher.png", open(icon, "rb").read(), store=True)
        add("assets/index.html", html.encode("utf-8"))
        add("assets/Jua.ttf", open(os.path.join(TOOLS, "Jua.ttf"), "rb").read())

    if not os.path.exists(KEYSTORE):
        run("keytool", "-genkeypair", "-storetype", "PKCS12", "-keystore", KEYSTORE, "-storepass", KS_PASS,
            "-keypass", KS_PASS, "-alias", KS_ALIAS, "-keyalg", "RSA", "-keysize", "2048", "-validity", "10000",
            "-dname", "CN=Fox Stairs")
    signer = os.path.join(BUILD, "signer")
    os.makedirs(signer)
    apksig = os.path.join(TOOLS, "apksig.jar")
    run("javac", "-nowarn", "-cp", apksig, "-d", signer, os.path.join(HERE, "tools", "Sign.java"))
    out = os.path.join(DIST, "fox-stairs.apk")
    opens = [f"--add-exports=java.base/sun.security.{m}=ALL-UNNAMED" for m in ("x509", "pkcs", "util")]
    run("java", *opens, "-cp", signer + os.pathsep + apksig, "Sign", KEYSTORE, KS_PASS, KS_ALIAS, unsigned, out)
    print(f"\n완료: {out} ({os.path.getsize(out) // 1024} KB)")


if __name__ == "__main__":
    sys.exit(main())
