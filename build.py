#!/usr/bin/env python3
"""
NetCmd static site generator (Python stdlib only). Networking komut rehberi.

Diller: tr, en, ar (RTL). Çıktı yapısı:
  /                      dil seçici (JS ile tarayıcı diline yönlendirir)
  /{lang}/               ana sayfa
  /{lang}/cmd/<slug>/    tek komut, 3 vendor
  /{lang}/<a>-<b>/<slug>/  vendor çevirisi (6 yön)
  /{lang}/category/<c>/  kategori
  /{lang}/projects/      projeler
  /{lang}/support/       destek ol (IBAN: data/site.json)
  /{lang}/signup|login|account/   Supabase Auth
  sitemap.xml (hreflang alternates), robots.txt, ads.txt (opsiyonel), 404.html

Ortam değişkenleri: BASE_URL, ADSENSE_CLIENT, SITE_NAME
"""
import html
import json
import logging
import os
import re
import shutil
import sys
from datetime import date
from itertools import permutations
from pathlib import Path
from urllib.parse import urlparse

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
log = logging.getLogger("build")

ROOT = Path(__file__).parent
DATA = ROOT / "data"
OUT = ROOT / "dist"

BASE_URL = os.environ.get("BASE_URL", "http://localhost:8000").rstrip("/")
BASE_PATH = urlparse(BASE_URL).path.rstrip("/")
ADSENSE = os.environ.get("ADSENSE_CLIENT", "").strip()
SITE = os.environ.get("SITE_NAME", "NetCmd")
TODAY = date.today().isoformat()

CAT_ORDER = [
    "Görüntüleme", "VLAN / Port", "L2 Güvenlik", "Routing", "Yönlendirme Protokolleri", "ACL ve Filtreleme",
    "Yönetim ve Erişim", "Sistem", "Yedeklilik ve Stack", "Sorun Giderme",
]

LANGS = ["tr", "en", "ar"]
LANG_NAMES = {"tr": "Türkçe", "en": "English", "ar": "العربية"}
DIRS = {"tr": "ltr", "en": "ltr", "ar": "rtl"}

VENDORS = {
    "cisco": {"name": "Cisco", "os": "IOS / IOS-XE"},
    "huawei": {"name": "Huawei", "os": "VRP"},
    "aruba": {"name": "Aruba", "os": "AOS-S / AOS-CX"},
    "juniper": {"name": "Juniper", "os": "Junos OS"},
    "mikrotik": {"name": "MikroTik", "os": "RouterOS"},
}
CORE_VENDORS = ("cisco", "huawei", "aruba")  # her komutta zorunlu; diğerleri varsa gösterilir


def pair_ok(a, b):
    core = CORE_VENDORS
    if a in core and b in core:
        return True
    return (a in ("cisco", "huawei") and b not in core) or (a not in core and b == "cisco")


def pair_score(it, a, b):
    """Çeviri sayfasının özgün içerik miktarı (komut karakteri + satır sayısı). Düşükse 'ince içerik' riski."""
    ca, cb = it[a]["cmds"], it[b]["cmds"]
    return len(" ; ".join(ca)) + len(" ; ".join(cb)) + 10 * (len(ca) + len(cb))


def pair_noindex(it, a, b):
    """data/seo.json: pair_policy = index | auto | noindex; force_index/force_noindex ('a-b/slug'), noindex_slugs."""
    key = "{}-{}/{}".format(a, b, it["slug"])
    if key in SEO.get("force_index", []):
        return False
    if key in SEO.get("force_noindex", []) or it["slug"] in SEO.get("noindex_slugs", []):
        return True
    pol = SEO.get("pair_policy", "auto")
    if pol == "index":
        return False
    if pol == "noindex":
        return True
    same = " ; ".join(it[a]["cmds"]).strip().lower() == " ; ".join(it[b]["cmds"]).strip().lower()
    return same or pair_score(it, a, b) < int(SEO.get("pair_min_score", 80))


def analytics_cfg():
    """site.json 'analytics': {provider: plausible|umami, domain|website_id, src(optional https URL)} -> (src, script tag)."""
    a = SITECFG.get("analytics") or {}
    prov = str(a.get("provider", "")).lower()
    if prov == "plausible" and a.get("domain"):
        src = a.get("src") or "https://plausible.io/js/script.js"
        tag = '<script defer data-domain="{}" src="{}"></script>'.format(esc(a["domain"]), esc(src))
    elif prov == "umami" and a.get("website_id"):
        src = a.get("src") or "https://cloud.umami.is/script.js"
        tag = '<script defer src="{}" data-website-id="{}" data-do-not-track="true"></script>'.format(esc(src), esc(a["website_id"]))
    else:
        return "", ""
    if not src.startswith("https://"):
        log.warning("analytics.src https olmalı; atlandı")
        return "", ""
    return src, tag


def analytics_origin():
    src, _ = analytics_cfg()
    if not src:
        return ""
    u = urlparse(src)
    return "{}://{}".format(u.scheme, u.netloc)


OG_LOCALE = {"tr": "tr_TR", "en": "en_US", "ar": "ar_AR"}


def vends(it):
    return [v for v in VENDORS if it.get(v)]

CSS = """
:root{--bg:#050a0f;--fg:#e2f0ea;--mut:#8fa8a0;--bd:#16323a;--ac:#3de0ff;--ac2:#39ff9c;--code:#02060a;--codefg:#b8ffd9;--card:rgba(9,20,26,.74);--ok:#39ff9c;--err:#ff6b6b}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:16px/1.6 system-ui,-apple-system,Segoe UI,Roboto,Tahoma,sans-serif}
a{color:var(--ac)}header,main,footer{max-width:1480px;margin:0 auto;padding:0 16px}
header{display:flex;flex-wrap:wrap;gap:8px 16px;justify-content:space-between;align-items:center;padding-top:14px;padding-bottom:14px;border-bottom:1px solid var(--bd)}
header a.logo{font-weight:700;font-size:1.2rem;text-decoration:none;color:var(--fg)}
nav{display:flex;flex-wrap:wrap;gap:6px 14px;align-items:center}nav a{text-decoration:none}
.langs{display:flex;gap:8px;font-size:.85rem}.langs a[aria-current]{font-weight:700;text-decoration:underline}
.btn{display:inline-block;background:var(--ac);color:#fff;border:0;border-radius:8px;padding:8px 16px;font:inherit;cursor:pointer;text-decoration:none}
.btn.sec{background:transparent;color:var(--ac);border:1px solid var(--ac)}.btn[disabled]{opacity:.6}
nav a.btn{padding:3px 12px;color:#fff}
h1{font-size:1.7rem;line-height:1.25;margin:1.2rem 0 .4rem}h2{font-size:1.2rem;margin:1.6rem 0 .5rem}
.crumbs{font-size:.85rem;color:var(--mut);margin-top:12px}.lead{color:var(--mut)}
.grid{display:grid;gap:12px;grid-template-columns:repeat(auto-fill,minmax(260px,1fr))}
.card{background:var(--card);border:1px solid var(--bd);border-radius:10px;padding:12px 14px}.card a{font-weight:600;text-decoration:none}
.vend{border:1px solid var(--bd);border-radius:10px;margin:12px 0;overflow:hidden}
.vend h3{margin:0;padding:8px 14px;background:var(--card);font-size:1rem;display:flex;justify-content:space-between;gap:8px}
.vend h3 small{color:var(--mut);font-weight:400}
pre{margin:0;padding:12px 14px;background:var(--code);color:var(--codefg);overflow-x:auto;font:14px/1.5 ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;text-align:left}
table{width:100%;border-collapse:collapse;margin:10px 0}th,td{border:1px solid var(--bd);padding:8px 10px;text-align:start;vertical-align:top;font-size:.93rem}th{background:var(--card)}
td code{font:13px ui-monospace,Menlo,Consolas,monospace;direction:ltr;unicode-bidi:embed}
.note{border-inline-start:4px solid var(--ac);background:var(--card);padding:10px 14px;border-radius:8px;margin:14px 0}
.tag{display:inline-block;font-size:.75rem;border:1px solid var(--bd);border-radius:99px;padding:0 8px;color:var(--mut)}
.badge-live{color:var(--ok);border-color:var(--ok)}
.ad{margin:18px 0;min-height:90px}
textarea,select{width:100%;padding:9px 11px;border:1px solid var(--bd);border-radius:8px;background:var(--bg);color:var(--fg);font:inherit}
textarea{font-family:ui-monospace,Menlo,Consolas,monospace;font-size:.9rem}
select{width:auto;max-width:100%}input[type=checkbox]{width:auto}
.row{display:flex;flex-wrap:wrap;gap:8px 12px;align-items:center}.row label{margin:0}
.two{display:grid;gap:12px;grid-template-columns:1fr 1fr}@media(max-width:700px){.two{grid-template-columns:1fr}}
.checks{display:grid;gap:4px 14px;grid-template-columns:repeat(auto-fill,minmax(260px,1fr))}.chk{margin:0;font-size:.88rem}
pre .add{color:#6fdc9a}pre .del{color:#ff8a80}.sep{color:var(--mut)}
.risk{display:inline-block;border-radius:99px;padding:0 8px;font-size:.78rem;border:1px solid var(--bd)}
.risk-medium{color:#b26a00;border-color:#b26a00}.risk-high{color:var(--err);border-color:var(--err)}.risk-low,.risk-none{color:var(--ok);border-color:var(--ok)}
ul.cl{list-style:none;padding:0;margin:8px 0 0}ul.cl li{margin:4px 0}
details{margin:14px 0}summary{cursor:pointer;font-weight:600}
@media print{header,footer,.btn,nav,.langs,textarea{display:none}}
form.box,.panel{max-width:440px;background:var(--card);border:1px solid var(--bd);border-radius:12px;padding:18px;margin:16px 0}
label{display:block;margin:10px 0 4px;font-size:.9rem}
input{width:100%;padding:9px 11px;border:1px solid var(--bd);border-radius:8px;background:var(--bg);color:var(--fg);font:inherit}
.msg{margin:12px 0;padding:9px 12px;border-radius:8px;border:1px solid var(--bd)}.msg.ok{color:var(--ok);border-color:var(--ok)}.msg.err{color:var(--err);border-color:var(--err)}
.iban{font:600 1.15rem ui-monospace,Menlo,Consolas,monospace;direction:ltr;unicode-bidi:embed;word-break:break-all}
.approval-panel{max-width:none;width:100%}
footer{padding:24px 16px 40px;color:var(--mut);font-size:.85rem;border-top:1px solid var(--bd);margin-top:32px}

[hidden]{display:none!important}
.tablewrap{overflow-x:auto}
.planbar{display:flex;flex-wrap:wrap;gap:8px;align-items:center}
.badge{display:inline-block;font:700 11px ui-monospace,Menlo,Consolas,monospace;color:#031014;background:linear-gradient(135deg,var(--ac2),var(--ac));border-radius:999px;padding:2px 9px;vertical-align:middle;margin:0 6px}
.oldprice{color:var(--mut);margin-inline-end:6px}.newprice{font-size:1.6rem;color:var(--ac2)}.pricebox{font-size:1.1rem}
.cmd-card{position:relative}.fav{position:absolute;top:6px;inset-inline-end:8px;background:none;border:0;color:var(--ac2);font-size:1.15rem;cursor:pointer;padding:2px 4px;line-height:1}
.favchip{cursor:pointer;font:inherit}.favchip[aria-pressed=true]{background:rgba(57,255,156,.18);border-color:var(--ac2);color:var(--ac2)}
.support-grid{display:grid;gap:16px;grid-template-columns:repeat(auto-fit,minmax(280px,1fr))}
.support-grid .panel h2{margin-top:0}
html{background:#050a0f;color-scheme:dark}
body{background:transparent;position:relative;overflow-x:hidden}
canvas#bg-rain,canvas#bg-net{position:fixed;inset:0;width:100%;height:100%;z-index:-1;pointer-events:none}
#bg-rain{opacity:.2}#bg-net{opacity:.5}
body::before{content:"";position:fixed;inset:0;z-index:-1;pointer-events:none;background:radial-gradient(ellipse at 15% 0%,rgba(61,224,255,.10),transparent 55%),radial-gradient(ellipse at 90% 100%,rgba(57,255,156,.08),transparent 50%),repeating-linear-gradient(0deg,rgba(255,255,255,.018) 0 1px,transparent 1px 3px)}
main p,main li,main h1,main h2,main h3{text-shadow:0 0 8px rgba(5,10,15,.95)}
a:hover{text-shadow:0 0 8px rgba(61,224,255,.45)}
header{position:sticky;top:0;z-index:20;background:rgba(5,10,15,.8);-webkit-backdrop-filter:blur(10px);backdrop-filter:blur(10px)}
header a.logo{font:700 1.25rem ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;color:var(--ac2);text-shadow:0 0 12px rgba(57,255,156,.5);direction:ltr;unicode-bidi:isolate}
header a.logo::before{content:"> ";color:var(--ac)}
header a.logo::after{content:"_";animation:blink 1s steps(1) infinite}
@keyframes blink{50%{opacity:0}}
h1,h2,h3{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace}
h1{color:#eafff5}h2{color:var(--ac2)}
.btn{background:linear-gradient(135deg,var(--ac2),var(--ac));color:#031014;font-weight:700;box-shadow:0 0 0 1px rgba(57,255,156,.4),0 0 18px rgba(57,255,156,.18)}
.btn:hover{filter:brightness(1.12)}
nav a.btn{color:#031014}
.btn.sec{background:rgba(5,10,15,.6);color:var(--ac);border:1px solid var(--ac);box-shadow:none}
.btn.sec:hover{background:rgba(61,224,255,.12)}
.card{-webkit-backdrop-filter:blur(6px);backdrop-filter:blur(6px);transition:border-color .15s,box-shadow .15s}
.card:hover{border-color:var(--ac);box-shadow:0 0 0 1px rgba(61,224,255,.25),0 0 20px rgba(61,224,255,.12)}
.vend,table,.note,.panel,form.box,.msg{background:rgba(7,14,19,.74)}
th{background:rgba(12,28,36,.9)}
textarea,select,input{background:rgba(3,8,12,.88)}
.tag{background:rgba(7,14,19,.6)}
.risk-medium{color:#ffb454;border-color:#ffb454}
.hero{padding:26px 0 8px}
.hero h1{font-size:clamp(1.9rem,5.2vw,3.1rem);margin:.2rem 0 .5rem;letter-spacing:-.5px}
.hero h1::before{content:"$ ";color:var(--ac2)}
html[dir=rtl] .hero h1::before{content:""}
.term{direction:ltr;text-align:left;max-width:680px;background:rgba(2,6,9,.85);border:1px solid var(--bd);border-radius:10px;padding:12px 14px;font:15px/1.6 ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;color:var(--codefg);box-shadow:0 0 28px rgba(57,255,156,.09);min-height:52px;overflow:hidden;white-space:nowrap;margin:14px 0}
.term .tp{color:var(--ac)}.term .tc{color:#d8ffe9}
.cursor{display:inline-block;width:.6em;height:1.05em;vertical-align:text-bottom;background:var(--ac2);margin-left:3px;animation:blink 1s steps(1) infinite}
.plats{display:flex;flex-wrap:wrap;gap:8px;margin:12px 0}
.tag.plat{color:var(--ac2);border-color:rgba(57,255,156,.45)}
.stat{color:var(--mut);font:13px ui-monospace,Menlo,Consolas,monospace}
.searchbar{display:flex;gap:10px;align-items:center;margin:20px 0 10px}
.searchbar input{flex:1;font:16px ui-monospace,Menlo,Consolas,monospace;padding:12px 14px;border-radius:10px;border:1px solid var(--bd);color:var(--fg)}
.searchbar input:focus{outline:none;border-color:var(--ac2);box-shadow:0 0 0 2px rgba(57,255,156,.2)}
.chips{display:flex;flex-wrap:wrap;gap:8px;margin:10px 0 18px}
a.tag.chip{text-decoration:none;color:var(--ac)}a.tag.chip:hover{border-color:var(--ac);background:rgba(61,224,255,.1)}
.cmd-card small{display:block;color:var(--mut);font:12px ui-monospace,Menlo,Consolas,monospace;margin-top:4px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;direction:ltr;text-align:left}
section.cat h2 .tag{font-size:.7rem;vertical-align:middle}

/* Premium command-hub landing page */
.hero-modern{display:grid;grid-template-columns:1.05fr .95fr;gap:18px;align-items:center;min-height:320px;margin:8px 0 20px;padding:32px 5%;border:1px solid rgba(40,160,255,.4);border-radius:22px;overflow:hidden;background:radial-gradient(ellipse at 78% 45%,rgba(0,125,255,.24),transparent 43%),linear-gradient(112deg,rgba(3,13,32,.98),rgba(5,23,52,.94) 55%,rgba(8,17,49,.98));box-shadow:0 22px 70px rgba(0,35,90,.24)}
.hero-modern:before{content:"";position:absolute;inset:0;pointer-events:none;background-image:linear-gradient(rgba(57,169,255,.07) 1px,transparent 1px),linear-gradient(90deg,rgba(57,169,255,.07) 1px,transparent 1px);background-size:34px 34px}
.hero-copy,.hero-visual,.hero-search,.hero-bottom{position:relative;z-index:1}.hero-modern .eyebrow,.eyebrow{font:700 .72rem ui-monospace,monospace;letter-spacing:.15em;color:#4ccfff}
.hero-modern h1{font-size:clamp(2.7rem,6vw,5.2rem);line-height:1.02;margin:12px 0;color:#f4f9ff;letter-spacing:-.055em}.hero-modern h1:before{content:none}
.hero-modern .lead{max-width:600px;color:#d2e5fa;font-size:1.12rem}.hero-features{display:flex;flex-wrap:wrap;gap:8px;margin-top:22px}
.hero-features span{border:1px solid rgba(83,174,255,.3);border-radius:99px;padding:7px 12px;background:rgba(2,20,46,.65);color:#e3f2ff;font-size:.82rem}
.hero-visual{min-height:220px;display:flex;align-items:center;justify-content:center;isolation:isolate}
.server-stack{position:relative;z-index:2;width:150px;padding:14px;border:1px solid #25baff;border-radius:16px;background:linear-gradient(145deg,rgba(8,64,120,.95),rgba(4,17,48,.96));box-shadow:0 0 45px rgba(0,148,255,.42),inset 0 0 22px rgba(52,177,255,.18)}
.server-stack i{display:block;height:35px;margin:7px 0;border:1px solid rgba(85,195,255,.7);border-radius:7px;background:linear-gradient(90deg,rgba(20,112,194,.7),rgba(6,31,72,.9));position:relative}
.server-stack i:after{content:"•••";position:absolute;right:10px;top:3px;color:#4ee0ff;letter-spacing:4px}
.orbit{position:absolute;border:1px solid rgba(36,180,255,.48);border-radius:50%;width:310px;height:150px;transform:rotate(-25deg);animation:orbitPulse 6s ease-in-out infinite}
.orbit-two{width:360px;height:190px;transform:rotate(35deg);border-color:rgba(120,89,255,.38);animation-delay:-3s}
.node{position:absolute;z-index:3;display:grid;place-items:center;width:43px;height:43px;border:1px solid #43caff;border-radius:50%;background:#071d42;color:#73ddff;box-shadow:0 0 22px rgba(0,157,255,.45)}
.node-a{top:12%;left:23%}.node-b{right:16%;top:22%}.node-c{bottom:12%;right:25%}.visual-caption{position:absolute;bottom:0;font:10px ui-monospace,monospace;letter-spacing:.15em;color:#79caff}
@keyframes orbitPulse{0%,100%{opacity:.45;filter:brightness(.85)}50%{opacity:1;filter:brightness(1.4)}}
.hero-search{grid-column:1/-1;margin-top:6px}.hero-search .searchbar{margin:0 auto;max-width:1020px;padding:7px;border:1px solid #16baff;border-radius:15px;background:rgba(2,12,30,.9);box-shadow:0 0 28px rgba(0,156,255,.2)}
.hero-search .searchbar input{flex:1;border:0;background:transparent;color:#f1f8ff}.hero-search .search-icon{font-size:1.6rem;color:#29c7ff;padding:0 8px}
.search-action{padding:9px 17px;border-radius:10px;background:linear-gradient(135deg,#13a9ff,#1265f4);color:white;font-weight:700;white-space:nowrap}.hero-search #cnt{display:none}
.hero-bottom{grid-column:1/-1;display:flex;justify-content:space-between;gap:16px;align-items:center;flex-wrap:wrap}.hero-bottom .term{margin:0;max-width:460px;min-height:42px;padding:8px 12px;font-size:12px}.hero-bottom .plats{margin:0}
.architecture-layout{display:grid;grid-template-columns:1fr 1fr;gap:20px;margin:18px 0}
.architecture-group{margin:0;border:1px solid rgba(34,151,255,.68);border-radius:18px;background:linear-gradient(145deg,rgba(5,28,62,.97),rgba(5,17,42,.97));overflow:hidden;box-shadow:0 16px 42px rgba(0,20,55,.2)}
.dc-panel{border-color:rgba(157,92,255,.72);background:linear-gradient(145deg,rgba(34,20,75,.97),rgba(13,14,48,.98))}
.architecture-heading{display:flex;align-items:center;gap:15px;padding:20px 22px 13px}.architecture-icon{display:grid;place-items:center;width:54px;height:54px;flex:0 0 54px;border-radius:15px;background:rgba(18,147,255,.15);color:#39baff;font-size:2rem}
.dc-panel .architecture-icon{background:rgba(156,91,255,.18);color:#a77bff}.architecture-heading>div{min-width:0;flex:1}.architecture-heading .arch-title{margin:0;color:#f1f7ff;font-size:1.32rem}.architecture-heading p{margin:2px 0 0;color:#c1d6ef;font-size:.87rem}
.arch-total{border:1px solid rgba(64,177,255,.4);border-radius:99px;padding:6px 11px;color:#eaf7ff;font-size:.76rem;white-space:nowrap}.dc-panel .arch-total{border-color:rgba(168,115,255,.45)}
.architecture-content.category-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:9px;padding:8px 16px 17px}
.category-fold{margin:0;border:1px solid rgba(89,160,219,.28);border-radius:11px;background:rgba(4,19,45,.58);overflow:hidden;min-width:0}.dc-panel .category-fold{border-color:rgba(160,122,255,.28);background:rgba(14,12,48,.58)}
.category-fold>summary{min-height:58px;padding:10px 12px;color:#f0f6ff;gap:7px}.category-name{font-size:.88rem;font-weight:650}.category-count{font-size:.68rem;color:#8fcaff;white-space:nowrap}.dc-panel .category-count{color:#c3a7ff}
.category-fold .cat{padding:0 10px 10px}.category-fold .cat .grid{grid-template-columns:1fr;gap:7px}.category-fold .cmd-card{background:rgba(3,12,29,.85);padding:9px 11px}
.topology-section{margin:18px 0;padding:18px 20px;border:1px solid rgba(0,204,184,.65);border-radius:17px;background:linear-gradient(100deg,rgba(3,44,53,.96),rgba(4,27,49,.96))}
.topology-heading{display:flex;justify-content:space-between;align-items:center;gap:14px;margin-bottom:13px}.topology-heading h2{margin:2px 0;color:#f0fffd}.topology-heading p{margin:0;color:#a8d5d5;font-size:.84rem}
.topology-grid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px}.topology-card{min-width:0;border:1px solid rgba(0,205,196,.35);border-radius:12px;padding:12px;background:rgba(1,20,38,.58);text-align:center}
.topology-symbol{font-size:1.5rem;color:#27d9d1}.topology-card h3{font-size:.86rem;color:#efffff;margin:5px 0}.topology-card pre{padding:8px;background:transparent;color:#9ee9ee;font-size:10px;white-space:pre-wrap;overflow-wrap:anywhere}
.home-stats{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;margin:18px 0 30px}.home-stats>div{display:flex;align-items:center;gap:12px;padding:15px;border:1px solid rgba(75,148,213,.3);border-radius:13px;background:rgba(5,18,42,.9)}
.home-stats strong{font-size:1.45rem;color:#45c5ff}.home-stats span{font-size:.78rem;color:#c4d9ef}
html[data-theme=light] .hero-modern{background:linear-gradient(112deg,rgba(232,246,252,.98),rgba(220,239,250,.97) 55%,rgba(237,233,255,.97));border-color:rgba(20,125,174,.28);box-shadow:0 18px 50px rgba(20,85,115,.12)}
html[data-theme=light] .hero-modern h1{color:#102e43}html[data-theme=light] .hero-modern .lead{color:#34576b}html[data-theme=light] .hero-modern .eyebrow{color:#087ca5}
html[data-theme=light] .hero-features span{background:rgba(255,255,255,.75);color:#17475d;border-color:rgba(31,125,160,.2)}html[data-theme=light] .hero-search .searchbar{background:rgba(255,255,255,.96);box-shadow:0 8px 28px rgba(0,100,145,.1)}html[data-theme=light] .hero-search .searchbar input{color:#15384a}
html[data-theme=light] .architecture-group{background:linear-gradient(145deg,rgba(235,248,255,.98),rgba(225,241,252,.98));border-color:rgba(16,127,189,.35)}html[data-theme=light] .dc-panel{background:linear-gradient(145deg,rgba(245,239,255,.98),rgba(235,231,252,.98));border-color:rgba(130,87,206,.36)}
html[data-theme=light] .architecture-heading .arch-title,html[data-theme=light] .category-fold>summary,html[data-theme=light] .topology-heading h2,html[data-theme=light] .topology-card h3{color:#17364a}
html[data-theme=light] .architecture-heading p,html[data-theme=light] .topology-heading p{color:#486579}html[data-theme=light] .category-fold,html[data-theme=light] .dc-panel .category-fold{background:rgba(255,255,255,.78);border-color:rgba(66,130,166,.22)}
html[data-theme=light] .category-count{color:#08749a}html[data-theme=light] .category-fold .cmd-card{background:#fff}
html[data-theme=light] .topology-section{background:linear-gradient(100deg,rgba(226,249,247,.98),rgba(231,244,252,.98));border-color:rgba(0,145,135,.32)}html[data-theme=light] .topology-card{background:rgba(255,255,255,.8);border-color:rgba(0,145,135,.24)}html[data-theme=light] .topology-card pre{color:#245e70}
html[data-theme=light] .home-stats>div{background:rgba(255,255,255,.88);border-color:rgba(55,125,158,.2)}html[data-theme=light] .home-stats span{color:#456477}
@media(max-width:900px){.architecture-layout{grid-template-columns:1fr}.topology-grid{grid-template-columns:repeat(2,minmax(0,1fr))}.hero-modern{grid-template-columns:1fr}.hero-visual{min-height:190px}}
@media(max-width:600px){header,main,footer{padding-left:12px;padding-right:12px}.hero-modern{padding:24px 16px;min-height:0}.hero-modern h1{font-size:2.5rem}.hero-visual{min-height:155px}.orbit{width:230px;height:120px}.orbit-two{width:260px;height:145px}.hero-bottom{align-items:flex-start}.hero-bottom .term{width:100%;max-width:none}.hero-features span{font-size:.72rem}.hero-search .searchbar{gap:4px}.search-action{display:none}.architecture-heading{padding:16px 14px 10px;gap:10px}.architecture-icon{width:42px;height:42px;flex-basis:42px;font-size:1.5rem}.architecture-heading .arch-title{font-size:1rem}.arch-total{font-size:.65rem;padding:5px 7px}.architecture-content.category-grid{padding:7px 10px 12px;gap:7px}.category-fold>summary{min-height:54px;padding:9px}.category-name{font-size:.78rem}.category-count{font-size:.62rem}.topology-section{padding:14px 12px}.topology-grid{grid-template-columns:1fr 1fr;gap:7px}.topology-card{padding:9px 6px}.topology-card h3{font-size:.75rem}.topology-card pre{font-size:9px}.home-stats{grid-template-columns:1fr 1fr;gap:8px}.home-stats>div{padding:11px;gap:7px}.home-stats strong{font-size:1.1rem}.home-stats span{font-size:.68rem}}

/* Compact homepage navigation: progressive disclosure */
.architecture-group{margin:14px 0;border:1px solid var(--bd);border-radius:14px;background:var(--card);overflow:hidden}
.architecture-group>summary{display:flex;align-items:center;justify-content:space-between;gap:12px;padding:15px 17px;list-style:none}
.architecture-group>summary::-webkit-details-marker,.category-fold>summary::-webkit-details-marker,.topology-fold>summary::-webkit-details-marker{display:none}
.architecture-group>summary::after,.category-fold>summary::after,.topology-fold>summary::after{content:'+';color:var(--ac2);font:700 1.25rem ui-monospace,monospace}
.architecture-group[open]>summary::after,.category-fold[open]>summary::after,.topology-fold[open]>summary::after{content:'−'}
.arch-title{font:700 1.05rem ui-monospace,monospace;color:var(--ac2)}
.arch-meta{font-size:.78rem;color:var(--mut);text-align:end}
.architecture-content{padding:0 14px 14px}
.category-fold{margin:9px 0;border:1px solid var(--bd);border-radius:10px;background:rgba(5,10,15,.24);overflow:hidden}
.category-fold>summary,.topology-fold>summary{display:flex;justify-content:space-between;align-items:center;gap:10px;padding:11px 13px;list-style:none}
.category-fold .cat{padding:0 12px 12px}
.category-fold .cat .grid{gap:8px;grid-template-columns:repeat(auto-fill,minmax(220px,1fr))}
.category-fold .cmd-card{padding:9px 11px}
.topology-fold{margin:10px 0 14px;border:1px dashed var(--bd);border-radius:10px;padding:0 10px 8px}
.topology-fold>summary{padding:10px 2px}
.topology-fold>p{margin:0 2px 8px}
@media(max-width:600px){.architecture-group>summary{align-items:flex-start;flex-direction:column}.arch-meta{text-align:start}.architecture-content{padding:0 8px 10px}.category-fold .cat .grid{grid-template-columns:1fr}}

@media(prefers-reduced-motion:reduce){*,*::before,*::after{animation:none!important;transition:none!important}}
.hbtn{background:transparent;border:1px solid var(--bd);color:var(--ac);border-radius:8px;padding:2px 9px;font:inherit;cursor:pointer;line-height:1.5}
.hbtn:hover{border-color:var(--ac)}
nav{align-items:center}
#qs-ov{position:fixed;inset:0;z-index:100;background:rgba(2,6,9,.72);display:flex;align-items:flex-start;justify-content:center;padding:10vh 12px 0}
#qs-box{width:100%;max-width:620px;background:var(--bg);border:1px solid var(--ac);border-radius:12px;box-shadow:0 0 30px rgba(61,224,255,.25);overflow:hidden}
#qs-in{width:100%;border:0;border-bottom:1px solid var(--bd);border-radius:0;padding:14px 16px;font:16px ui-monospace,Menlo,Consolas,monospace;background:transparent;color:var(--fg)}
#qs-in:focus{outline:none}
#qs-list{list-style:none;margin:0;padding:0;max-height:55vh;overflow-y:auto}
#qs-list li a{display:block;padding:9px 16px;text-decoration:none;color:var(--fg);border-bottom:1px solid var(--bd)}
#qs-list li a small{display:block;color:var(--mut);font:12px ui-monospace,Menlo,Consolas,monospace;direction:ltr;text-align:left;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
#qs-list li.on a,#qs-list li a:hover{background:rgba(61,224,255,.14)}
#qs-hint{padding:7px 16px;color:var(--mut);font-size:.78rem}
.as-box textarea{min-height:90px}
.as-step{margin:18px 0}.as-step h3{margin:0 0 6px;font-size:1rem;color:var(--ac2)}
.as-grid{display:grid;gap:10px;grid-template-columns:repeat(auto-fit,minmax(230px,1fr))}
.as-grid .vend{margin:0}
.cheat-tools{display:flex;flex-wrap:wrap;gap:10px 16px;align-items:center;margin:12px 0}
.cheat-tools label{display:inline-flex;gap:6px;align-items:center;margin:0}
table.cheat td,table.cheat th{font-size:.85rem}table.cheat td code{white-space:pre-wrap;word-break:break-word}
.com-item{background:var(--card);border:1px solid var(--bd);border-radius:10px;padding:12px 14px;margin:12px 0}
.com-item h3{margin:0 0 4px}.com-item pre{margin:8px 0;border-radius:6px}
form.wide{max-width:640px}
html[data-theme=light]{--bg:#f3f7f9;--fg:#0e2230;--mut:#4a6472;--bd:#c3d4db;--ac:#0b6fa0;--ac2:#0a7a4a;--card:rgba(255,255,255,.9);--ok:#0a7a4a;--err:#c62828;color-scheme:light;background:#f3f7f9}
html[data-theme=light] body::before{display:none}
html[data-theme=light] header{background:rgba(243,247,249,.9)}
html[data-theme=light] header a.logo{text-shadow:none}
html[data-theme=light] main p,html[data-theme=light] main li,html[data-theme=light] main h1,html[data-theme=light] main h2,html[data-theme=light] main h3,html[data-theme=light] a:hover{text-shadow:none}
html[data-theme=light] h1{color:#0a1a24}
html[data-theme=light] .vend,html[data-theme=light] table,html[data-theme=light] .note,html[data-theme=light] .panel,html[data-theme=light] form.box,html[data-theme=light] .msg,html[data-theme=light] .tag,html[data-theme=light] .card{background:rgba(255,255,255,.92)}
html[data-theme=light] th{background:#e3edf1}
html[data-theme=light] textarea,html[data-theme=light] select,html[data-theme=light] input{background:#fff;color:var(--fg)}
html[data-theme=light] .btn,html[data-theme=light] nav a.btn{color:#fff;box-shadow:none}
html[data-theme=light] .btn.sec{background:#fff;color:var(--ac)}
html[data-theme=light] .newprice{color:var(--ac2)}
html[data-theme=light] #qs-ov{background:rgba(20,40,55,.45)}
html[data-theme=light] .risk-medium{color:#a85d00;border-color:#a85d00}
@media print{header,footer,.cheat-tools,#qs-ov{display:none!important}table.cheat{font-size:9pt}table.cheat td,table.cheat th{border-color:#999!important;color:#000!important}@page{size:A4 landscape;margin:10mm}}

@media print{html,body{background:#fff!important;color:#000!important}canvas,body::before{display:none!important}.card,.vend,table,.note,.panel{background:#fff!important}}
/* Light theme: subtle network and cybersecurity visual identity. */
html[data-theme=light] body{background:transparent}
html[data-theme=light] body::before{
 display:block;opacity:1;
 background-image:
 radial-gradient(circle at 12% 18%,rgba(0,145,190,.12) 0 1.5px,transparent 2px),
 radial-gradient(circle at 82% 26%,rgba(0,135,105,.11) 0 1.5px,transparent 2px),
 radial-gradient(ellipse at 8% 5%,rgba(0,153,204,.12),transparent 38%),
 radial-gradient(ellipse at 92% 88%,rgba(0,145,110,.10),transparent 42%),
 linear-gradient(rgba(25,105,135,.045) 1px,transparent 1px),
 linear-gradient(90deg,rgba(25,105,135,.045) 1px,transparent 1px),
 repeating-linear-gradient(135deg,transparent 0 74px,rgba(18,125,155,.035) 75px 76px,transparent 77px 150px);
 background-size:34px 34px,42px 42px,auto,auto,32px 32px,32px 32px,auto;
 background-position:0 0,18px 12px,0 0,0 0,center top,center top,center top;
}
html[data-theme=light] header{background:rgba(246,250,252,.88);border-bottom-color:rgba(72,126,148,.24);box-shadow:0 8px 28px rgba(18,65,85,.055)}
html[data-theme=light] header a.logo{color:#087b78}
html[data-theme=light] header a.logo::before{color:#087fae}
html[data-theme=light] h1{color:#102d3c}
html[data-theme=light] h2{color:#087b78}
html[data-theme=light] .lead{color:#496574}
html[data-theme=light] .panel,html[data-theme=light] .card,html[data-theme=light] .vend,html[data-theme=light] .note,html[data-theme=light] form.box{
 background:rgba(255,255,255,.82);border-color:rgba(77,132,153,.24);
 box-shadow:0 12px 32px rgba(23,67,86,.065);-webkit-backdrop-filter:blur(9px);backdrop-filter:blur(9px);
}
html[data-theme=light] .panel{border-radius:14px}
html[data-theme=light] .panel h2{color:#087b78}
html[data-theme=light] .btn{background:linear-gradient(135deg,#087d83,#087eae);color:#fff;box-shadow:0 5px 16px rgba(0,112,145,.17)}
html[data-theme=light] .btn.sec{background:rgba(255,255,255,.8);color:#08749a;border-color:#72a9bd}
html[data-theme=light] a{color:#08749a}
html[data-theme=light] a:hover{color:#075b79}
html[data-theme=light] .support-grid .panel{min-height:190px}
html[data-theme=light] .tag{background:rgba(244,250,252,.9)}
@media(prefers-reduced-motion:no-preference){
 html[data-theme=light] .panel,html[data-theme=light] .card{transition:transform .18s ease,box-shadow .18s ease,border-color .18s ease}
 html[data-theme=light] .panel:hover,html[data-theme=light] .card:hover{transform:translateY(-2px);border-color:rgba(0,125,155,.42);box-shadow:0 16px 36px rgba(23,67,86,.11)}
}
/* Light theme: keep the live network canvas running with a readable light palette. */
html[data-theme=light] canvas#bg-rain,html[data-theme=light] canvas#bg-net{display:block!important;z-index:-1;pointer-events:none}
html[data-theme=light] #bg-rain{opacity:.13}
html[data-theme=light] #bg-net{opacity:.48}


"""

NAV_SWAP_JS = (
    "try{var k=Object.keys(localStorage).filter(function(x){return /^sb-.*-auth-token$/.test(x)});"
    "if(k.length){var l=document.getElementById('nav-login'),s=document.getElementById('nav-signup');"
    "if(l){l.href=l.getAttribute('data-acc-href');l.textContent=l.getAttribute('data-acc-text');}"
    "if(s){s.style.display='none';}}}catch(e){}"
)

AUTH_JS = """
(function(){
var C=__CFG__;
var box=document.getElementById('msg');
function show(t,ok){box.textContent=t;box.className='msg '+(ok?'ok':'err');box.hidden=false;}
var f=document.getElementById('f');
if(!C.url||!C.key||!window.supabase){show(C.t.auth_unavailable,false);if(f){f.hidden=true;}return;}
var sb=window.supabase.createClient(C.url,C.key);
function val(id){var e=document.getElementById(id);return e?e.value:'';}
if(C.kind==='signup'){
  f.addEventListener('submit',function(e){
    e.preventDefault();
    var b=document.getElementById('btn');b.disabled=true;box.hidden=true;
    sb.auth.signUp({email:val('email').trim(),password:val('password'),
      options:{data:{display_name:val('name').trim(),lang:C.lang},emailRedirectTo:location.origin+C.loginPath}
    }).then(function(r){
      b.disabled=false;
      if(r.error){show(r.error.message||C.t.generic_err,false);return;}
      show(C.t.signup_ok,true);f.reset();
    }).catch(function(){b.disabled=false;show(C.t.generic_err,false);});
  });
}
if(C.kind==='login'){
  f.addEventListener('submit',function(e){
    e.preventDefault();
    var b=document.getElementById('btn');b.disabled=true;box.hidden=true;
    sb.auth.signInWithPassword({email:val('email').trim(),password:val('password')}).then(function(r){
      b.disabled=false;
      if(r.error){show(/invalid/i.test(r.error.message||'')?C.t.login_err:(r.error.message||C.t.generic_err),false);return;}
      location.href=C.accountPath;
    }).catch(function(){b.disabled=false;show(C.t.generic_err,false);});
  });
}
if(C.kind==='forgot'){
  f.addEventListener('submit',function(e){
    e.preventDefault();
    var b=document.getElementById('btn');b.disabled=true;box.hidden=true;
    sb.auth.resetPasswordForEmail(val('email').trim(),{redirectTo:location.origin+C.resetPath}).then(function(){
      b.disabled=false;show(C.t.forgot_ok,true);
    }).catch(function(){b.disabled=false;show(C.t.forgot_ok,true);});
  });
}
if(C.kind==='reset'){
  var ready=false;
  function openForm(){ready=true;f.hidden=false;}
  sb.auth.onAuthStateChange(function(ev){if(ev==='PASSWORD_RECOVERY'||ev==='SIGNED_IN'){openForm();}});
  sb.auth.getSession().then(function(r){if(r.data&&r.data.session){openForm();}});
  setTimeout(function(){if(!ready){show(C.t.reset_bad,false);}},2500);
  f.addEventListener('submit',function(e){
    e.preventDefault();
    var pw=val('password');if(pw.length<8){show(C.t.reset_short,false);return;}
    var b=document.getElementById('btn');b.disabled=true;box.hidden=true;
    sb.auth.updateUser({password:pw}).then(function(r){
      b.disabled=false;
      if(r.error){show(r.error.message||C.t.generic_err,false);return;}
      show(C.t.reset_ok,true);f.hidden=true;
      setTimeout(function(){location.href=C.loginPath;},1800);
    }).catch(function(){b.disabled=false;show(C.t.generic_err,false);});
  });
}
if(C.kind==='account'){
  var info=document.getElementById('info');
  sb.auth.getSession().then(function(r){
    var s=r.data&&r.data.session;
    if(!s){location.href=C.loginPath;return;}
    document.getElementById('acc-email').textContent=s.user.email||'';
    document.getElementById('acc-name').textContent=(s.user.user_metadata&&s.user.user_metadata.display_name)||'';
    info.hidden=false;
    sb.from('profiles').select('display_name,is_premium,premium_until').eq('id',s.user.id).maybeSingle().then(function(p){
      var d=p.data||{};
      if(d.display_name){document.getElementById('acc-name').textContent=d.display_name;}
      var until=d.premium_until?new Date(d.premium_until):null;
      var pro=!!d.is_premium&&(!until||until>new Date());
      document.getElementById('acc-plan').textContent=pro?C.t.acc_plan_pro:C.t.acc_plan_free;
      if(pro&&until){
        document.getElementById('acc-until').textContent=until.toLocaleDateString(C.lang==='tr'?'tr-TR':(C.lang==='ar'?'ar':'en-GB'));
        document.getElementById('acc-until-row').hidden=false;
      }
      document.getElementById('acc-up').hidden=pro;
      document.getElementById('acc-mg').hidden=!pro;
    }).catch(function(){document.getElementById('acc-plan').textContent=C.t.acc_plan_free;});
  }).catch(function(){show(C.t.generic_err,false);});
  document.getElementById('logout').addEventListener('click',function(){
    sb.auth.signOut().then(function(){location.href=C.loginPath;});
  });
}
})();
"""

ROOT_JS = (
    "var l=(navigator.language||'tr').toLowerCase();"
    "var t=l.indexOf('ar')===0?'ar':(l.indexOf('en')===0?'en':'tr');"
    "location.replace('__BASE__/'+t+'/');"
)

I18N = {}
SITECFG = {}
PROJECTS = []
LAB = []
SEO = {}
NOINDEX_PATHS = set()  # sitemap dışı bırakılacak (noindex) yollar, dilden bağımsız


def esc(s):
    return html.escape(str(s), quote=True)


def slugify(s):
    tr = str.maketrans("çğıöşüÇĞİÖŞÜ", "cgiosuCGIOSU")
    s = s.translate(tr).lower()
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")


def T(lang, key, **kw):
    s = I18N["ui"][lang][key]
    return s.format(**kw) if kw else s


def lurl(lang, path=""):
    return "{}/{}/{}".format(BASE_PATH, lang, path)


def full(path):
    return "{}/{}".format(BASE_URL, path.lstrip("/"))


def item_title(it, lang):
    return it["title"] if lang == "tr" else I18N["items"][it["slug"]][lang]["title"]


def item_note(it, lang):
    return it["note"] if lang == "tr" else I18N["items"][it["slug"]][lang]["note"]


def cat_name(cat, lang):
    return cat if lang == "tr" else I18N["cats"][cat][lang]


def code_block(cmds):
    return '<pre dir="ltr"><code>' + esc("\n".join(cmds)) + "</code></pre>"


def ad_slot():
    return '<div class="ad" aria-hidden="true"></div>' if ADSENSE else ""


def load_json(name):
    try:
        return json.loads((DATA / name).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        log.error("%s okunamadı: %s", name, e)
        sys.exit(1)


def load():
    global I18N, SITECFG, PROJECTS, LAB, SEO
    items = load_json("commands.json")
    for f in sorted(DATA.glob("commands_*.json")):
        items += load_json(f.name)
    enrich = {}
    for f in sorted(DATA.glob("enrich_*.json")):
        enrich.update(load_json(f.name))
    for it in items:
        e = enrich.get(it["slug"])
        if not e:
            log.error("enrich verisi eksik: %s", it["slug"])
            sys.exit(1)
        for v in ("juniper", "mikrotik"):
            if e.get(v):
                it[v] = e[v]
        it["details"] = e["details"]
        for lang in LANGS:
            d = it["details"].get(lang) or {}
            if not (d.get("params") and d.get("example") and d.get("mistakes")):
                log.error("detay eksik: %s/%s", it["slug"], lang)
                sys.exit(1)
    I18N = load_json("i18n.json")
    for f in sorted(DATA.glob("i18n_*.json")):
        ex = load_json(f.name)
        I18N["cats"].update(ex.get("cats", {}))
        I18N["items"].update(ex.get("items", {}))
        for lang in LANGS:
            I18N["ui"][lang].update(ex.get("ui", {}).get(lang, {}))
    extra = load_json("tools_i18n.json")
    for lang in LANGS:
        I18N["ui"][lang].update(extra["ui"][lang])
    prem = load_json("premium_i18n.json")
    for lang in LANGS:
        I18N["ui"][lang].update(prem["ui"][lang])
    LAB = load_json("lab.json")
    for sc in LAB:
        for k in ("id", "vendor", "cmd", "output", "title", "question", "answer"):
            if k not in sc:
                log.error("lab.json eksik alan: %s", sc.get("id"))
                sys.exit(1)
        for k in ("title", "question", "answer"):
            for lang in LANGS:
                if not sc[k].get(lang):
                    log.error("lab.json çeviri eksik: %s/%s/%s", sc["id"], k, lang)
                    sys.exit(1)
    SITECFG = load_json("site.json")
    SEO = load_json("seo.json") if (DATA / "seo.json").exists() else {}
    PROJECTS = load_json("projects.json")

    base_keys = set(I18N["ui"]["tr"])
    for lang in LANGS:
        missing = base_keys ^ set(I18N["ui"][lang])
        if missing:
            log.error("UI anahtarı uyuşmazlığı (%s): %s", lang, sorted(missing))
            sys.exit(1)

    seen = set()
    for it in items:
        for k in ("slug", "title", "cat", "note", *CORE_VENDORS):
            if k not in it:
                log.error("Eksik alan %s: %s", k, it.get("slug"))
                sys.exit(1)
        for v in vends(it):
            if not it[v].get("cmds"):
                log.error("Boş komut: %s/%s", it["slug"], v)
                sys.exit(1)
        if it["slug"] in seen:
            log.error("Tekrarlı slug: %s", it["slug"])
            sys.exit(1)
        seen.add(it["slug"])
        tr = I18N["items"].get(it["slug"], {})
        for lang in ("en", "ar"):
            if not tr.get(lang, {}).get("title") or not tr.get(lang, {}).get("note"):
                log.error("Çeviri eksik: %s/%s", it["slug"], lang)
                sys.exit(1)
        for lang in ("en", "ar"):
            if lang not in I18N["cats"].get(it["cat"], {}):
                log.error("Kategori çevirisi eksik: %s/%s", it["cat"], lang)
                sys.exit(1)
    return items


def write(path, content):
    p = OUT / path
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding="utf-8")


def header(lang, path):
    t = lambda k: esc(T(lang, k))
    langs = "".join(
        '<a href="{}" hreflang="{}" lang="{}"{}>{}</a>'.format(
            lurl(l, path), l, l, " aria-current=\"true\"" if l == lang else "", LANG_NAMES[l]
        )
        for l in LANGS
    )
    return (
        '<header><a class="logo" href="{home}">{site}</a>'
        "<nav>"
        '<a href="{home}">{n_home}</a>'
        '<a href="{tools}">{n_tools}</a>'
        '<a href="{products}">{n_products}</a>'
        '<a href="{prem}">{n_prem}</a>'
        '<a href="{proj}">{n_proj}</a>'
        '<a href="{asst}">{n_asst}</a>'
        '<a href="{cheat}">{n_cheat}</a>'
        '<a href="{comm}">{n_comm}</a>'
        '<a href="{sup}">{n_sup}</a>'
        '<a id="nav-login" href="{login}" data-acc-href="{acc}" data-acc-text="{acc_t}">{n_login}</a>'
        '<a id="nav-signup" class="btn" href="{signup}">{n_signup}</a>'
        '<button class="hbtn" id="qs-open" type="button" aria-label="{n_srch}" title="{n_srch}">🔍</button>'
        '<button class="hbtn" id="theme-btn" type="button" aria-label="{n_theme}" title="{n_theme}">🌓</button>'
        '</nav><div class="langs">{langs}</div></header>'
    ).format(
        home=lurl(lang), site=esc(SITE), n_home=t("nav_home"),
        tools=lurl(lang, "tools/"), n_tools=t("nav_tools"),
        products=lurl(lang, "products/network-command-packs/"),
        n_products=("Ürünler" if lang == "tr" else "Products"),
        prem=lurl(lang, "premium/"), n_prem=t("pg_nav"),
        proj=lurl(lang, "projects/"), n_proj=t("nav_projects"),
        sup=lurl(lang, "support/"), n_sup=t("nav_support"),
        login=lurl(lang, "login/"), acc=lurl(lang, "account/"), acc_t=t("nav_account"),
        n_login=t("nav_login"), signup=lurl(lang, "signup/"), n_signup=t("nav_signup"),
        langs=langs,
        asst=lurl(lang, "assistant/"), n_asst=t("nav_assistant"),
        cheat=lurl(lang, "cheatsheet/"), n_cheat=t("nav_cheat"),
        comm=lurl(lang, "community/"), n_comm=t("nav_community"),
        n_srch=t("search_btn"), n_theme=t("theme_btn"),
    )


def csp():
    ads = ""
    if ADSENSE:
        ads = " https://pagead2.googlesyndication.com https://*.google.com https://*.googlesyndication.com https://*.doubleclick.net https://*.googleadservices.com"
    sup = SITECFG.get("supabase_url", "")
    an = (" " + analytics_origin()) if analytics_origin() else ""
    return (
        "default-src 'self'; script-src 'self' 'unsafe-inline' blob:" + ads + an + "; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data: blob:" + (" https:" if ADSENSE else "") + "; font-src 'self' data:; connect-src 'self' " + sup + " " + sup.replace("https://", "wss://") + ads + an + "; "
        + ("frame-src" + ads + "; " if ADSENSE else "") + "object-src 'none'; base-uri 'self'; form-action 'self'"
    )


HEAD_JS = (
    "try{var t=localStorage.getItem('netcmd.theme');if(t==='light'||t==='dark')document.documentElement.setAttribute('data-theme',t);}catch(e){}"
    "try{if(window.top!==window.self){window.top.location=window.self.location;}}catch(e){document.documentElement.style.display='none';}"
)


def page(lang, title, desc, path, body, jsonld=None, noindex=False, head_extra="", script=""):
    canonical = full("{}/{}".format(lang, path))
    alts = ""
    for l in LANGS:
        alts += '<link rel="alternate" hreflang="{}" href="{}">'.format(l, esc(full("{}/{}".format(l, path))))
    alts += '<link rel="alternate" hreflang="x-default" href="{}">'.format(esc(full("tr/" + path)))
    ads = (
        '<script async src="https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js?client={}" crossorigin="anonymous"></script>'.format(esc(ADSENSE))
        if ADSENSE
        else ""
    )
    ld = '<script type="application/ld+json">{}</script>'.format(json.dumps(jsonld, ensure_ascii=False)) if jsonld else ""
    robots = '<meta name="robots" content="noindex,follow">' if noindex else ""
    ogi = full("assets/og.png")
    head_extra = (
        '<meta property="og:site_name" content="{s}"><meta property="og:locale" content="{loc}">'
        '<meta property="og:image" content="{i}"><meta property="og:image:type" content="image/png">'
        '<meta property="og:image:width" content="1200"><meta property="og:image:height" content="630">'
        '<meta property="og:image:alt" content="{s} — Cisco · Huawei · Aruba">'
        '<meta name="twitter:card" content="summary_large_image"><meta name="twitter:title" content="{t}">'
        '<meta name="twitter:description" content="{d}"><meta name="twitter:image" content="{i}">'
    ).format(s=esc(SITE), loc=OG_LOCALE.get(lang, "en_US"), i=esc(ogi), t=esc(title), d=esc(desc)) + analytics_cfg()[1] + head_extra
    return (
        '<!doctype html>\n<html lang="{lang}" dir="{dir}"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        "<title>{title}</title>"
        '<meta name="description" content="{desc}">{robots}'
        '<link rel="canonical" href="{canon}">{alts}'
        '<meta property="og:title" content="{title}"><meta property="og:description" content="{desc}">'
        '<meta property="og:type" content="article"><meta property="og:url" content="{canon}">'
        '<meta name="theme-color" content="#050a0f">'
        '<meta http-equiv="Content-Security-Policy" content="{csp}"><meta name="referrer" content="strict-origin-when-cross-origin">'
        "<script>{headjs}</script>"
        '<link rel="stylesheet" href="{base}/assets/site.css?v={today}">'
        "{ads}{ld}{head_extra}</head><body>"
        '<canvas id="bg-rain" aria-hidden="true"></canvas><canvas id="bg-net" aria-hidden="true"></canvas>'
        "{header}<main>{body}</main>"
        "<footer>{site} · {footer} {upd}: {today}<br>{flinks}</footer>"
        "<script>{nav_js}</script>{script}{bgjs}</body></html>"
    ).format(
        lang=lang, dir=DIRS[lang], title=esc(title), desc=esc(desc), robots=robots,
        canon=esc(canonical), alts=alts, base=BASE_PATH, csp=esc(csp()), headjs=HEAD_JS, ads=ads, ld=ld, head_extra=head_extra,
        header=header(lang, path), body=body, site=esc(SITE),
        footer=esc(T(lang, "footer")), upd=esc(T(lang, "updated")), today=TODAY,
        nav_js=NAV_SWAP_JS, script=script,
        flinks=" · ".join('<a href="{}">{}</a>'.format(lurl(lang, sl + "/"), esc(T(lang, k))) for sl, k in (("privacy", "nav_privacy"), ("terms", "nav_terms"), ("refund", "nav_refund"), ("distance-sales", "nav_dsales"))),
        bgjs='<script src="{}/assets/ui.js?v={}" data-idx="{}/assets/search-{}.json" data-url="{}" data-key="{}" defer></script><script src="{}/assets/bg.js?v={}" defer></script><script src="{}/assets/fav.js?v={}" data-url="{}" data-key="{}" data-sb="{}/assets/vendor/supabase.js" defer></script>'.format(
            BASE_PATH, TODAY, BASE_PATH, lang, esc(SITECFG.get("supabase_url", "")), esc(SITECFG.get("supabase_key", "")), BASE_PATH, TODAY, BASE_PATH, TODAY, esc(SITECFG.get("supabase_url", "")), esc(SITECFG.get("supabase_key", "")), BASE_PATH),
    )


def tech_ld(title, desc, lang):
    return {
        "@context": "https://schema.org", "@type": "TechArticle", "headline": title,
        "description": desc, "inLanguage": lang, "dateModified": TODAY,
    }


def related(items, cur, n=6):
    same = [i for i in items if i["cat"] == cur["cat"] and i["slug"] != cur["slug"]]
    rest = [i for i in items if i["cat"] != cur["cat"]]
    return (same + rest)[:n]


def build_command(lang, it, items, paths):
    path = "cmd/{}/".format(it["slug"])
    title_it = item_title(it, lang)
    vend_html, rows = "", ""
    for v in vends(it):
        meta = VENDORS[v]
        d = it[v]
        vend_html += '<div class="vend"><h3>{} <small>{} · {}</small></h3>{}</div>'.format(
            meta["name"], esc(meta["os"]), esc(d["mode"]), code_block(d["cmds"])
        )
        rows += "<tr><th>{}</th><td><code>{}</code></td><td>{}</td></tr>".format(
            meta["name"], esc(" ; ".join(d["cmds"])), esc(d["mode"])
        )
    pair_links = " · ".join(
        '<a href="{}">{} → {}</a>'.format(lurl(lang, "{}-{}/{}/".format(a, b, it["slug"])), VENDORS[a]["name"], VENDORS[b]["name"])
        for a, b in permutations(vends(it), 2) if pair_ok(a, b)
    )
    det = it["details"][lang]
    detail_html = (
        "<h2>{ph}</h2><div class=\"tablewrap\"><table><tr><th>{pp}</th><th>{pd}</th></tr>{prow}</table></div>"
        "<h2>{eh}</h2><p>{ex}</p><h2>{mh}</h2><ul>{mli}</ul>"
    ).format(
        ph=esc(T(lang, "det_params")), pp=esc(T(lang, "det_param")), pd=esc(T(lang, "det_desc")),
        prow="".join("<tr><td dir=\"auto\"><code>{}</code></td><td>{}</td></tr>".format(esc(x["p"]), esc(x["d"])) for x in det["params"]),
        eh=esc(T(lang, "det_example")), ex=esc(det["example"]),
        mh=esc(T(lang, "det_mistakes")), mli="".join("<li>{}</li>".format(esc(m)) for m in det["mistakes"]),
    )
    rel = "".join(
        '<div class="card"><a href="{}">{}</a></div>'.format(lurl(lang, "cmd/{}/".format(r["slug"])), esc(item_title(r, lang)))
        for r in related(items, it)
    )
    title = T(lang, "cmd_title", title=title_it)
    desc = T(lang, "cmd_desc", title=title_it, c=it["cisco"]["cmds"][0], h=it["huawei"]["cmds"][0], a=it["aruba"]["cmds"][0])
    body = (
        '<div class="crumbs"><a href="{home}">{crumb}</a> › <a href="{cat_url}">{cat}</a></div>'
        "<h1>{h1}</h1>"
        '<p class="lead"><span class="tag">{cat}</span> {lead}</p>'
        "{ad}{vend}<h2>{table_h}</h2>"
        "<table><tr><th>{th_v}</th><th>{th_c}</th><th>{th_m}</th></tr>{rows}</table>"
        '<div class="note"><strong>{note_l}</strong> {note}</div>{detail}'
        "<h2>{tr_h}</h2><p>{pairs}</p><h2>{rel_h}</h2><div class=\"grid\">{rel}</div>"
    ).format(
        home=lurl(lang), crumb=esc(T(lang, "crumb_home")),
        cat_url=lurl(lang, "category/{}/".format(slugify(it["cat"]))), cat=esc(cat_name(it["cat"], lang)),
        h1=esc(T(lang, "cmd_h1", title=title_it)), lead=esc(T(lang, "cmd_lead")),
        ad=ad_slot(), vend=vend_html, table_h=esc(T(lang, "table_h")),
        th_v=esc(T(lang, "th_vendor")), th_c=esc(T(lang, "th_cmd")), th_m=esc(T(lang, "th_mode")),
        rows=rows, note_l=esc(T(lang, "note_label")), note=esc(item_note(it, lang)), detail=detail_html,
        tr_h=esc(T(lang, "translate_h")), pairs=pair_links, rel_h=esc(T(lang, "related_h")), rel=rel,
    )
    write("{}/{}index.html".format(lang, path), page(lang, title, desc, path, body, tech_ld(title, desc, lang)))
    paths.add(path)


def build_pair(lang, it, a, b, paths):
    path = "{}-{}/{}/".format(a, b, it["slug"])
    A, B = VENDORS[a], VENDORS[b]
    da, db = it[a], it[b]
    title_it = item_title(it, lang)
    title = T(lang, "pair_title", A=A["name"], B=B["name"], cmd=da["cmds"][0])
    desc = T(lang, "pair_desc", A=A["name"], B=B["name"], Aos=A["os"], Bos=B["os"], cmd=da["cmds"][0], bcmd=db["cmds"][0])
    body = (
        '<div class="crumbs"><a href="{home}">{crumb}</a> › <a href="{cmd_url}">{t_it}</a></div>'
        "<h1>{h1}</h1><p class=\"lead\">{lead}</p>{ad}"
        '<div class="vend"><h3>{an} <small>{aos} · {am}</small></h3>{ac}</div>'
        '<div class="vend"><h3>{bn} <small>{bos} · {bm}</small></h3>{bc}</div>'
        '<div class="note"><strong>{warn}</strong> {note}</div>'
        '<p>{all} <a href="{cmd_url}">{t_it}</a></p>'
    ).format(
        home=lurl(lang), crumb=esc(T(lang, "crumb_home")), cmd_url=lurl(lang, "cmd/{}/".format(it["slug"])),
        t_it=esc(title_it), h1=esc(title),
        lead=esc(T(lang, "pair_lead", title=title_it, A=A["name"], B=B["name"])), ad=ad_slot(),
        an=A["name"], aos=esc(A["os"]), am=esc(da["mode"]), ac=code_block(da["cmds"]),
        bn=B["name"], bos=esc(B["os"]), bm=esc(db["mode"]), bc=code_block(db["cmds"]),
        warn=esc(T(lang, "warn_label")), note=esc(item_note(it, lang)), all=esc(T(lang, "pair_all")),
    )
    thin = pair_noindex(it, a, b)
    if thin:
        NOINDEX_PATHS.add(path)
    write("{}/{}index.html".format(lang, path), page(lang, title, desc, path, body, tech_ld(title, desc, lang), noindex=thin))
    paths.add(path)


def build_categories(lang, items, paths):
    cats = {}
    for it in items:
        cats.setdefault(it["cat"], []).append(it)
    for cat, lst in cats.items():
        path = "category/{}/".format(slugify(cat))
        cname = cat_name(cat, lang)
        cards = "".join(
            '<div class="card"><a href="{}">{}</a><br><small dir="ltr">{} · {}</small></div>'.format(
                lurl(lang, "cmd/{}/".format(i["slug"])), esc(item_title(i, lang)),
                esc(i["cisco"]["cmds"][0]), esc(i["huawei"]["cmds"][0]),
            )
            for i in lst
        )
        title = T(lang, "cat_title", cat=cname)
        desc = T(lang, "cat_desc", cat=cname, n=len(lst))
        body = '<h1>{}</h1><p class="lead">{}</p>{}<div class="grid">{}</div>'.format(
            esc(T(lang, "cat_h1", cat=cname)), esc(T(lang, "cmd_count", n=len(lst))), ad_slot(), cards
        )
        write("{}/{}index.html".format(lang, path), page(lang, title, desc, path, body))
        paths.add(path)
    return dict(sorted(cats.items(), key=lambda kv: CAT_ORDER.index(kv[0]) if kv[0] in CAT_ORDER else 99))


def build_home(lang, items, cats, paths):
    network_sections, dc_sections = [], []
    network_count = dc_count = network_cats = dc_cats = 0
    for cat, lst in cats.items():
        cards = ""
        for i in lst:
            hay = " ".join([item_title(i, lang), i["title"], i["slug"], cat_name(cat, lang)] +
                           [c for v in vends(i) for c in i[v]["cmds"]]).lower()
            cards += ('<div class="card cmd-card" data-s="{}"><a href="{}">{}</a><small>{} · {}</small></div>').format(
                esc(hay), lurl(lang, "cmd/{}/".format(i["slug"])), esc(item_title(i, lang)),
                esc(i["cisco"]["cmds"][0]), esc(i["huawei"]["cmds"][0]))
        section = ('<details class="category-fold"><summary><span class="category-name">{}</span>'
                   '<span class="category-count">{} {}</span></summary><section class="cat" id="{}">'
                   '<div class="grid">{}</div></section></details>').format(
            esc(cat_name(cat, lang)), len(lst), esc(T(lang, "commands_short")), slugify(cat), cards)
        if cat.startswith("DC -"):
            dc_sections.append(section); dc_count += len(lst); dc_cats += 1
        else:
            network_sections.append(section); network_count += len(lst); network_cats += 1

    network = ('<section class="architecture-group network-panel"><div class="architecture-heading">'
               '<span class="architecture-icon">⌘</span><div><h2 class="arch-title">{}</h2><p>{}</p></div>'
               '<span class="arch-total">{} {}</span></div><div class="architecture-content category-grid">{}</div></section>').format(
        esc(T(lang, "home_arch_network")), esc(T(lang, "home_lead")), network_count,
        esc(T(lang, "commands_short")), "".join(network_sections))
    dc = ('<section class="architecture-group dc-panel"><div class="architecture-heading">'
          '<span class="architecture-icon">▤</span><div><h2 class="arch-title">{}</h2><p>{}</p></div>'
          '<span class="arch-total">{} {}</span></div><div class="architecture-content category-grid">{}</div></section>').format(
        esc(T(lang, "home_arch_dc")), esc(T(lang, "topology_desc")), dc_count,
        esc(T(lang, "commands_short")), "".join(dc_sections))

    architecture_cards = [
        ({"tr":"Üç Katmanlı Campus","en":"Three-Tier Campus","ar":"بنية الحرم ثلاثية الطبقات"}, "ACCESS → DISTRIBUTION → CORE → WAN"),
        ({"tr":"İki Katmanlı / Collapsed Core","en":"Two-Tier / Collapsed Core","ar":"النواة المدمجة ثنائية الطبقات"}, "ACCESS → CORE/DISTRIBUTION → EDGE"),
        ({"tr":"SD-Access Fabric","en":"SD-Access Fabric","ar":"بنية SD-Access"}, "EDGE NODES ⇄ CONTROL PLANE ⇄ BORDER NODES"),
        ({"tr":"Spine-Leaf Data Center","en":"Spine-Leaf Data Center","ar":"مركز بيانات Spine-Leaf"}, "LEAF-01/02 ⇄ SPINE-01/02 ⇄ BORDER LEAF"),
        ({"tr":"VXLAN / EVPN","en":"VXLAN / EVPN","ar":"VXLAN / EVPN"}, "VTEP ⇄ EVPN CONTROL PLANE ⇄ VTEP"),
        ({"tr":"SD-WAN","en":"SD-WAN","ar":"شبكة SD-WAN"}, "BRANCH EDGE ⇄ SD-WAN OVERLAY ⇄ HUB/CLOUD"),
        ({"tr":"MPLS / Service Provider","en":"MPLS / Service Provider","ar":"MPLS ومزود الخدمة"}, "CE → PE → P/CORE → PE → CE"),
        ({"tr":"Kurumsal WLAN","en":"Enterprise WLAN","ar":"شبكة WLAN مؤسسية"}, "CLIENT ⇄ AP ⇄ WLC ⇄ CORE"),
        ({"tr":"Zero Trust / Mikro Segmentasyon","en":"Zero Trust / Microsegmentation","ar":"انعدام الثقة والتقسيم الدقيق"}, "IDENTITY → POLICY → VERIFY → LEAST PRIVILEGE"),
        ({"tr":"DMZ / NAC Güvenliği","en":"DMZ / NAC Security","ar":"أمن DMZ وNAC"}, "INTERNET → FW → DMZ → INTERNAL / NAC"),
        ({"tr":"Hybrid Cloud Networking","en":"Hybrid Cloud Networking","ar":"الشبكات السحابية الهجينة"}, "ON-PREMISES ⇄ VPN/SD-WAN ⇄ CLOUD VPC/VNET"),
        ({"tr":"Industrial OT / ICS","en":"Industrial OT / ICS","ar":"الشبكات الصناعية OT / ICS"}, "LEVEL 4 IT → IDMZ → LEVEL 3 → OT CELL"),
        ({"tr":"Network Automation","en":"Network Automation","ar":"أتمتة الشبكات"}, "SOURCE OF TRUTH → API/ANSIBLE → DEVICES → AUDIT"),
        ({"tr":"Storage SAN","en":"Storage SAN","ar":"شبكة التخزين SAN"}, "HOST HBA → FC FABRIC → STORAGE ARRAY"),
    ]
    architecture_heading = {
        "tr": ("AĞ MİMARİLERİ", "Kurumsal ağ, veri merkezi, WAN, kablosuz, bulut ve endüstriyel ağ tasarımları"),
        "en": ("NETWORK ARCHITECTURES", "Campus, data center, WAN, wireless, cloud and industrial network designs"),
        "ar": ("هندسة الشبكات", "تصميمات شبكات المؤسسات ومراكز البيانات وWAN واللاسلكية والسحابة والشبكات الصناعية"),
    }
    architecture_title, architecture_desc = architecture_heading.get(lang, architecture_heading["en"])
    topology = ('<section class="topology-section" id="network-architectures"><div class="topology-heading"><div><span class="eyebrow">NETWORK DESIGN · 14 MODELS</span>'
                '<h2>{}</h2><p>{}</p></div></div><div class="topology-grid">').format(
        esc(architecture_title), esc(architecture_desc))
    architecture_rules = [
        ("three-tier-campus", ["vlan", "switching", "spanning tree", "stp", "etherchannel", "lacp", "hsrp", "vrrp", "ospf", "campus", "poe", "access port", "trunk"]),
        ("collapsed-core", ["vlan", "switching", "spanning tree", "stp", "etherchannel", "lacp", "hsrp", "vrrp", "ospf", "access port", "trunk", "redundancy"]),
        ("sd-access-fabric", ["sd-access", "fabric", "lisp", "vxlan", "trustsec", "cts", "ise", "dot1x", "802.1x", "radius", "aaa", "sda"]),
        ("spine-leaf-datacenter", ["dc - spine / leaf", "dc - bgp / ecmp", "dc - switching / fabric", "dc - high availability", "dc - troubleshooting", "spine", "leaf", "ecmp"]),
        ("vxlan-evpn", ["dc - vxlan / evpn", "dc - bgp / ecmp", "vxlan", "evpn", "vtep", "nve", "anycast gateway"]),
        ("sd-wan", ["sd-wan", "sdwan", "ipsec", "ike", "tunnel", "overlay", "sla", "dmvpn", "gre"]),
        ("mpls-service-provider", ["mpls", "ldp", "label", "vpnv4", "vpnv6", "vrf", "segment routing", "isis", "bgp", "service provider"]),
        ("enterprise-wlan", ["kablosuz ağ", "wlan", "wireless", "wifi", "wi-fi", "access point", "controller", "wlc", "ssid", "radio", "dot1x", "radius"]),
        ("zero-trust-microsegmentation", ["zero trust", "microsegmentation", "micro-segmentation", "dc - security / segmentation", "trustsec", "sase", "identity", "dot1x", "802.1x", "acl", "firewall", "nac"]),
        ("dmz-nac-security", ["dmz", "nac", "fortinac", "ise", "radius", "tacacs", "acl", "firewall", "security", "segmentation", "dot1x", "802.1x"]),
        ("hybrid-cloud-networking", ["hybrid cloud", "cloud", "vpc", "vnet", "vpn", "ipsec", "bgp", "expressroute", "direct connect", "tunnel", "vrf"]),
        ("industrial-ot-ics", ["industrial", "ics", "scada", "modbus", "profinet", "dnp3", "idmz", "dmz", "qos", "redundancy", "acl"]),
        ("network-automation", ["automation", "ansible", "netconf", "restconf", "api", "python", "snmp", "ssh", "telemetry", "yang", "config backup"]),
        ("storage-san", ["dc - storage / san", "san", "fibre channel", "fiber channel", "fc fabric", "hba", "wwn", "zoning", "iscsi", "nvme", "storage array"]),
    ]
    architecture_counts = {}
    for (title_map, diagram), (arch_slug, terms) in zip(architecture_cards, architecture_rules):
        title = title_map.get(lang, title_map["en"])
        path = "architecture/{}/".format(arch_slug)
        matches = []
        for it in items:
            hay = " ".join([it.get("slug", ""), it.get("title", ""), it.get("cat", ""), it.get("note", "")] +
                           [cmd for v in vends(it) for cmd in it[v]["cmds"]]).lower()
            if any(term in hay for term in terms):
                matches.append(it)
        architecture_counts[arch_slug] = len(matches)
        cards = "".join(
            '<div class="card cmd-card"><a href="{}">{}</a><small>{} · {}</small></div>'.format(
                lurl(lang, "cmd/{}/".format(it["slug"])), esc(item_title(it, lang)),
                esc(it["cisco"]["cmds"][0]), esc(it["huawei"]["cmds"][0]))
            for it in matches
        )
        if not cards:
            cards = '<p class="lead">Bu mimariyle eşleşen komut bulunamadı.</p>' if lang == "tr" else (
                '<p class="lead">No matching commands found for this architecture.</p>' if lang == "en" else
                '<p class="lead">لا توجد أوامر مطابقة لهذه البنية.</p>')
        desc = {
            "tr": "{} mimarisi için {} ilgili komut; Cisco, Huawei, Aruba ve desteklenen diğer üreticiler.",
            "en": "{} architecture: {} related commands across Cisco, Huawei, Aruba and other supported vendors.",
            "ar": "{}: {} أمرًا مرتبطًا عبر Cisco وHuawei وAruba والموردين الآخرين المدعومين."
        }[lang].format(title, len(matches))
        page_title = title + " | NetCmd"
        body = ('<div class="crumbs"><a href="{}">{}</a> › <a href="{}">{}</a></div>'
                '<h1>{}</h1><p class="lead">{}</p><div class="note">{}: {}</div>'
                '<div class="grid">{}</div>').format(
            lurl(lang), esc(T(lang, "crumb_home")), lurl(lang), esc(architecture_title),
            esc(title), esc(desc),
            ("İlgili komut sayısı" if lang == "tr" else "Related commands" if lang == "en" else "الأوامر المرتبطة"),
            len(matches), cards)
        write("{}/{}/index.html".format(lang, path.rstrip("/")), page(lang, page_title, desc, path, body, tech_ld(page_title, desc, lang)))
        paths.add(path)
        topology += ('<a class="topology-card" href="{}"><span class="topology-symbol">⌘</span><h3>{}</h3>'
                     '<pre dir="ltr"><code>{}</code></pre><span class="tag">{} {}</span></a>').format(
            lurl(lang, path), esc(title), esc(diagram), len(matches),
            ("komut" if lang == "tr" else "commands" if lang == "en" else "أمر"))
    topology += '</div></section>'

    n = len(items)
    hero = ('<section class="hero hero-modern"><div class="hero-copy"><span class="eyebrow">NETWORK &amp; DATA CENTER COMMAND HUB</span>'
            '<h1>{}</h1><p class="lead">{}</p><div class="hero-features"><span>⚡ {}</span><span>◈ {}</span>'
            '<span>◎ TR / EN / AR</span><span>★ {}</span></div></div>'
            '<div class="hero-visual" aria-hidden="true"><div class="server-stack"><i></i><i></i><i></i></div>'
            '<div class="orbit orbit-one"></div><div class="orbit orbit-two"></div><span class="node node-a">⌘</span>'
            '<span class="node node-b">◉</span><span class="node node-c">◆</span>'
            '<span class="visual-caption">CONNECTED · SECURE · AUTOMATED</span></div>'
            '<div class="hero-search">@@SEARCH@@</div><div class="hero-bottom"><div class="term" aria-hidden="true">'
            '<span class="tp" id="tp"></span> <span class="tc" id="tc"></span><span class="cursor"></span></div>'
            '<p class="plats"><span class="tag plat">Cisco IOS</span><span class="tag plat">Huawei VRP</span>'
            '<span class="tag plat">Aruba AOS</span><span class="tag plat">Juniper Junos</span>'
            '<span class="tag plat">MikroTik RouterOS</span></p></div></section>').format(
        esc(T(lang, "home_h1")), esc(T(lang, "home_lead")), esc(T(lang, "tools_title")),
        esc(T(lang, "det_example")), esc(T(lang, "home_arch_network")))
    search = ('<div class="searchbar"><span class="search-icon">⌕</span><input id="q" type="search" placeholder="{}" '
              'aria-label="{}" autocomplete="off"><span class="search-action">{}</span>'
              '<span class="tag" id="cnt" data-fmt="{}">{}</span></div>').format(
        esc(T(lang, "search_ph")), esc(T(lang, "search_ph")), esc(T(lang, "open")),
        esc(I18N["ui"][lang]["search_count"]), esc(T(lang, "search_count", n=n, t=n)))
    stats = ('<div class="home-stats"><div><strong>{}</strong><span>{}</span></div>'
             '<div><strong>{}</strong><span>{}</span></div><div><strong>3</strong><span>TR · EN · AR</span></div>'
             '<div><strong>5</strong><span>Cisco · Huawei · Aruba · Juniper · MikroTik</span></div></div>').format(
        n, esc(T(lang, "commands_short")), len(cats), esc(T(lang, "categories_short")))
    body = '{}{}<div class="architecture-layout">{}{}</div>{}<p id="none" class="lead" hidden>{}</p>'.format(
        hero, topology, network, dc, stats, esc(T(lang, "no_results")))
    script = '<script src="{}/assets/home.js?v={}" defer></script>'.format(BASE_PATH, TODAY)
    write("{}/index.html".format(lang), page(lang, T(lang, "home_title"), T(lang, "home_desc"), "", body, script=script))
    paths.add("")

def waitlist_block(lang, product="all"):
    """Bekleme listesi formu (assets/waitlist.js; Supabase REST insert-only)."""
    cfg = {
        "url": SITECFG.get("supabase_url", ""), "key": SITECFG.get("supabase_key", ""), "lang": lang, "product": product,
        "ok": T(lang, "wl_ok"), "err": T(lang, "wl_err"),
    }
    data = json.dumps(cfg, ensure_ascii=False).replace("</", "<\\/")
    return (
        '<div class="panel"><h2>{t}</h2><p>{l}</p>'
        '<form id="wl-form" class="box" style="margin:0;padding:0;border:0;background:none"><label>{e}<input id="wl-email" type="email" required maxlength="160" autocomplete="email"></label>'
        '<p><button class="btn" type="submit">{b}</button></p><div id="wl-msg" role="status"></div></form></div>'
        '<script id="wl-data" type="application/json">{d}</script><script src="{base}/assets/waitlist.js?v={today}" defer></script>'
    ).format(t=esc(T(lang, "wl_title")), l=esc(T(lang, "wl_lead")), e=esc(T(lang, "wl_email")), b=esc(T(lang, "wl_btn")),
             d=data, base=BASE_PATH, today=TODAY)


def build_projects(lang, paths):
    cards = ""
    for p in PROJECTS:
        live = p["status"] == "live"
        badge = '<span class="tag badge-live">{}</span>'.format(esc(T(lang, "status_live"))) if live else '<span class="tag">{}</span>'.format(esc(T(lang, "status_soon")))
        link = '<p><a class="btn sec" href="{}">{}</a></p>'.format(lurl(lang, p.get("url", "")), esc(T(lang, "open"))) if live and p.get("url") else ""
        checkout_url = str(p.get("checkout_url", "")).strip()
        checkout_host = urlparse(checkout_url).hostname or ""
        has_checkout = bool(p.get("bmc_product_id")) and checkout_url.startswith("https://") and checkout_host in ("buymeacoffee.com", "www.buymeacoffee.com")
        price = ""
        if p.get("price") and has_checkout and live:
            one_time = {"tr": "Tek seferlik", "en": "One-time", "ar": "دفعة واحدة"}[lang]
            price = '<p class="pricebox"><strong>{}{}</strong> <span class="tag">PRO</span> <span class="tag">{}</span></p>'.format(esc(SITECFG.get("premium_currency", "$")), esc(str(p["price"])), esc(one_time))
        checkout = ""
        if has_checkout and live:
            buy_label = {"tr": "BMC mağazasında satın al", "en": "Buy in BMC shop", "ar": "اشترِ من متجر BMC"}[lang]
            product_ref = {"tr": "Ürün kodu", "en": "Item ID", "ar": "رقم المنتج"}[lang]
            checkout = '<p><a class="btn" href="{}" target="_blank" rel="noopener noreferrer">{}</a> <span class="tag">{} #{}</span></p>'.format(esc(checkout_url), esc(buy_label), esc(product_ref), esc(str(p["bmc_product_id"])))
        elif p.get("price"):
            pending = {"tr": "Satış bağlantısı hazırlanıyor", "en": "Checkout link pending", "ar": "رابط الشراء قيد الإعداد"}[lang]
            checkout = '<p><span class="tag">{}</span></p>'.format(esc(pending))
        detail = ""
        if p.get("features"):
            detail = '<p><a href="{}">{} →</a></p>'.format(lurl(lang, "projects/{}/".format(p["id"])), esc(T(lang, "pd_details")))
        cards += '<div class="card"><h3 style="margin:0 0 4px">{} {}</h3><p style="margin:0">{}</p>{}{}{}{}</div>'.format(
            esc(p["name"][lang]), badge, esc(p["desc"][lang]), price, checkout, link, detail
        )
    body = '<h1>{}</h1><p class="lead">{}</p><div class="grid">{}</div>{}<p style="margin-top:20px"><a class="btn" href="{}">{}</a> {}</p>'.format(
        esc(T(lang, "projects_title")), esc(T(lang, "projects_lead")), cards, waitlist_block(lang),
        lurl(lang, "signup/"), esc(T(lang, "nav_signup")), esc(T(lang, "projects_cta")),
    )
    write("{}/projects/index.html".format(lang), page(lang, T(lang, "projects_title") + " | " + SITE, T(lang, "projects_lead"), "projects/", body))
    paths.add("projects/")
    for p in PROJECTS:
        if p.get("features"):
            build_project_detail(lang, p, paths)


def build_project_detail(lang, p, paths):
    name, desc = p["name"][lang], p["desc"][lang]
    cur = esc(SITECFG.get("premium_currency", "$"))
    checkout_url = str(p.get("checkout_url", "")).strip()
    checkout_host = urlparse(checkout_url).hostname or ""
    has_checkout = bool(p.get("bmc_product_id")) and checkout_url.startswith("https://") and checkout_host in ("buymeacoffee.com", "www.buymeacoffee.com") and p.get("status") == "live"
    price = ""
    if p.get("price") and has_checkout:
        one_time = {"tr": "Tek seferlik ödeme", "en": "One-time payment", "ar": "دفعة واحدة"}[lang]
        price = '<p class="pricebox"><strong>{}{}</strong> <span class="tag">PRO</span> <span class="tag">{}</span></p>'.format(cur, esc(str(p["price"])), esc(one_time))
    feats = "".join("<li>{}</li>".format(esc(f)) for f in p["features"][lang])
    faq = "".join(
        "<details><summary>{}</summary><p>{}</p></details>".format(esc(T(lang, q)), esc(T(lang, a)))
        for q, a in (("pd_faq_pay_q", "pd_faq_pay_a"), ("pd_faq_data_q", "pd_faq_data_a"), ("pd_faq_cancel_q", "pd_faq_cancel_a")))
    open_btn = '<a class="btn sec" href="{}">{}</a> '.format(lurl(lang, p["url"]), esc(T(lang, "open"))) if p.get("url") else ""
    if has_checkout:
        buy_label = {"tr": "BMC mağazasında satın al", "en": "Buy in BMC shop", "ar": "اشترِ من متجر BMC"}[lang]
        product_ref = {"tr": "Ürün kodu", "en": "Item ID", "ar": "رقم المنتج"}[lang]
        purchase_btn = '<a class="btn" href="{}" target="_blank" rel="noopener noreferrer">{}</a> <span class="tag">{} #{}</span>'.format(esc(checkout_url), esc(buy_label), esc(product_ref), esc(str(p["bmc_product_id"])))
    else:
        pending = {"tr": "Bu ürün için satın alma bağlantısı hazırlanıyor.", "en": "The checkout link for this product is being prepared.", "ar": "رابط شراء هذا المنتج قيد الإعداد."}[lang]
        purchase_btn = '<span class="tag">{}</span>'.format(esc(pending))
    body = (
        '<div class="crumbs"><a href="{back}">{back_t}</a></div>'
        '<h1>{name} <span class="badge">PRO</span></h1><p class="lead">{desc}</p>'
        '<h2>{aud_t}</h2><p>{aud}</p><h2>{feat_t}</h2><ul>{feats}</ul>{price}'
        '<p>{purchase_btn} {open_btn}</p>'
        '<p class="note">{refund}</p>'
        '<p><a href="{refund_u}">{refund_t}</a> · <a href="{ds_u}">{ds_t}</a></p>'
        '<h2>{faq_t}</h2>{faq}{wl}'
    ).format(
        back=lurl(lang, "projects/"), back_t=esc(T(lang, "pd_back")), name=esc(name), desc=esc(desc),
        aud_t=esc(T(lang, "pd_audience")), aud=esc(p["audience"][lang]), feat_t=esc(T(lang, "pd_features")), feats=feats, price=price,
        purchase_btn=purchase_btn, open_btn=open_btn,
        refund=esc(T(lang, "p_iban_refund")), refund_u=lurl(lang, "refund/"), refund_t=esc(T(lang, "nav_refund")),
        ds_u=lurl(lang, "distance-sales/"), ds_t=esc(T(lang, "nav_dsales")),
        faq_t=esc(T(lang, "pd_faq")), faq=faq, wl=waitlist_block(lang, p["id"]),
    )
    path = "projects/{}/".format(p["id"])
    write("{}/{}index.html".format(lang, path), page(lang, name + " | " + SITE, desc, path, body, tech_ld(name, desc, lang)))
    paths.add(path)


def iban_valid(iban):
    """TR IBAN mod-97 doğrulaması (yanlış IBAN yayınlamayı önler)."""
    v = iban.replace(" ", "").upper()
    if not re.fullmatch(r"[A-Z]{2}\d{2}[A-Z0-9]{11,30}", v):
        return False
    r = v[4:] + v[:4]
    return int("".join(str(int(c, 36)) for c in r)) % 97 == 1


def iban_cfg():
    """IBAN bilgisi repoya girmez: Render ortam değişkenlerinden (BANK_IBAN, BANK_HOLDER, BANK_NAME) okunur."""
    iban = os.environ.get("BANK_IBAN", "").replace(" ", "").upper()
    holder = os.environ.get("BANK_HOLDER", "").strip()
    if not iban or not holder:
        return None
    if not iban_valid(iban):
        log.error("BANK_IBAN geçersiz (mod-97 doğrulaması başarısız); IBAN paneli yayınlanmayacak")
        return None
    spaced = " ".join(iban[i:i + 4] for i in range(0, len(iban), 4))
    return {
        "iban": spaced, "holder": holder, "bank": os.environ.get("BANK_NAME", "").strip(),
        "try": str(SITECFG.get("premium_price_try", "")).strip(),
        "usd": str(SITECFG.get("premium_price", "")).strip(),
    }


def seller_text(lang):
    """Satıcı bilgisi: yalnızca dolu alanlar yayınlanır (boş placeholder yayınlanmaz)."""
    sc = SITECFG.get("seller") or {}
    labels = {
        "tr": (("name", "Ad/Unvan"), ("address", "Adres"), ("tax_office", "Vergi dairesi"), ("tax_no", "Vergi/TCKN no"), ("phone", "Telefon")),
        "en": (("name", "Name"), ("address", "Address"), ("tax_office", "Tax office"), ("tax_no", "Tax/ID no"), ("phone", "Phone")),
        "ar": (("name", "الاسم"), ("address", "العنوان"), ("tax_office", "الدائرة الضريبية"), ("tax_no", "الرقم الضريبي"), ("phone", "الهاتف")),
    }[lang]
    parts = ["{}: {}".format(lab, str(sc.get(k, "")).strip()) for k, lab in labels if str(sc.get(k, "")).strip()]
    em = SITECFG.get("contact_email", "").strip()
    if em:
        parts.append("E-posta: " + em if lang == "tr" else ("Email: " + em if lang == "en" else "البريد: " + em))
    return "; ".join(parts)


def build_legal(lang, paths):
    legal = load_json("legal.json")
    em = SITECFG.get("contact_email", "").strip()
    contact = '<a href="mailto:{0}">{0}</a>'.format(esc(em)) if em else esc(T(lang, "legal_contact_fallback"))
    seller = esc(seller_text(lang))
    for slug in ("privacy", "terms", "refund", "distance-sales"):
        d = legal[slug][lang]
        secs = "".join("<h2>{}</h2><p>{}</p>".format(esc(h), esc(x).replace("{contact}", contact).replace("{seller}", seller)) for h, x in d["sections"])
        body = "<h1>{}</h1><p class=\"lead\">{}</p>{}".format(esc(d["title"]), esc(d["lead"]), secs)
        write("{}/{}/index.html".format(lang, slug), page(lang, d["title"] + " | " + SITE, d["lead"], slug + "/", body))
        paths.add(slug + "/")


def build_support(lang, paths):
    t = lambda k: esc(T(lang, k))
    # Support page: voluntary support and the PRO product. Payments are handled
    # through the secure checkout flow, never by publishing bank details.
    bmc = SITECFG.get("bmc_url", "").strip()
    if bmc.startswith("https://"):
        bmc_html = '<p><a class="btn" href="{}" target="_blank" rel="noopener noreferrer">☕ {}</a></p>'.format(esc(bmc), t("sup_bmc_btn"))
    else:
        bmc_html = "<p>{}</p>".format(t("sup_bmc_soon"))
    bmc_panel = '<div class="panel"><h2>☕ {}</h2><p>{}</p>{}</div>'.format(t("sup_bmc_title"), t("sup_bmc_text"), bmc_html)

    prem_panel = '<div class="panel"><h2>⚡ {}</h2><p>{}</p><p><a class="btn" href="{}">{}</a></p></div>'.format(
        t("sup_prem_title"), t("sup_prem_text"), lurl(lang, "premium/"), t("sup_prem_btn"))

    body = '<h1>{}</h1><p class="lead">{}</p><div class="support-grid">{}{}</div>'.format(
        t("support_title"), t("support_lead"), bmc_panel, prem_panel)
    write(
        "{}/support/index.html".format(lang),
        page(lang, T(lang, "support_title") + " | " + SITE, T(lang, "support_lead"), "support/", body),
    )
    paths.add("support/")

PREMIUM_TOOLS = [("aud", "aud", "aud"), ("trouble", "trouble", "trouble"), ("comp", "comp", "comp"), ("topo", "topo", "topo"),
                 ("bulk", "bulk", "bulk"), ("coll", "coll", "coll"), ("intel", "intel", "intel"), ("egitim", "egitim", "egitim")]


def premium_script(lang, tool):
    pt = {k: v for k, v in I18N["ui"][lang].items() if k.startswith("p_")}
    cfg = {
        "url": SITECFG.get("supabase_url", ""), "key": SITECFG.get("supabase_key", ""),
        "loginPath": lurl(lang, "login/"), "resetPath": lurl(lang, "reset/"), "signupPath": lurl(lang, "signup/"), "signupText": T(lang, "nav_signup"),
        "premiumPath": lurl(lang, "premium/"), "bmcUrl": SITECFG.get("bmc_url", ""),
        "refundPath": lurl(lang, "refund/"), "dsalesPath": lurl(lang, "distance-sales/"),
        "iban": iban_cfg(),
    }
    payload = json.dumps({"t": pt, "cfg": cfg}, ensure_ascii=False).replace("</", "<\\/")
    return (
        '<script src="' + BASE_PATH + '/assets/vendor/supabase.js"></script>'
        '<script id="tool-data" type="application/json">{}</script>'
        '<script src="{}/assets/plib.js?v={}"></script><script src="{}/assets/premium.js?v={}"></script>'
    ).format(payload, BASE_PATH, TODAY, BASE_PATH, TODAY)


def build_premium(lang, paths):
    t = lambda k: esc(T(lang, k))
    rows = ""
    for key in ("aud", "trouble", "comp", "topo", "bulk", "coll", "intel", "egitim"):
        rows += '<tr><td><a href="{}">{}</a></td><td>{}</td><td>{}</td></tr>'.format(
            lurl(lang, "tools/%s/" % key), t("tool_%s_name" % key), t("pg_%s_f" % key), t("pg_%s_p" % key))
    for key in ("fav", "exp"):
        rows += "<tr><td>{}</td><td>{}</td><td>{}</td></tr>".format(t("pg_%s_name" % key), t("pg_%s_f" % key), t("pg_%s_p" % key))
    cur = esc(SITECFG.get("premium_currency", "$"))
    new_p = SITECFG.get("premium_price", "").strip()
    old_p = SITECFG.get("premium_price_old", "").strip()
    if new_p:
        price = '<strong class="newprice">{c}{n}</strong> <span class="tag">{interval}</span>'
        price = price.format(c=cur, n=esc(new_p), interval=t("pg_interval"))
    else:
        price = t("pg_price_soon")
    body = (
        '<h1>{h} <span class="badge">PRO</span></h1><p class="lead">{lead}</p>'
        '<div class="tablewrap"><table><tr><th>{f}</th><th>{fr}</th><th>{pr}</th></tr>{rows}</table></div>'
        '<h2>{how_t}</h2><p>{how}</p><p class="pricebox"><strong>{price_l}:</strong> {price}</p>'
        '<p><a class="btn sec" href="{sup}">{sup_t}</a></p><div id="prem-box"><div id="app" data-tool="premium"></div></div>'
    ).format(
        h=t("pg_title"), lead=t("pg_lead"), f=t("pg_feature"), fr=t("pg_free"), pr=t("pg_premium"), rows=rows,
        how_t=t("pg_how_title"), how=t("pg_how"), price_l=t("pg_price"), price=price,
        sup=lurl(lang, "support/"), sup_t=t("support_title"),
    )
    # premium sayfasında #prem-box içinde #app kullanılıyor; premium.js bunu doldurur
    write("{}/premium/index.html".format(lang),
          page(lang, T(lang, "pg_title") + " | " + SITE, T(lang, "pg_lead"), "premium/", body, script=premium_script(lang, "premium")))
    paths.add("premium/")
    for slug, key, js in PREMIUM_TOOLS:
        path = "tools/%s/" % slug
        name, desc = T(lang, "tool_%s_name" % key), T(lang, "tool_%s_desc" % key)
        body = (
            '<div class="crumbs"><a href="{home}">{crumb}</a> › <a href="{tools}">{tools_n}</a></div>'
            '<h1>{name} <span class="badge">PRO</span></h1><p class="lead">{desc}</p><div class="note">{priv}</div><div id="app" data-tool="{js}"></div>'
        ).format(
            home=lurl(lang), crumb=esc(T(lang, "crumb_home")), tools=lurl(lang, "tools/"), tools_n=esc(T(lang, "nav_tools")),
            name=esc(name), desc=esc(desc), priv=esc(T(lang, "p_privacy")), js=js,
        )
        write("{}/{}index.html".format(lang, path),
              page(lang, name + " | " + SITE, desc, path, body, tech_ld(name, desc, lang), script=premium_script(lang, js)))
        paths.add(path)


def auth_script(lang, kind):
    keys = ["auth_unavailable", "generic_err", "signup_ok", "login_err", "forgot_ok", "reset_ok", "reset_bad", "reset_short", "acc_plan_free", "acc_plan_pro"]
    cfg = {
        "url": SITECFG.get("supabase_url", ""), "key": SITECFG.get("supabase_key", ""),
        "kind": kind, "lang": lang,
        "loginPath": lurl(lang, "login/"), "accountPath": lurl(lang, "account/"),
        "t": {k: T(lang, k) for k in keys},
    }
    js = AUTH_JS.replace("__CFG__", json.dumps(cfg, ensure_ascii=False).replace("</", "<\\/"))
    extra = ""
    if kind == "account":
        extra = (
            '<script>window.NETCMD_APPROVALS = ' + json.dumps({
                "url": SITECFG.get("supabase_url", ""),
                "key": SITECFG.get("supabase_key", ""),
                "api": SITECFG.get("supabase_url", "").rstrip("/") + "/functions/v1/netcmd-approvals",
                "lang": lang,
                "labels": {k: T(lang, k) for k in (
                    "approval_title", "approval_desc", "approval_pending", "approval_approved",
                    "approval_rejected", "approval_empty", "approval_load_error", "approval_ref",
                    "approval_date", "approval_status", "approval_actions", "approval_approve",
                    "approval_reject", "approval_confirm", "approval_days", "approval_note",
                    "approval_done", "approval_denied", "approval_working", "approval_user"
                )}
            }, ensure_ascii=False).replace("</", "<\\/") + ';</script>'
            '<script src="' + BASE_PATH + '/assets/approvals.js?v=' + TODAY + '" defer></script>'
        )
    return (
        '<script src="' + BASE_PATH + '/assets/vendor/supabase.js"></script><script>' + js + '</script>' + extra
    )


def build_auth(lang, paths):
    t = lambda k: esc(T(lang, k))
    signup = (
        '<h1>{h}</h1><p class="lead">{lead}</p>'
        '<form class="box" id="f"><label for="name">{fn}</label><input id="name" autocomplete="name" required>'
        '<label for="email">{fe}</label><input id="email" type="email" autocomplete="email" required>'
        '<label for="password">{fp}</label><input id="password" type="password" minlength="8" autocomplete="new-password" required>'
        '<p><button class="btn" id="btn" type="submit">{b}</button></p></form>'
        '<div id="msg" class="msg" hidden></div><p>{have} <a href="{login}">{nl}</a></p>'
    ).format(
        h=t("signup_title"), lead=t("signup_lead"), fn=t("f_name"), fe=t("f_email"), fp=t("f_password"),
        b=t("btn_signup"), have=t("have_account"), login=lurl(lang, "login/"), nl=t("nav_login"),
    )
    login = (
        '<h1>{h}</h1>'
        '<form class="box" id="f"><label for="email">{fe}</label><input id="email" type="email" autocomplete="email" required>'
        '<label for="password">{fp}</label><input id="password" type="password" autocomplete="current-password" required>'
        '<p><button class="btn" id="btn" type="submit">{b}</button></p></form>'
        '<div id="msg" class="msg" hidden></div><p><a href="{fg}">{fgt}</a></p><p>{no} <a href="{su}">{ns}</a></p>'
    ).format(
        fg=lurl(lang, "forgot/"), fgt=t("forgot_link"),
        h=t("login_title"), fe=t("f_email"), fp=esc(re.sub(r"\s*\(.*$", "", T(lang, "f_password"))),
        b=t("btn_login"), no=t("no_account"), su=lurl(lang, "signup/"), ns=t("nav_signup"),
    )
    forgot = (
        '<h1>{h}</h1><p class="lead">{lead}</p>'
        '<form class="box" id="f"><label for="email">{fe}</label><input id="email" type="email" autocomplete="email" required>'
        '<p><button class="btn" id="btn" type="submit">{b}</button></p></form><div id="msg" class="msg" hidden></div>'
    ).format(h=t("forgot_title"), lead=t("forgot_lead"), fe=t("f_email"), b=t("forgot_btn"))
    reset = (
        '<h1>{h}</h1><p class="lead">{lead}</p>'
        '<form class="box" id="f" hidden><label for="password">{fp}</label><input id="password" type="password" minlength="8" autocomplete="new-password" required>'
        '<p><button class="btn" id="btn" type="submit">{b}</button></p></form><div id="msg" class="msg" hidden></div>'
    ).format(h=t("reset_title"), lead=t("reset_lead"), fp=t("reset_pw"), b=t("reset_btn"))
    account = (
        '<h1>{h}</h1><div id="msg" class="msg" hidden></div>'
        '<div class="panel" id="info" hidden><p><strong>{le}:</strong> <span id="acc-email"></span></p>'
        '<p><strong>{ln}:</strong> <span id="acc-name"></span></p>'
        '<p><strong>{lp}:</strong> <span id="acc-plan"></span></p>'
        '<p id="acc-until-row" hidden><strong>{lu}:</strong> <span id="acc-until"></span></p>'
        '<p class="stat">{hint}</p>'
        '<p id="acc-actions"><a class="btn" id="acc-up" href="{prem}">{up}</a> '
        '<a class="btn sec" id="acc-mg" href="{bmc}" target="_blank" rel="noopener noreferrer" hidden>{mg}</a></p>'
        '<p><button class="btn sec" id="logout" type="button">{lo}</button></p></div>'
        '<section class="panel approval-panel" id="approval-center" hidden><h2>{at}</h2><p class="lead">{ad}</p>'
        '<div id="approval-msg" class="msg" hidden></div><div id="approval-list"></div></section>'
    ).format(h=t("account_title"), le=t("acc_email"), ln=t("acc_name"), lo=t("btn_logout"),
             lp=t("acc_plan"), lu=t("acc_until"), hint=t("acc_hint"), up=t("acc_upgrade"), mg=t("acc_manage"),
             at=t("approval_title"), ad=t("approval_desc"),
             prem=lurl(lang, "premium/"), bmc=esc(SITECFG.get("bmc_url", "")))

    for kind, body, title_key in (
        ("signup", signup, "signup_title"), ("login", login, "login_title"), ("account", account, "account_title"),
        ("forgot", forgot, "forgot_title"), ("reset", reset, "reset_title"),
    ):
        path = kind + "/"
        write(
            "{}/{}index.html".format(lang, path),
            page(lang, T(lang, title_key) + " | " + SITE, T(lang, "signup_lead"), path, body, noindex=True, script=auth_script(lang, kind)),
        )
        paths.add(path)


TOOLS = [("lab", "lab", "lab"), ("generator", "gen", "generator"), ("safe-change", "safe", "safe"),
         ("config-diff", "diff", "diff"), ("report", "report", "report")]


def build_tools(lang, paths):
    tdata = {k: v for k, v in I18N["ui"][lang].items() if k.startswith("t_")}
    cards = ""
    for slug, key, _js in TOOLS:
        cards += (
            '<div class="card"><h3 style="margin:0 0 4px">{}</h3><p style="margin:0 0 8px">{}</p>'
            '<a class="btn sec" href="{}">{}</a></div>'
        ).format(
            esc(T(lang, "tool_%s_name" % key)), esc(T(lang, "tool_%s_desc" % key)),
            lurl(lang, "tools/%s/" % slug), esc(T(lang, "tool_open")),
        )
    pcards = ""
    for slug, key, _js in PREMIUM_TOOLS:
        pcards += (
            '<div class="card"><h3 style="margin:0 0 4px">{}<span class="badge">PRO</span></h3><p style="margin:0 0 8px">{}</p>'
            '<a class="btn sec" href="{}">{}</a></div>'
        ).format(esc(T(lang, "tool_%s_name" % key)), esc(T(lang, "tool_%s_desc" % key)),
                 lurl(lang, "tools/%s/" % slug), esc(T(lang, "tool_open")))
    body = '<h1>{}</h1><p class="lead">{}</p><div class="note">{}</div><div class="grid">{}</div><h2>{}</h2><div class="grid">{}</div>'.format(
        esc(T(lang, "tools_title")), esc(T(lang, "tools_lead")), esc(T(lang, "tools_privacy")), cards,
        esc(T(lang, "pg_tools_title")), pcards
    )
    write("{}/tools/index.html".format(lang), page(lang, T(lang, "tools_title") + " | " + SITE, T(lang, "tools_lead"), "tools/", body))
    paths.add("tools/")
    for slug, key, js in TOOLS:
        path = "tools/%s/" % slug
        data = {"t": tdata}
        if js == "lab":
            data["scenarios"] = [
                {"id": sc["id"], "vendor": sc["vendor"], "cmd": sc["cmd"], "output": sc["output"],
                 "title": sc["title"][lang], "question": sc["question"][lang], "answer": sc["answer"][lang]}
                for sc in LAB
            ]
        payload = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
        name = T(lang, "tool_%s_name" % key)
        desc = T(lang, "tool_%s_desc" % key)
        body = (
            '<div class="crumbs"><a href="{home}">{crumb}</a> › <a href="{tools}">{tools_n}</a></div>'
            '<h1>{name}</h1><p class="lead">{desc}</p><div class="note">{priv}</div><div id="app" data-tool="{js}"></div>'
        ).format(
            home=lurl(lang), crumb=esc(T(lang, "crumb_home")), tools=lurl(lang, "tools/"), tools_n=esc(T(lang, "nav_tools")),
            name=esc(name), desc=esc(desc), priv=esc(T(lang, "tools_privacy")), js=js,
        )
        script = (
            '<script id="tool-data" type="application/json">{}</script>'
            '<script src="{}/assets/netlib.js?v={}"></script><script src="{}/assets/tools.js?v={}"></script>'
        ).format(payload, BASE_PATH, TODAY, BASE_PATH, TODAY)
        write("{}/{}index.html".format(lang, path), page(lang, name + " | " + SITE, desc, path, body, tech_ld(name, desc, lang), script=script))
        paths.add(path)


def vlabel(v):
    return {"cisco": "Cisco IOS", "huawei": "Huawei VRP", "aruba": "Aruba AOS", "juniper": "Junos", "mikrotik": "RouterOS"}[v]


def build_indexes(lang, items):
    """Ctrl+K arama indeksi + asistan indeksi (dile göre)."""
    sidx, aidx = [], []
    for it in items:
        cat = cat_name(it["cat"], lang)
        title = item_title(it, lang)
        cmds = [c for v in vends(it) for c in it[v]["cmds"]]
        hay = " ".join([title, it["title"], it["slug"], cat] + cmds).lower()
        url = lurl(lang, "cmd/{}/".format(it["slug"]))
        sidx.append({"t": title, "u": url, "s": hay, "c": cat, "k": it["cisco"]["cmds"][0]})
        kw = " ".join([it["title"], it["slug"].replace("-", " "), it["cat"]]
                      + [I18N["items"].get(it["slug"], {}).get(l, {}).get("title", "") for l in LANGS]
                      + [it.get("note", "")] + cmds).lower()
        aidx.append({"t": title, "u": url, "c": cat, "k": kw, "v": {v: it[v]["cmds"] for v in vends(it)}})
    write("assets/search-{}.json".format(lang), json.dumps(sidx + _page_entries(lang), ensure_ascii=False, separators=(",", ":")))
    write("assets/assistant-{}.json".format(lang), json.dumps(aidx, ensure_ascii=False, separators=(",", ":")))


def _page_entries(lang):
    out = []
    for path, key in (("tools/", "tools_title"), ("assistant/", "as_title"), ("cheatsheet/", "nav_cheat"),
                      ("community/", "com_title"), ("premium/", "pg_nav"), ("support/", "support_title"), ("projects/", "nav_projects"), ("products/network-command-pack/", "nav_projects")):
        title = T(lang, key)
        out.append({"t": title, "u": lurl(lang, path), "s": title.lower(), "c": "·", "k": ""})
    return out


def build_cheatsheet(lang, items, paths):
    vs = list(VENDORS)
    head = "".join('<th data-v="{}">{}</th>'.format(v, vlabel(v)) for v in vs)
    rows = ""
    md = ["# NetCmd cheat-sheet ({})".format(lang), "", "| {} | {} |".format(T(lang, "cheat_cmd"), " | ".join(vlabel(v) for v in vs)),
          "|---|" + "---|" * len(vs)]
    cats = {}
    for it in items:
        cats.setdefault(it["cat"], []).append(it)
    for cat, lst in cats.items():
        rows += '<tr class="catrow"><th colspan="{}">{}</th></tr>'.format(len(vs) + 1, esc(cat_name(cat, lang)))
        for it in lst:
            cells = ""
            mcells = []
            for v in vs:
                if it.get(v):
                    cells += '<td data-v="{}"><code>{}</code></td>'.format(v, "<br>".join(esc(c) for c in it[v]["cmds"]))
                    mcells.append("<br>".join("`{}`".format(c.replace("|", "\\|")) for c in it[v]["cmds"]))
                else:
                    cells += '<td data-v="{}">—</td>'.format(v)
                    mcells.append("—")
            rows += '<tr><td><a href="{}">{}</a></td>{}</tr>'.format(lurl(lang, "cmd/{}/".format(it["slug"])), esc(item_title(it, lang)), cells)
            md.append("| {} | {} |".format(item_title(it, lang).replace("|", "/"), " | ".join(mcells)))
    mdname = "netcmd-cheatsheet-{}.md".format(lang)
    write("{}/cheatsheet/{}".format(lang, mdname), "\n".join(md) + "\n\nhttps://" + BASE_URL.split("://")[-1] + "\n")
    checks = "".join('<label><input type="checkbox" class="vchk" value="{v}" checked> {l}</label>'.format(v=v, l=vlabel(v)) for v in vs)
    body = (
        '<h1>{h}</h1><p class="lead">{lead}</p>'
        '<div class="cheat-tools"><strong>{vt}:</strong> {checks}'
        '<button class="btn sec" id="ch-md" type="button" data-name="netcmd-cheatsheet-{lang}.md">{dmd}</button>'
        '<a class="btn sec" href="{mdurl}" download>{dall}</a>'
        '<button class="btn" id="ch-pdf" type="button">{dpdf}</button></div>'
        '<div class="tablewrap"><table class="cheat" id="cheat"><thead><tr><th>{cmd}</th>{head}</tr></thead><tbody>{rows}</tbody></table></div>'
    ).format(h=esc(T(lang, "cheat_title")), lead=esc(T(lang, "cheat_lead")), vt=esc(T(lang, "cheat_vendors")), checks=checks,
             lang=lang, dmd=esc(T(lang, "cheat_dl_md")), mdurl=lurl(lang, "cheatsheet/" + mdname), dall=esc(T(lang, "cheat_dl_md_all")),
             dpdf=esc(T(lang, "cheat_dl_pdf")), cmd=esc(T(lang, "cheat_cmd")), head=head, rows=rows)
    script = '<script src="{}/assets/cheat.js?v={}" defer></script>'.format(BASE_PATH, TODAY)
    write("{}/cheatsheet/index.html".format(lang), page(lang, T(lang, "cheat_title") + " | " + SITE, T(lang, "cheat_lead"), "cheatsheet/", body, script=script))
    paths.add("cheatsheet/")


def build_assistant(lang, paths):
    exs = "".join('<button class="tag favchip as-ex" type="button">{}</button> '.format(esc(T(lang, "as_ex%d" % i))) for i in (1, 2, 3))
    body = (
        '<h1>{h}</h1><p class="lead">{lead}</p>'
        '<div class="as-box"><textarea id="as-in" placeholder="{ph}" aria-label="{ph}"></textarea>'
        '<p><button class="btn" id="as-go" type="button">{btn}</button> <button class="btn sec" id="as-ai" type="button">{ai}</button> <span id="as-left" class="tag" hidden></span></p><p><span class="lead">{ex}:</span> {exs}</p></div>'
        '<div id="as-out"></div><div class="note">{disc}</div>'
    ).format(h=esc(T(lang, "as_title")), lead=esc(T(lang, "as_lead")), ph=esc(T(lang, "as_ph")), btn=esc(T(lang, "as_btn")),
             ex=esc(T(lang, "as_ex")), exs=exs, disc=esc(T(lang, "as_disclaimer")), ai=esc(T(lang, "as_ai_btn")))
    cfg = {"idx": "{}/assets/assistant-{}.json".format(BASE_PATH, lang),
           "t": {k: T(lang, k) for k in ("as_none", "as_step", "as_values", "as_open", "as_ai_login", "as_ai_busy", "as_ai_err", "as_ai_quota", "as_ai_badge", "as_ai_left", "as_ai_refused", "as_ai_note")},
           "v": {v: vlabel(v) for v in VENDORS}, "url": SITECFG.get("supabase_url", ""), "key": SITECFG.get("supabase_key", ""),
           "login": lurl(lang, "login/")}
    script = '<script src="' + BASE_PATH + '/assets/vendor/supabase.js"></script><script id="as-cfg" type="application/json">{}</script><script src="{}/assets/assistant.js?v={}" defer></script><script src="{}/assets/assistant-tools.js?v={}" defer></script>'.format(
        json.dumps(cfg, ensure_ascii=False).replace("</", "<\\/"), BASE_PATH, TODAY, BASE_PATH, TODAY)
    write("{}/assistant/index.html".format(lang), page(lang, T(lang, "as_title") + " | " + SITE, T(lang, "as_lead"), "assistant/", body, script=script))
    paths.add("assistant/")


def build_community(lang, paths):
    opts = "".join('<option value="{}">{}</option>'.format(v, vlabel(v)) for v in VENDORS)
    body = (
        '<h1>{h}</h1><p class="lead">{lead}</p>'
        '<div id="com-msg" class="msg" hidden></div>'
        '<form id="com-form" class="box wide" hidden><h2 style="margin-top:0">{ft}</h2>'
        '<label for="c-title">{lt}</label><input id="c-title" maxlength="120" required>'
        '<label for="c-vendor">{lv}</label><select id="c-vendor">{opts}</select>'
        '<label for="c-cmds">{lc}</label><textarea id="c-cmds" maxlength="2000" rows="6" required spellcheck="false"></textarea>'
        '<label for="c-desc">{ld}</label><textarea id="c-desc" maxlength="600" rows="3"></textarea>'
        '<p><button class="btn" id="c-btn" type="submit">{fb}</button></p></form>'
        '<p id="com-login" hidden>{lg} <a class="btn sec" href="{loginurl}">{lgb}</a></p>'
        '<h2>{lt2}</h2><div id="com-list"></div>'
    ).format(h=esc(T(lang, "com_title")), lead=esc(T(lang, "com_lead")), ft=esc(T(lang, "com_form_title")), lt=esc(T(lang, "com_f_title")),
             lv=esc(T(lang, "com_f_vendor")), opts=opts, lc=esc(T(lang, "com_f_cmds")), ld=esc(T(lang, "com_f_desc")), fb=esc(T(lang, "com_f_btn")),
             lg=esc(T(lang, "com_login")), loginurl=lurl(lang, "login/"), lgb=esc(T(lang, "com_login_btn")), lt2=esc(T(lang, "com_list_title")))
    cfg = {"url": SITECFG.get("supabase_url", ""), "key": SITECFG.get("supabase_key", ""),
           "t": {k: T(lang, k) for k in ("com_ok", "com_err", "com_empty", "com_unavail", "com_copy", "com_copied", "com_by")},
           "v": {v: vlabel(v) for v in VENDORS}}
    script = '<script src="{b}/assets/vendor/supabase.js"></script><script id="com-cfg" type="application/json">{c}</script><script src="{b}/assets/community.js?v={t}" defer></script>'.format(
        b=BASE_PATH, c=json.dumps(cfg, ensure_ascii=False).replace("</", "<\\/"), t=TODAY)
    write("{}/community/index.html".format(lang), page(lang, T(lang, "com_title") + " | " + SITE, T(lang, "com_lead"), "community/", body, script=script))
    paths.add("community/")



def build_digital_product(lang, paths):
    import json
    tr = lang == "tr"
    catalog_file = ROOT / "products" / "catalog.json"
    products = json.loads(catalog_file.read_text(encoding="utf-8")).get("products", []) if catalog_file.exists() else []
    cards = []
    for product in products:
        title = product["title_tr" if tr else "title_en"]
        subtitle = product["subtitle_tr" if tr else "subtitle_en"]
        slug = product["slug"]
        detail_path = "products/" + slug + "/"
        cards.append('<article class="card"><h2><a href="{}">{}</a></h2><p>{}</p><p><strong>$19</strong> · {}</p></article>'.format(
            esc(lurl(lang, detail_path)), esc(title), esc(subtitle), esc("Tek seferlik" if tr else "One-time")))
        topic_html = "".join("<li>{}</li>".format(esc(x)) for x in product.get("topics", []))
        command_html = []
        for idx, command in enumerate(product.get("commands", []), 1):
            blocks = []
            for label, key in [("Cisco IOS / IOS-XE","cisco"),("Huawei VRP","huawei"),("Aruba AOS-S / AOS-CX","aruba")]:
                blocks.append("<h4>{}</h4><pre><code>{}</code></pre>".format(label, esc(command[key])))
            risk = command.get("risk", "read")
            risk_label = ({"read":"Salt okunur","test":"Test/teşhis","change":"Yapılandırma değişikliği"} if tr else {"read":"Read-only","test":"Test/diagnostic","change":"Configuration change"}).get(risk, risk)
            command_html.append('<section class="card"><h3>{}. {}</h3>{}<p class="tag">{}</p></section>'.format(idx, esc(command["name"]), "".join(blocks), esc(risk_label)))
        note = ("Komut sözdizimi cihaz modeli ve yazılım sürümüne göre değişebilir. Aruba AOS-S ve AOS-CX farklıdır. Üretimde kullanmadan önce tam model/sürüm üzerinde laboratuvarda doğrulayın. Değişiklik komutlarını bakım penceresi ve geri dönüş planı olmadan uygulamayın."
                if tr else "Syntax varies by model and software release. Aruba AOS-S and AOS-CX differ. Validate on the exact model/release in a lab before production. Do not apply changes without a maintenance window and rollback plan.")
        checkout = str(SITECFG.get("digital_product_checkout_url", "")).strip()
        cta = ('<a class="btn" href="{}" rel="noopener">{}</a>'.format(esc(checkout), "Satın al · $19" if tr else "Buy · $19")
               if checkout.startswith("https://") else '<span class="tag">{}</span>'.format("Satış bağlantısı hazırlanıyor" if tr else "Checkout link pending"))
        body = '<div class="crumbs"><a href="{}">{}</a> › {}</div><h1>{}</h1><p class="lead">{}</p><div class="pricebox"><strong class="newprice">$19</strong> <span class="tag">{}</span></div><h2>{}</h2><ul>{}</ul><h2>{}</h2><div class="grid">{}</div><div class="note">{}</div><p>{}</p>'.format(
            lurl(lang), esc(T(lang,"crumb_home")), esc("Network Command Packs" if not tr else "Ağ Komut Paketleri"),
            esc(title), esc(subtitle), esc("Tek seferlik ödeme" if tr else "One-time payment"),
            esc("Kapsam" if tr else "Coverage"), topic_html,
            esc("Komut referansı" if tr else "Command reference"), "".join(command_html), esc(note), cta)
        write("{}/{}index.html".format(lang, detail_path), page(lang, title + " | NetCmd", subtitle, detail_path, body))
        paths.add(detail_path)
    listing_path = "products/network-command-packs/"
    listing_title = "10 Ağ Komut Paketi" if tr else "10 Network Command Packs"
    listing_lead = ("Ağ operasyonları için 10 ayrı uzmanlık paketi. Her pakette Türkçe ve İngilizce komut referansı bulunur."
                    if tr else "Ten focused network operations packs, each with Turkish and English command references.")
    listing_body = '<h1>{}</h1><p class="lead">{}</p><div class="grid">{}</div>'.format(esc(listing_title), esc(listing_lead), "".join(cards))
    write("{}/{}index.html".format(lang, listing_path), page(lang, listing_title + " | NetCmd", listing_lead, listing_path, listing_body))
    paths.add(listing_path)
    legacy_path = "products/network-command-pack/"
    legacy_body = '<h1>{}</h1><p class="lead">{}</p><p><a class="btn" href="{}">{}</a></p>'.format(
        esc(listing_title), esc(listing_lead), esc(lurl(lang, listing_path)), esc("10 paketi incele" if tr else "Explore all 10 packs"))
    write("{}/{}index.html".format(lang, legacy_path), page(lang, listing_title + " | NetCmd", listing_lead, legacy_path, legacy_body))
    paths.add(legacy_path)

def write_meta(sitemap_paths):
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" xmlns:xhtml="http://www.w3.org/1999/xhtml">',
    ]
    for p in sorted(sitemap_paths):
        for lang in LANGS:
            lines.append("<url><loc>{}</loc><lastmod>{}</lastmod>".format(esc(full("{}/{}".format(lang, p))), TODAY))
            for l in LANGS:
                lines.append('<xhtml:link rel="alternate" hreflang="{}" href="{}"/>'.format(l, esc(full("{}/{}".format(l, p)))))
            lines.append('<xhtml:link rel="alternate" hreflang="x-default" href="{}"/></url>'.format(esc(full("tr/" + p))))
    lines.append("</urlset>")
    write("sitemap.xml", "\n".join(lines))
    write("robots.txt", "User-agent: *\nAllow: /\nSitemap: {}/sitemap.xml\n".format(BASE_URL))
    write(".nojekyll", "")
    if ADSENSE:
        write("ads.txt", "google.com, {}, DIRECT, f08c47fec0942fa0\n".format(ADSENSE.replace("ca-", "")))

    links = "".join('<p><a href="{}/{}/">{}</a></p>'.format(BASE_PATH, l, LANG_NAMES[l]) for l in LANGS)
    alts = "".join('<link rel="alternate" hreflang="{}" href="{}">'.format(l, esc(full(l + "/"))) for l in LANGS)
    alts += '<link rel="alternate" hreflang="x-default" href="{}">'.format(esc(full("tr/")))
    root = (
        '<!doctype html><html lang="tr"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        "<title>{site}</title>{alts}<style>{css}</style></head><body><main>"
        "<h1>{site}</h1>{links}</main><script>{js}</script></body></html>"
    ).format(
        site=esc(SITE), alts=alts, css=CSS, links=links,
        js=ROOT_JS.replace("__BASE__", BASE_PATH),
    )
    write("index.html", root)
    nf = (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1"><title>404</title><style>{css}</style></head>'
        '<body><main><h1>404</h1><p>{t} · {e} · {a}</p>{links}</main></body></html>'
    ).format(
        css=CSS, t=esc(T("tr", "not_found")), e=esc(T("en", "not_found")), a=esc(T("ar", "not_found")), links=links
    )
    write("404.html", nf)


def main():
    items = load()
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir()
    shutil.copytree(ROOT / "assets", OUT / "assets")
    (OUT / "assets" / "site.css").write_text(CSS, encoding="utf-8")
    sitemap_paths = set()
    total = 0
    for lang in LANGS:
        paths = set()
        for it in items:
            build_command(lang, it, items, paths)
            for a, b in permutations(vends(it), 2):
                if not pair_ok(a, b):
                    continue
                build_pair(lang, it, a, b, paths)
        cats = build_categories(lang, items, paths)
        build_home(lang, items, cats, paths)
        build_projects(lang, paths)
        build_digital_product(lang, paths)
        build_support(lang, paths)
        build_legal(lang, paths)
        build_auth(lang, paths)
        build_tools(lang, paths)
        build_premium(lang, paths)
        build_cheatsheet(lang, items, paths)
        build_assistant(lang, paths)
        build_community(lang, paths)
        build_indexes(lang, items)
        total += len(paths)
        # arama motoru için: auth sayfaları (noindex) sitemap dışında
        sitemap_paths |= {p for p in paths if p not in ("signup/", "login/", "account/", "forgot/", "reset/") and p not in NOINDEX_PATHS}
    write_meta(sitemap_paths)
    if not SITECFG.get("contact_email", "").strip():
        log.warning("site.json contact_email boş: İade/Mesafeli Satış sayfalarında iletişim adresi görünmüyor (satış öncesi doldurun)")
    sc = SITECFG.get("seller") or {}
    if not (str(sc.get("address", "")).strip() and str(sc.get("tax_no", "")).strip()):
        log.warning("site.json seller.address / seller.tax_no boş: Mesafeli Satış satıcı bilgisi eksik (satış öncesi doldurun)")
    if not iban_cfg():
        log.warning("IBAN paneli kapalı: BANK_IBAN ve BANK_HOLDER ortam değişkenlerini ayarlayın (BANK_NAME isteğe bağlı)")
    log.info("SEO: %d çeviri yolu noindex (x%d dil), sitemap'te %d yol; analytics=%s",
             len(NOINDEX_PATHS), len(LANGS), len(sitemap_paths), analytics_cfg()[0] or "kapalı")
    log.info("Tamam: %d sayfa (%d dil) -> %s (BASE_URL=%s)", total, len(LANGS), OUT, BASE_URL)


if __name__ == "__main__":
    main()
