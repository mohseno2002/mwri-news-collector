#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""مجمّع أخبار مرصد الري الذكي — يعمل على GitHub Actions (مستودع عام)
نفس منطق news-central 1.2 حرفياً: زوايا من sources-config.js المنشور، جلب من
جوجل نيوز بموجات ≤8، تنزيع XML بلا تصنيف، تفريد بالعنوان المطبَّع، سقف 40/زاوية
و600 إجمالاً، كتابة data/central/news فى Firebase بحارس hash، ونبضة /mwri/jobs.
لا أسرار: القاعدة تقبل الكتابة داخل /mwri بقواعدها الحالية.
"""
import hashlib, json, os, re, sys, time, urllib.parse, urllib.request, concurrent.futures as cf
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

RTDB = "https://ismailia-64500-default-rtdb.europe-west1.firebasedatabase.app"
NEWS_URL = RTDB + "/mwri/apps/irrigation-social-monitor/data/central/news.json"
JOB_URL = RTDB + "/mwri/jobs/news-central.json"
BRIEF_URL = RTDB + "/mwri/apps/irrigation-social-monitor/data/central/brief.json"
# موجز اليوم: يُحسب مرة كل ١٥ دقيقة على الأكثر عبر بوابة الذكاء (مفتاح
# التطبيق فى سرّ MWRI_AI_KEY). غيابه = لا موجز، والجولة تكمل كما هى.
AI_KEY = os.environ.get("MWRI_AI_KEY") or ""
BRIEF_MIN_GAP_SEC = 900
# ٨/٩/٢٠٢٦ — مصدران بالترتيب لا واحد. الجذر المقيس: GitHub Pages للتطبيق
# أُطفئت (has_pages=false ⇒ «Site not found») فردّ الرابط 404 على كل جولة،
# فخرج المجمّع برمز 2 كل ٢٥ دقيقة ولم يُجمع خبر جوجل واحد لثلاث ساعات — بينما
# وركر كلاودفلير يخدم نفس الملف بايتاً ببايت (٢٠٢١٤). الوركر أولاً لأنه أصل
# التطبيق الحى، وPages احتياطاً فتتعافى القراءة تلقائياً لو أُعيد تفعيلها.
SOURCES_URLS = ["https://irrigation-social-monitor.mohseno2002.workers.dev/sources-config.js",
                "https://mohseno2002.github.io/irrigation-social-monitor/sources-config.js"]
SOURCES_URL = os.environ.get("COLLECT_SOURCES_URL") or SOURCES_URLS[0]  # التجاوز للمسبار وحده
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128 Safari/537.36 MWRI-NewsCollector/1.0"
NEWS_DAYS, NEWS_LIMIT, FEED_LIMIT, WAVE, WAVE_GAP, TIMEOUT, RETRIES = 7, 800, 40, 4, 1.5, 15, 2
# SLICE: عدد الزوايا لكل جولة. الحدّ الخطر مقيس ٣/٩: ~٢٨٠٠ طلب/يوم من مخرج
# واحد يُسقط المخرج كله (سقط Cloudflare دائماً وSupabase مؤقتاً).
# ٥/٩/٢٠٢٦ — رُفع إلى المسح الكامل بعد مسبار على هذا المخرج نفسه (ورك فلو
# مؤقت للقراءة فقط، أُزيل بعد التقييم): مسحان كاملان لزوايا جوجل الـ٢١
# بينهما هدنة دقيقة ⇒ ١٩/٢١ ناجحة فى الاثنين · **صفر محجوبة** · ١٨٫٩ ث
# و١٦٫٨ ث · وأربع عشرة زاوية بلغت سقف الأربعين عنصراً. (الفاشلتان مجموعتا
# فيسبوك بموجز فارغ من جوجل، لا حظر.)
# الحمل عند جولتين بالساعة: ٢١ × ٤٨ = ~١٠٠٨ طلب/يوم، أى ثلث الحدّ الخطر.
# المكسب ليس التوفير بل اكتمال الصورة: لقطة متّسقة فى جولة واحدة بدل رُبع
# صورة تتجمّع على ثلاث جولات، وتسقط معها مماحكة المؤشّر الدوّار.
# آلية التناوب تبقى فى الكود: خفض SLICE يعيدها فوراً إن تغيّرت عتبة جوجل.
SLICE = 60
SOFT_RETRY_PAUSE = 6.0
# ٦/٩/٢٠٢٦ — نافذة الاستعلام: كانت when:7d فى كل جولة، وهى **سبب توقف دخول
# الجديد**. موجز بحث جوجل بنافذة أسبوع يرجع مجموعة مرتَّبة بالصلة لا بالتاريخ،
# فيثبت على «أفضل الأسبوع» ولا يدخله خبر اليوم. مقيس ٦/٩ بنفس الاستعلام ونفس
# الرؤوس ونفس المخرج، الفارق النافذة وحدها:
#   general_ry: أحدث عنصر ١١٫٧ س عند 7d  ←  ٠٫٧ س عند 1d
#   canals    : ١٢٫٤ س وصفر عنصر <١٢س     ←  ٢٫٩ س وستة عناصر
#   delta     : ٦٫٢ س وسبعة                ←  ١٫٠ س وسبعة عشر
# فالجولة العادية صارت 1d (الطزاجة)، وكل ساعة مسحة 7d تلتقط ما
# تأخّرت فهرسته أو ما لم يظهر فى نافذة اليوم. الأرشيف لا يتأثر: الدمج يحتفظ
# بالقديم NEWS_DAYS أيام أياً كانت نافذة الجلب.
FETCH_DAYS_FAST = 1
FETCH_DAYS_SWEEP = NEWS_DAYS
SWEEP_INTERVAL_SEC = 60 * 60
# سقف تنزيع الكتل قبل الترتيب الزمنى — حماية من موجز ضخم لا قصّ للأحدث.
PARSE_MAX = 200
# تجربة جافة: تقرأ وتجلب ولا تكتب حرفاً فى القاعدة الحية (مسبار قبل الرفع).
DRY = os.environ.get("COLLECT_DRY") == "1"
FEED_RE = re.compile(r'\{\s*id:\s*"([^"]+)",\s*name:\s*"([^"]+)",\s*query:\s*(?:\'([^\']*)\'|"([^"]*)")(?:\s*,\s*tier:\s*"([^"]+)")?\s*\}')
GRP_RE = re.compile(r'\{\s*slug:\s*"([^"]+)",\s*nm:\s*"([^"]+)"')

def http(url, method="GET", body=None, headers=None, timeout=TIMEOUT):
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    h = {"User-Agent": UA}; h.update(headers or {})
    if data is not None: h["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, method=method, headers=h)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status, r.read().decode("utf-8", "replace")

def write(url, method, body, timeout=30):
    """كل كتابة فى القاعدة تمرّ من هنا — لتُمنع كلها فى التجربة الجافة."""
    if DRY:
        print("  (جافة) %s %s ← %d مفتاحاً" % (method, url.rsplit("/", 1)[-1], len(body or {})))
        return 0, ""
    return http(url, method, body, timeout=timeout)

# ===== بوابة الصلة — وضع القياس (٥/٩/٢٠٢٦) =====
# تسِم ولا تحذف. السبب: البوابة تُسقط عند الإدخال فما تُسقطه لا يعود، فتُشغَّل
# أولاً بلا حذف ليُحكَم على عيّنتها. معايرة على لقطة ٨٠٠ عنصر حيّة:
#   عتبة ٢ → يبقى ٥٦٪ · عتبة ٣ → ٣٦٪ · عتبة ٤ → ٣٢٪
#   عند العتبة ٣: تمرّ كل الأخبار المهنية المختبَرة (إزالة ١٠٢٤ تعدياً · ضبط
#   نهر النيل · سد النهضة · الصرف المغطى · شكاوى مياه الشرب)، ويُرفض ٨٨٪ من
#   أخبار الحوادث. والحجم ٣٦٢ ك.ب ← ١٣٠ ك.ب لو فُعِّل الحذف.
# فخّان مقيسان بُنيا فى القواعد:
#   ١) المطابقة بالكلمة الكاملة بعد تجريد السوابق — «ري» جزء من «الطريق»
#      و«السد» من «تسديد»، والمطابقة الجزئية رفعت الدقة كذباً من ٤٣٪ إلى ٧٩٪.
#   ٢) النفى يسقط أمام الدليل المهنى القوى — «ضبط» و«إزالة» كلمات حوادث،
#      وهما صميم العمل فى «ضبط نهر النيل» و«إزالة تعديات».
# ٦/٩/٢٠٢٦ — بوابة الصلة تعمل بالحذف، وبقاموس التطبيق نفسه لا بقاموس مستقل.
# القياس الذى حسم الشكل: بوابة القياس القديمة (score/CORE) كانت ستُسقط ٣٦ خبراً
# يقبلها التطبيق — منها بيان الوزارة عن الوفد الصينى و«السد العالى» — لأن
# قوائمها كانت بـ«ال» بينما المُقطِّع ينزعها فلا تتطابق أبداً. فبدل قاموسين
# يختلفان: القاموس واحد فى sources-config.js (MWRI_SOURCES.relevance) يقرأه
# التطبيق والمجمّع، والقواعد هنا نقلٌ حرفى لدالة relevant() فى التطبيق —
# مُثبَت بمسبار تطابق ٧٩٠/٧٩٠ على اللقطة الحية. الأثر: ما يصل للجهاز هو ما
# كان سيُعرض فعلاً، والحجم يهبط بقدر الضجيج المحذوف.
REL_DICT = None   # يُملأ فى load_feeds؛ None = البوابة معطَّلة (تمرير كامل)
REL_DICT_RE = re.compile(r"var relevanceDict\s*=\s*(\{[\s\S]*?\});")
def load_relevance(js):
    try:
        m = REL_DICT_RE.search(js)
        d = json.loads(m.group(1))
        for k in ("strong", "offScope", "bank", "waterIssue", "agri"):
            if not isinstance(d.get(k), list) or not d[k]: raise ValueError("relevance." + k)
        return d
    except Exception as e:
        print("قاموس الصلة غير متاح — البوابة معطَّلة هذه الجولة:", e); return None

def norm_ar(v):
    return re.sub(r"[\u064B-\u065F\u0670\u0640]", "", clean(v)).replace("أ", "ا").replace("إ", "ا").replace("آ", "ا").replace("ٱ", "ا").replace("ى", "ي")
WORD_CH = re.compile(r"[\u0600-\u06FF0-9\u0660-\u0669]")
def phrase_hit(text, phrase):
    t = norm_ar(text); p = norm_ar(phrase)
    if not p: return False
    at = t.find(p)
    while at >= 0:
        before = t[at - 1] if at > 0 else ""
        after = t[at + len(p)] if at + len(p) < len(t) else ""
        if not (before and WORD_CH.match(before)) and not (after and WORD_CH.match(after)): return True
        at = t.find(p, at + 1)
    return False
def any_of(text, words): return any(w and w in text for w in words)
MINISTRY_LEAD = re.compile(r"^\s*[«\"'“]?(?:الري|الرى)[»\"'”]?\s*[:：]")
BANK_ABUDHABI = re.compile(r"مصرف\s+ا?بو\s*ظبي(?:\s+الاسلامي)?")
def relevant(text, d):
    """نقل حرفى لدالة relevant() فى index.html (بيلد 2.03)."""
    t = clean(text)
    # ٢٨/٩/٢٠٢٦ (2.03) — علامة بلد آخر بلا علامة مصرية تُسقط الخبر قبل المرساة
    # (وزير رى الجزائر · منسوب أنهار فيتنام). المفتاحان اختياريان: غيابهما = بلا أثر.
    if any(phrase_hit(t, w) for w in d.get("foreign") or []) and not any(phrase_hit(t, w) for w in d.get("egypt") or []):
        return False
    # ٧/٩/٢٠٢٦ — مرساة الوزارة تغلب الاستبعاد (مطابق لـ1.97 فى التطبيق)
    if MINISTRY_LEAD.match(t): return True
    for a in d.get("anchor") or []:
        if phrase_hit(t, a): return True
    if any_of(t, d["offScope"]): return False
    for w in d["strong"]:
        if phrase_hit(t, w): return True
    drain = BANK_ABUDHABI.sub(" ", norm_ar(t))
    if phrase_hit(drain, "مصرف") and not any_of(t, d["bank"]): return True
    return any_of(t, d["waterIssue"]) and any_of(t, d["agri"])
def gate_text(r): return clean(r.get("title"))[:190] + " " + clean(r.get("summary"))[:420]

def load_feeds():
    try:
        urls = [SOURCES_URL] + [u for u in SOURCES_URLS if u != SOURCES_URL]
        js, why = None, ""
        for u in urls:
            try:
                _, js = http(u, timeout=15); break
            except Exception as ex:
                why += "%s: %s | " % (u.split("/")[2], ex); js = None
        if js is None: raise RuntimeError(why.strip(" |"))
        full_js = js
        # ٥/٩/٢٠٢٦ — قصّ الملف عند قائمة المتقاعدين قبل التنزيع. التنزيع هنا
        # بتعبير نمطى على الملف كله لا بقراءة الكائن المُصدَّر، فإخراج زاوية
        # من centralFeeds وحده لا يوقفها: مقيس اليوم — بعد تقاعد ١٦ زاوية ظل
        # المجمّع يحمّل ٤٢ زاوية بدل ٢٦ لأنه التقط قائمة المتقاعدين أيضاً.
        js = js.split("var retiredFeeds")[0]
        feeds = [{"id": m[0], "name": m[1], "query": m[2] if m[2] else m[3], "tier": m[4] or "fast"} for m in FEED_RE.findall(js)]
        # priorityGroups للعرض فقط؛ لا تُعاد إلى زوايا الجمع المتقاعدة.
        # القاموس يُحمَّل هنا فى متغير الوحدة لا فى قيمة الرجوع — توقيع load_feeds
        # عقدٌ تعتمد عليه test_schedule.py (تعارض توقيع الدوال: درس مقيَّد فى البنك).
        global REL_DICT
        REL_DICT = load_relevance(full_js)
        if len(feeds) >= 10: return feeds, "sources-config.js"
        raise RuntimeError("parsed %d" % len(feeds))
    except Exception as e:
        print("sources-config.js غير متاح:", e); sys.exit(2)

def clean(v): return re.sub(r"\s+", " ", str(v or "")).strip()
def decode(v):
    s = re.sub(r"<!\[CDATA\[([\s\S]*?)\]\]>", r"\1", str(v or ""))
    s = re.sub(r"&nbsp;", " ", s, flags=re.I); s = re.sub(r"&quot;", '"', s, flags=re.I)
    s = re.sub(r"&#0?39;|&apos;", "'", s, flags=re.I); s = re.sub(r"&lt;", "<", s, flags=re.I)
    s = re.sub(r"&gt;", ">", s, flags=re.I); s = re.sub(r"&amp;", "&", s, flags=re.I)
    return re.sub(r"&#(\d+);", lambda m: chr(int(m.group(1))), s)
def strip(v): return clean(re.sub(r"<[^>]*>", " ", decode(v)))
def field(block, name):
    m = re.search(r"<" + name + r"(?:\s[^>]*)?>([\s\S]*?)</" + name + ">", block, re.I)
    return decode(m.group(1)) if m else ""
def feed_url(q, days=FETCH_DAYS_FAST):
    # زاوية قيمتها رابط كامل = موجز مباشر تُجلب كما هى (بوابة الوزارة · بينج ·
    # اليوم السابع · موجزات جوجل غير البحثية). مقيس ٣/٩: /search وحده يُخنق.
    q = (q or "").strip()
    if q[:7].lower() == "http://" or q[:8].lower() == "https://": return q
    return "https://news.google.com/rss/search?q=" + urllib.parse.quote(q + " when:%dd" % days, safe="") + "&hl=ar&gl=EG&ceid=EG:ar"

def atom_date(block):
    # أتوم يستعمل ISO 8601 لا صيغة RFC البريدية — و parsedate_to_datetime يسقط
    # عليها فيُختم العنصر بتاريخ اللحظة (تزييف صامت لترتيب الأخبار وقياس التأخير).
    raw = clean(field(block, "updated")) or clean(field(block, "published"))
    if raw:
        try: return datetime.fromisoformat(raw.strip().replace("Z", "+00:00"))
        except Exception: pass
        try: return parsedate_to_datetime(raw)
        except Exception: pass
    return None


def parse_atom(xml, feed):
    """موجز أتوم: <entry> بدل <item>، والرابط فى سمة href لا فى نصّ الوسم."""
    out = []
    for part in re.split(r"<entry[\s>]", xml, flags=re.I)[1:PARSE_MAX + 1]:
        block = re.split(r"</entry>", part, flags=re.I)[0]
        title = strip(field(block, "title"))
        if not title: continue
        url = ""
        links = re.findall(r"<link\b([^>]*)>", block, flags=re.I)
        for attrs in links:
            href = re.search(r'href="([^"]+)"', attrs)
            if not href: continue
            rel = re.search(r'rel="([^"]+)"', attrs)
            if url and rel and rel.group(1).lower() != "alternate": continue
            url = clean(href.group(1))
            if not rel or rel.group(1).lower() == "alternate": break
        summary = strip(field(block, "summary")) or strip(field(block, "content"))
        if summary == title or summary.startswith(title + " "): summary = summary[len(title):].strip()
        pub = atom_date(block) or datetime.now(timezone.utc)
        out.append({"centralRaw": 1, "sourceName": (strip(field(block, "source")) or "موقع إخباري")[:120],
                    "title": title[:190], "summary": (summary or title)[:220], "url": url[:4000],
                    "publishedAt": pub.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z"),
                    "feedId": feed["id"], "feedName": feed["name"]})
    out.sort(key=lambda r: r["publishedAt"], reverse=True)
    return out[:FEED_LIMIT]


def parse_rss(xml, feed):
    # ٦/٩/٢٠٢٦ — القصّ عند FEED_LIMIT كان يتم على **ترتيب الموجز** قبل التنزيع،
    # وموجز البحث غير مرتَّب زمنياً (مقيس: official يرجع ٨٤ عنصراً بترتيب غير
    # تنازلى)، فكان أحدث خبر قد يقع خارج الأربعين ويضيع. الآن: تنزيع الكل ثم
    # ترتيب تنازلى بالتاريخ ثم قصّ — فالمقصوص هو الأقدم دائماً.
    # لا <item> ووُجد <entry> ⇒ موجز أتوم. مسار RSS يبقى كما هو حرفياً.
    if not re.search(r"<item[\s>]", xml, flags=re.I) and re.search(r"<entry[\s>]", xml, flags=re.I):
        return parse_atom(xml, feed)
    out = []
    for part in re.split(r"<item>", xml, flags=re.I)[1:PARSE_MAX + 1]:
        block = re.split(r"</item>", part, flags=re.I)[0]
        title = strip(field(block, "title")); url = clean(field(block, "link"))
        ext = clean(field(block, "guid")) or url or (feed["id"] + "|" + title)
        src = strip(field(block, "source")) or "موقع إخباري"
        summary = strip(field(block, "description"))
        if summary == title or summary.startswith(title + " "): summary = summary[len(title):].strip()
        try: pub = parsedate_to_datetime(clean(field(block, "pubDate")))
        except Exception: pub = datetime.now(timezone.utc)
        if not title: continue
        row = {"centralRaw": 1, "sourceName": src[:120], "title": title[:190], "summary": (summary or title)[:220],
               # ٥/٩/٢٠٢٦ — كان [:1200] فيبتر روابط جوجل الطويلة (مقيس: ٦٧ من ٧٧٢
               # فى اللقطة الحية مبتورة تفتح 400 عند الضغط). الرابط لا يُقصّ.
               "url": url[:4000], "publishedAt": pub.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z"),
               "feedId": feed["id"], "feedName": feed["name"]}
        # externalId محذوف: ٣٩٢ بايت/عنصر بلا استعمال (التفريد بالرابط والعنوان)
        out.append(row)
    out.sort(key=lambda r: r["publishedAt"], reverse=True)
    return out[:FEED_LIMIT]

def fetch_one(url):
    try:
        # CONSENT: جوجل تردّ بصفحة موافقة (أو موجز فارغ) على العناوين التى
        # تصنّفها سحابية/أوروبية ما لم يُرسَل الكوكى. فرضية قيد الاختبار ٣/٩.
        st, body = http(url, headers={"Accept": "application/rss+xml, application/xml, text/xml;q=0.9, */*;q=0.5",
                                      "Accept-Language": "ar-EG,ar;q=0.9",
                                      "Cookie": "CONSENT=YES+cb.20260903-00-p0.ar+FX+111"})
        if "<rss" not in body and "<feed" not in body: return {"ok": False, "why": "ليس RSS (صفحة اعتراض)"}
        # الخنق الناعم من جوجل: HTTP 200 بموجز RSS سليم وصفر <item>. كان يُحسب
        # نجاحاً فلا يدخل errors[] ولا تُعاد محاولته — وهو الفشل السائد فعلاً
        # (مقيس ٣/٩: ١٤/٢٩ زاوية «empty» بلا سبب واحد معلَن).
        if not re.search(r"<(item|entry)[\s>]", body, re.I):
            # عيّنة من ردّ جوجل الحقيقى: الفرق بين «موجز سليم بصفر نتيجة»
            # و«صفحة موافقة/اعتراض» لا يُعرف من رمز الحالة. مقيس ٣/٩: نفس
            # الكود ١٠/١٠ من حاوية أنثروبيك و٠/١٠ من عامل GitHub.
            sample = re.sub(r"\s+", " ", re.sub(r"<[^>]*>", " ", body))[:120].strip()
            return {"ok": False, "why": "موجز فارغ · ردّ جوجل: " + (sample or "(فارغ تماماً)"), "soft": True}
        return {"ok": True, "body": body}
    except urllib.error.HTTPError as e: return {"ok": False, "why": "HTTP %d" % e.code}
    except Exception as e: return {"ok": False, "why": str(e)[:80]}

def fetch_all(urls):
    out = [None] * len(urls)
    def wave(idx):
        with cf.ThreadPoolExecutor(WAVE) as ex:
            for i, r in zip(idx, ex.map(lambda i: fetch_one(urls[i]), idx)): out[i] = r
        time.sleep(WAVE_GAP)
    idx = list(range(len(urls)))
    for s in range(0, len(idx), WAVE): wave(idx[s:s + WAVE])
    # الفشل الصلب (503/شبكة/مهلة) عابر ويُعاد. أما الخنق الناعم فالإلحاح عليه
    # يُعمّقه — مقيس ٣/٩: أربع جولات إلحاح خفضت المنتِج من ٥/١٢ إلى ٧/٢٩ —
    # فله محاولة واحدة بعد هدنة، ثم يُترك لجولة التناوب التالية.
    for attempt in range(1, RETRIES + 1):
        hard = [i for i in idx if not (out[i] and out[i]["ok"]) and not (out[i] or {}).get("soft")]
        if not hard: break
        time.sleep(3 * attempt)
        for s in range(0, len(hard), WAVE): wave(hard[s:s + WAVE])
    soft = [i for i in idx if not (out[i] and out[i]["ok"])]
    if soft:
        time.sleep(SOFT_RETRY_PAUSE)
        for s in range(0, len(soft), WAVE): wave(soft[s:s + WAVE])
    return out

# ===== حلّ روابط جوجل المبهمة إلى الرابط الحقيقى (٥/٩/٢٠٢٦) =====
# مقيس على ٥٠ رابطاً حياً: الفكّ المحلى صفر، التحويلة HTTP صفر (تحوّل إلى
# نفسها)، والمسار العامل: صفحة المقال (توقيع data-n-a-sg + طابع data-n-a-ts)
# ثم نداء batchexecute — ٤٢/٥٠ فى ٥٫٦ ث بخمسة خيوط، والثمانية الباقية كانت
# روابط مبتورة بالقصّ [:1200] لا فشلاً فى الحلّ. نداء غير موثّق من جوجل وقد
# يتغيّر: فشله لا يُسقط خبراً — يبقى الرابط المبهم كما هو.
# المكسب: التفريد بالرابط الحقيقى (الخبر الواحد من ٤ زوايا برابط مبهم مختلف
# كل مرة)، واسم المصدر من النطاق بدل «موقع إخباري»، و~٤٠٠ بايت أقل لكل عنصر.
RESOLVE_BUDGET, RESOLVE_THREADS, RESOLVE_DEADLINE_SEC, RESOLVE_TIMEOUT = 250, 5, 60, 8
GNEWS_ART = "news.google.com/rss/articles/"
HOST_NAMES = {"youm7.com": "اليوم السابع", "shorouknews.com": "بوابة الشروق", "almasryalyoum.com": "المصري اليوم",
    "gate.ahram.org.eg": "بوابة الأهرام", "ahram.org.eg": "الأهرام", "english.ahram.org.eg": "Ahram Online",
    "elwatannews.com": "الوطن", "masrawy.com": "مصراوي", "elbalad.news": "صدى البلد", "cairo24.com": "القاهرة 24",
    "dostor.org": "الدستور", "akhbarelyom.com": "بوابة أخبار اليوم", "vetogate.com": "فيتو", "elfagr.org": "الفجر",
    "sis.gov.eg": "الهيئة العامة للاستعلامات", "mwri.gov.eg": "وزارة الموارد المائية والري", "mfa.gov.eg": "وزارة الخارجية",
    "elaosboa.com": "الأسبوع", "soutalomma.com": "صوت الأمة", "maspero.eg": "ماسبيرو", "darelhilal.com": "دار الهلال",
    "alwafd.org": "الوفد", "gomhuriaonline.com": "الجمهورية", "almalnews.com": "المال", "alborsanews.com": "البورصة",
    "elmuashir.com": "المؤشر", "elmogaz.com": "الموجز", "albawabhnews.com": "البوابة نيوز", "masralarabia.net": "مصر العربية",
    "alnaharegypt.com": "النهار", "egypttoday.com": "Egypt Today", "dailynewsegypt.com": "Daily News Egypt",
    "aljazeera.net": "الجزيرة", "alarabiya.net": "العربية", "skynewsarabia.com": "سكاي نيوز عربية", "bbc.com": "BBC",
    "arabic.rt.com": "RT Arabic", "france24.com": "فرانس 24", "alhurra.com": "الحرة", "independentarabia.com": "اندبندنت عربية",
    "youm7.news": "اليوم السابع", "elkhabar.com": "الخبر", "mubasher.info": "مباشر", "amwalalghad.com": "أموال الغد"}
GENERIC_SRC = ("موقع إخباري", "")
def host_of(u):
    try: h = urllib.parse.urlparse(u).netloc.lower()
    except Exception: return ""
    return h[4:] if h.startswith("www.") else h
def source_from_host(h):
    if not h: return ""
    if h in HOST_NAMES: return HOST_NAMES[h]
    parts = h.split(".")
    for k in range(1, len(parts) - 1):
        if ".".join(parts[k:]) in HOST_NAMES: return HOST_NAMES[".".join(parts[k:])]
    return h   # النطاق نفسه — اسم صادق، والتطبيق يقرأ facebook/addisstandard منه
def resolve_gnews(u):
    """الرابط المبهم → الحقيقى أو None. لا يرفع استثناءً أبداً."""
    try:
        m = re.search(r"/articles/([^?]+)", u)
        if not m: return None
        aid = m.group(1)
        _, html = http(u, headers={"Accept": "text/html"}, timeout=RESOLVE_TIMEOUT)
        sg = re.search(r'data-n-a-sg="([^"]+)"', html); ts = re.search(r'data-n-a-ts="([^"]+)"', html)
        if not (sg and ts): return None
        inner = json.dumps(["garturlreq", [["X", "X", ["en-US", "US"], None, None, 1, 1, "US:en", None, 180,
                            None, None, None, None, None, 0, None, None, [1608992183, 723341000]],
                            "X", "X", 1, [1, 1, 1], 1, 1, None, 0, 0, None, 0], aid, int(ts.group(1)), sg.group(1)])
        body = urllib.parse.urlencode({"f.req": json.dumps([[["Fbv4je", inner, None, "generic"]]])}).encode()
        req = urllib.request.Request("https://news.google.com/_/DotsSplashUi/data/batchexecute", data=body, method="POST",
                                     headers={"User-Agent": UA, "Content-Type": "application/x-www-form-urlencoded;charset=UTF-8"})
        with urllib.request.urlopen(req, timeout=RESOLVE_TIMEOUT) as r: txt = r.read().decode("utf-8", "replace")
        line = [l for l in txt.split("\n") if l.startswith('[["wrb.fr"')]
        real = json.loads(json.loads(line[0])[0][2])[1]
        if isinstance(real, str) and (real[:8].lower() == "https://" or real[:7].lower() == "http://"): return real[:4000]
    except Exception: pass
    return None
def unwrap_cheap(rows):
    """بلا شبكة: رابط بينج التحويلى يحمل الرابط الحقيقى فى معامل url،
       والاسم العام «موقع إخباري» يُشتق من النطاق لأى صف رابطه حقيقى
       (اليوم السابع المباشر وبينج كانا يبقيان عامَّين — مقيس ٥/٩: ١٢٥ صفاً)."""
    n = 0
    for r in rows:
        if not isinstance(r, dict): continue
        u = r.get("url") or ""
        if "bing.com/news/apiclick" in u:
            try:
                real = urllib.parse.parse_qs(urllib.parse.urlparse(u).query).get("url", [""])[0]
                if real[:8].lower() == "https://" or real[:7].lower() == "http://": r["url"] = real[:4000]; u = real
            except Exception: pass
        if clean(r.get("sourceName")) in GENERIC_SRC and GNEWS_ART not in u and u[:4] == "http":
            r["sourceName"] = source_from_host(host_of(u))[:120]; n += 1
    return n
def resolve_rows(rows, budget=RESOLVE_BUDGET, deadline_sec=RESOLVE_DEADLINE_SEC):
    """يحلّ فى مكانه ما لا يزيد على budget رابطاً مبهماً من rows بالترتيب،
       ويقف عند المهلة. يعيد (حُلّ, فشل, فى الانتظار)."""
    pending = [r for r in rows if isinstance(r, dict) and GNEWS_ART in (r.get("url") or "") and not r.get("rf")]
    for r in pending:
        if len(r["url"]) == 1200: r["rf"] = 1   # مبتور من قصّ [:1200] القديم — لا يُحلّ أبداً
    pending = [r for r in pending if not r.get("rf")]
    todo = pending[:max(0, budget)]
    if not todo: return 0, 0, len(pending)
    t0 = time.time(); done = fail = 0
    def one(r):
        if time.time() - t0 > deadline_sec: return None
        return resolve_gnews(r["url"])
    with cf.ThreadPoolExecutor(RESOLVE_THREADS) as ex:
        for r, real in zip(todo, ex.map(one, todo)):
            if real:
                r["url"] = real; done += 1
                if clean(r.get("sourceName")) in GENERIC_SRC or "." in clean(r.get("sourceName")):
                    r["sourceName"] = source_from_host(host_of(real))[:120]
            else:
                fail += 1; r["rf"] = 1   # يُترك كما هو ولا يُعاد فى الجولات التالية
    waiting = sum(1 for r in rows if isinstance(r, dict) and GNEWS_ART in (r.get("url") or ""))
    return done, fail, waiting

def norm_title(v):
    s = re.sub(r"[\u064B-\u065F\u0670\u0640]", "", clean(v)); s = re.sub(r"[أإآٱ]", "ا", s).replace("ى", "ي")
    return re.sub(r"[^\u0600-\u06FFA-Za-z0-9]+", " ", s).strip().lower()
def story_key(v):
    """٦/٩/٢٠٢٦ — مفتاح القصة (مطابق لـstoryKey فى التطبيق): أول ثمانى كلمات من
       العنوان بعد نزع ذيل المصدر. الخبر الواحد كان يعود من زاويتين بذيلين
       مختلفين فيمرّ من التفريد بالعنوان الكامل (مقيس: العقال البحرى ×٣)."""
    head = re.split(r"\s+[-\u2013\u2014|]\s+", clean(v))[0]
    w = [x for x in norm_title(head).split(" ") if len(x) > 1]
    return " ".join(w[:8]) if len(w) >= 4 else ""
# ٨/٩/٢٠٢٦ — تنحيف الحمولة المخزَّنة بلا فقد معلومة:
#   feedName مشتق تماماً من feedId (٢٧ علفاً) وغير مستعمل فى الواجهة إطلاقاً،
#   centralRaw علم ثابت لكل عنصر، وsummary يُحذف حين يكرّر العنوان.
# الوركر يعيد الثلاثة عند التقديم (fatItem)، فالعميل لا يرى أى فرق.
# مقيس على لقطة حية: ٤٣٤ ك.ب -> ٣٧٠ ك.ب لنفس ٥٠٧ عناصر.
def slim_row(r):
    if not isinstance(r, dict):
        return r
    o = dict(r)
    o.pop("feedName", None)
    o.pop("centralRaw", None)
    sm = re.sub(r"\s+", " ", str(o.get("summary") or "")).strip()
    tt = re.sub(r"\s+", " ", str(o.get("title") or "")).strip()
    if sm and tt and (sm == tt or tt.find(sm) >= 0 or sm.find(tt) >= 0):
        o.pop("summary", None)
    return o


def slim_items(rows):
    return [slim_row(r) for r in (rows or [])]


def dedupe(rows):
    # الرابط المحلول يغلب المبهم عند تساوى العنوان — مقيس ٥/٩: الخبر الواحد
    # يعود من زاويتين بطابعَى نشر مختلفين، فكان الأحدث (المبهم) يطرد نسخته
    # المحلولة ويُضيع الحلّ فى كل جولة (٣٠٤ صفاً محلولاً غاب من المدموج).
    best = {}
    for r in rows:
        u = clean(r.get("url") or "")
        if u and GNEWS_ART not in u: best.setdefault(norm_title(r["title"])[:120], (u, r.get("sourceName") or ""))
    rows.sort(key=lambda r: r["publishedAt"], reverse=True)
    seen_u, seen_t, seen_s, out = set(), set(), set(), []
    for r in rows:
        tk = norm_title(r["title"])[:120]
        if GNEWS_ART in (r.get("url") or "") and tk in best:
            r["url"] = best[tk][0]
            if best[tk][1]: r["sourceName"] = best[tk][1]
        uk = clean(r["url"]); sk = story_key(r["title"])
        if (uk and uk in seen_u) or tk in seen_t or (sk and sk in seen_s): continue
        if uk: seen_u.add(uk)
        if sk: seen_s.add(sk)
        seen_t.add(tk); out.append(r)
        if len(out) >= NEWS_LIMIT: break
    return out
def content_hash(items):
    return hashlib.sha256(json.dumps([[i["url"], i["publishedAt"]] for i in items], ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()

def read_json(url, timeout=30):
    try: return json.loads(http(url, timeout=timeout)[1])
    except Exception: return None

def rotate(feeds, cursor):
    """شريحة الجولة: القسمة بالمنبع لا بالعدد.
       ٥/٩/٢٠٢٦ — المصادر التى لا تمرّ بـnews.google.com (بوابة الوزارة ·
       بينج) لا تدخل ميزانية جوجل ولا تُخنق، فتُجلب فى كل جولة بدل مرة كل
       دورة. وزوايا جوجل وحدها هى التى تدور بـSLICE، والمؤشّر يدور على
       قائمتها هى — وإلا تسرّبت المباشرة من الدوران واختلّ الفهرس.
       الفهرس محفوظ فى عقدة المهمة لأن عامل Actions بلا حالة بين الجولات."""
    direct = [f for f in feeds if not feed_url(f["query"]).startswith("https://news.google.com/")]
    goog = [f for f in feeds if feed_url(f["query"]).startswith("https://news.google.com/")]
    n = len(goog)
    if n <= SLICE: return direct + list(goog), 0
    take = [goog[(cursor + k) % n] for k in range(SLICE)]
    return direct + take, (cursor + SLICE) % n

# ٦/٩/٢٠٢٦ — م0 القياس: ختم seenAt (أول مرة رأى المجمّع الخبر) لا يُلمس بعدها،
# وتأخير الوصول = seenAt − publishedAt يُحسب للجديد فى كل جولة. الخطة لا تعد
# بـ«≤١٥ دقيقة» قبل معرفة التأخير الحقيقى لمسار جوجل.
def carry_seen(rows, old_rows, now_ms, prev_at_ms):
    seen = {}
    for r in old_rows:
        v = r.get("seenAt") or prev_at_ms
        if not v: continue
        for k in (clean(r.get("url")), story_key(r.get("title")), norm_title(r.get("title"))[:120]):
            if k and k not in seen: seen[k] = v
    new_rows = []
    for r in rows:
        if r.get("seenAt"): continue
        hit = None
        for k in (clean(r.get("url")), story_key(r.get("title")), norm_title(r.get("title"))[:120]):
            if k and k in seen: hit = seen[k]; break
        r["seenAt"] = hit or now_ms
        if not hit: new_rows.append(r)
    return new_rows

def latency_stats(new_rows, now_ms):
    lags = []
    for r in new_rows:
        try: p = datetime.fromisoformat(r["publishedAt"].replace("Z", "+00:00")).timestamp() * 1000
        except Exception: continue
        lag = (now_ms - p) / 60000.0
        if lag < 0: lag = 0.0
        lags.append((lag, r.get("feedId") or "?"))
    fresh = sorted(l for l, _ in lags if l <= 360)   # الجديد خلال ٦ ساعات فقط — ما فوقها مسحة أسبوعية لا تأخير
    def pct(a, q):
        if not a: return None
        i = min(len(a) - 1, int(round(q * (len(a) - 1)))); return round(a[i], 1)
    by = {}
    for l, f in lags:
        if l <= 360: by.setdefault(f, []).append(l)
    return {"new": len(lags), "fresh": len(fresh), "medianMin": pct(fresh, 0.5), "p90Min": pct(fresh, 0.9),
            "within15": sum(1 for l in fresh if l <= 15), "within60": sum(1 for l in fresh if l <= 60),
            "byFeed": {f: {"n": len(v), "medianMin": pct(sorted(v), 0.5)} for f, v in by.items()}}

def merge_status(prev, results, now, active_ids=None):
    """حالة الزوايا تراكمية: الشريحة الحالية تُحدَّث، وغيرها تحتفظ بآخر
       نتيجة معروفة مع عمرها — وإلا بدت ١٩ زاوية «فارغة» وهى لم تُسأل أصلاً."""
    by_id = {}
    for r in (prev or []):
        if isinstance(r, dict) and r.get("id"): by_id[r["id"]] = dict(r)
    for f, it, why in results:
        by_id[f["id"]] = {"id": f["id"], "name": f["name"], "count": len(it),
                          "state": "ok" if it else "empty", "at": now,
                          "why": ("" if it else (why or "بلا نتائج"))}
    # ٦/٩/٢٠٢٦ — الزاوية التى خرجت من الإعداد تُكنس من الحالة أيضاً (كان الجروبان
    # يظهران «فارغين» بعد ٢٤ ساعة من تقاعدهما).
    if active_ids: by_id = {k: v for k, v in by_id.items() if k in active_ids}
    for r in by_id.values():
        if r.get("at"): r["ageMin"] = int((now - r["at"]) / 60000)
    return list(by_id.values())

# ٥/٩/٢٠٢٦ — بوابة الطلب اليدوى بلا أى سرّ. المسار الأصلى كان: الزر يستدعى
# وركر كلاودفلير فيُطلق workflow_dispatch — وهو يحتاج رمز جيتهب مخزّناً فى
# الوركر. البديل هنا: الزر يكتب طابعاً فى /mwri/jobs/news-central/refreshReq
# (القاعدة تقبل الكتابة داخل /mwri)، وهذه المهمة تعمل كل خمس دقائق فتتخطّى
# فوراً إلا إذا مرّ MIN_GAP_SEC على آخر جمع أو وُجد طلب يدوى لم يُخدَم بعد.
# الجولة المتخطّاة تنتهى فى ثوانٍ ولا تلمس جوجل ولا تكتب اللقطة، فالحمل
# اليومى على جوجل لا يتغيّر: ~٤٨ جولة فعلية لا ٢٨٨.
# ٦/٩/٢٠٢٦ — قراره: الفاصل ٢٥ دقيقة نهاراً (كان ١٥ فى 1.91 فبلغ حمل جوجل ~٩٢/ساعة
# مقابل الآمن المُثبَت ٤٠)، وليلاً من ٨ مساءً إلى ٥ صباحاً بتوقيت القاهرة جولة كل
# ساعة. الساعة بتوقيت القاهرة الحقيقى (zoneinfo) لا بإزاحة ثابتة — التوقيت
# الصيفى يتبدّل فى أكتوبر وأبريل.
DAY_GAP_SEC = 25 * 60
NIGHT_GAP_SEC = 60 * 60
NIGHT_FROM_H, NIGHT_TO_H = 20, 5   # [20:00, 05:00) بتوقيت القاهرة
def cairo_hour(ts):
    try:
        from zoneinfo import ZoneInfo
        return datetime.fromtimestamp(ts, ZoneInfo("Africa/Cairo")).hour
    except Exception:
        return datetime.fromtimestamp(ts, timezone.utc).hour + 3   # احتياط تقريبى
def is_night(ts):
    h = cairo_hour(ts) % 24
    return h >= NIGHT_FROM_H or h < NIGHT_TO_H
def gap_sec(ts): return NIGHT_GAP_SEC if is_night(ts) else DAY_GAP_SEC
MIN_GAP_SEC = DAY_GAP_SEC   # للتوافق مع الاختبارات والحارس؛ القرار الفعلى فى gap_sec()
REQ_MAX_AGE_SEC = 20 * 60

def should_run(job):
    """قرار التشغيل: (يعمل؟, السبب, طابع الطلب المخدوم)."""
    now = time.time()
    try: last = float(job.get("lastAttemptAt") or job.get("last_ok") or 0)
    except Exception: last = 0.0
    gap = now - last
    req = (job.get("refreshReq") or {})
    try: req_at = float(req.get("at") or 0) / 1000.0
    except Exception: req_at = 0.0
    served = 0.0
    try: served = float(job.get("refreshServedAt") or 0) / 1000.0
    except Exception: served = 0.0
    fresh_req = req_at > served and (now - req_at) <= REQ_MAX_AGE_SEC
    if fresh_req: return True, "طلب يدوى", req.get("at")
    need = gap_sec(now)
    if gap >= need: return True, "الدورة المجدولة (%.0f دقيقة · %s)" % (gap / 60, "ليلى" if need == NIGHT_GAP_SEC else "نهارى"), None
    return False, "تخطٍّ — آخر جمع منذ %.0f دقيقة من %d ولا طلب يدوى" % (gap / 60, need / 60), None

def sweep_due(job, now):
    try: last = float(job.get("lastSweepAt") or 0)
    except (TypeError, ValueError): last = 0
    return last <= 0 or now - last >= SWEEP_INTERVAL_SEC

def main():
    started = time.time()
    job = read_json(JOB_URL, timeout=20) or {}
    run, why, served_req = should_run(job)
    print("بوابة:", why)
    # تجاوز البوابة مسموح للمسبار وحده وفى التجربة الجافة فقط — فلا يمكن
    # استعماله لإشعال جولات حقيقية متلاحقة على جوجل.
    if not run and DRY and os.environ.get("COLLECT_FORCE") == "1":
        run, served_req = True, None; print("بوابة: تجاوز (تجربة جافة)")
    if not run:
        sys.exit(0)
    # طابع البداية يمنع إعادة المحاولة المتلاحقة إذا فشلت الجولة أو تبدّل العامل.
    write(JOB_URL, "PATCH", {"lastAttemptAt": int(started)}, timeout=20)
    feeds, src = load_feeds()
    rel_dict = REL_DICT
    try: cursor = int(job.get("cursor") or 0)
    except Exception: cursor = 0
    # عدّاد الدورات محفوظ فى عقدة المهمة (عامل Actions بلا حالة بين الجولات).
    try: round_no = int(job.get("roundNo") or 0) + 1
    except Exception: round_no = 1
    sweep = sweep_due(job, started)
    # ٦/٩/٢٠٢٦ — طبقتان بقراره: الزوايا الموسومة tier:"slow" فى الإعداد (فريدها
    # ≤٢ يومياً بالقياس) تُجلب فى المسحة الساعية وحدها بنافذة الأسبوع؛ والسريعة
    # كل جولة. لا تحذف زاوية — الوسم يتراجع بتعديل كلمة فى الإعداد.
    pool = feeds if sweep else [f for f in feeds if f.get("tier") != "slow"]
    take, next_cursor = rotate(pool, cursor)
    days = FETCH_DAYS_SWEEP if sweep else FETCH_DAYS_FAST
    print("النافذة: when:%dd %s (جولة %d)" % (days, "مسحة أسبوعية" if sweep else "جولة يومية", round_no))
    got = fetch_all([feed_url(f["query"], days) for f in take]); errors = []; results = []
    # ٦/٩/٢٠٢٦ — «موجز فارغ» بنافذة يوم واحد حالة طبيعية لزاوية ضيقة (الشكاوى ·
    # روابط المستخدمين تفرغان أغلب الأيام)، وكانت تُحسب فشلاً كل جولة وتحمل
    # نصّ ردّ جوجل الخام. الخنق الناعم الحقيقى يظهر جماعياً: فإن فرغت ≥٥ زوايا
    # فى جولة واحدة عُدّت أخطاء بسببها، وإلا فحالة «فارغة» بلا خطأ.
    soft_n = sum(1 for g in got if g and not g["ok"] and g.get("soft"))
    mass_empty = soft_n >= 5
    for f, g in zip(take, got):
        why = ""
        if g and g["ok"]:
            items = parse_rss(g["body"], f)
            if not items: why = "موجز بلا عناصر صالحة"
        elif g and g.get("soft") and days == FETCH_DAYS_FAST and not mass_empty:
            items = []; why = "بلا نتائج خلال ٢٤ ساعة"
        else:
            items = []; why = (g or {}).get("why", "?")
            errors.append(f["name"] + ": " + why)
        results.append((f, items, why))
    ok_feeds = sum(1 for _, it, _ in results if it)
    empty = [f["name"] for f, it, _ in results if not it]
    fresh = slim_items(dedupe([r for _, it, _ in results for r in it]))
    now = int(time.time() * 1000)
    cur = read_json(NEWS_URL, timeout=30)
    prev_status = ((cur or {}).get("health") or {}).get("feedStatus") or []

    # الدمج هو الوضع الطبيعى الآن (الجولة تسأل شريحة لا كل الزوايا):
    # الجديد يغلب، والقديم يبقى داخل نافذة ٧ أيام.
    cutoff = (datetime.now(timezone.utc).timestamp() - NEWS_DAYS * 86400) * 1000
    # ٦/٩/٢٠٢٦ — كنس بقايا الزوايا المتقاعدة: بعد تقاعد ١٦ زاوية (٥/٩) ظلّت
    # عناصرها محمولة فى الدمج حتى تبلغ سبعة أيام، فكانت ~٢٥٠ عنصراً عمرها
    # ٣٢–٤٢ ساعة تحتل نصف الشاشة وتُظهر التطبيق واقفاً. الحارس: لا يُكنس شىء
    # إلا إذا حُمّلت قائمة زوايا كاملة (≥٢٠) — قائمة ناقصة كانت ستمحو الأرشيف.
    active_ids = set(f["id"] for f in feeds)
    purge_ok = len(feeds) >= 20
    old_items = []; purged = 0
    for r in ((cur or {}).get("items") or []):
        if not isinstance(r, dict) or not r.get("publishedAt"): continue
        fid = r.get("feedId")
        if purge_ok and fid and fid not in active_ids: purged += 1; continue
        try:
            if datetime.fromisoformat(r["publishedAt"].replace("Z", "+00:00")).timestamp() * 1000 >= cutoff:
                old_items.append(slim_row(r))
        except Exception: continue
    if purged: print("كُنس %d عنصراً من زوايا متقاعدة" % purged)
    merged = dedupe(fresh + old_items)
    # الحلّ **بعد** الدمج والقصّ لا قبله — مقيس ٥/٩: الحلّ قبل الدمج أنفق
    # الميزانية على ٢٩٠ صفاً طازجاً أقدم من حدّ الـ٨٠٠ فسقطت بعد حلّها، وبقى
    # المبهم عند ~٤٤٥ ثلاث جولات. الآن تُحلّ الصفوف التى ستُخزَّن فعلاً (الأحدث
    # أولاً) ثم دمج ثانٍ يطوى ما التقى على رابط حقيقى واحد؛ والنسخة الطازجة
    # المبهمة لخبر محلول سابقاً ترث رابطه داخل dedupe بمفتاح العنوان.
    # محاكاة ٤ جولات على اللقطة الحية: مبهم ٦٧٩ ← ٤٢٨ ← ١٧٨ ← ٤١ (الـ٤١ مبتورة
    # قديمة موسومة rf) · صفر فشل · الحجم ٨٤٣ ← ٧٣٢ ك.ب.
    # البوابة قبل الحلّ: ميزانية حلّ الروابط لا تُنفق على ضجيج سيُحذف.
    gate = {"at": int(time.time() * 1000), "mode": "off", "total": len(merged), "kept": len(merged), "dropped": 0, "dropSample": []}
    if rel_dict:
        keep = [r for r in merged if relevant(gate_text(r), rel_dict)]
        dropped = [r for r in merged if not relevant(gate_text(r), rel_dict)]
        # صمام أمان: تعديل خاطئ فى القاموس لا يمحو اللقطة — لو أسقطت البوابة أكثر
        # من ٩٥٪ من ≥١٠٠ عنصر تتعطّل هذه الجولة وتُعلن السبب، ولا يُحذف شىء.
        if len(merged) >= 100 and len(keep) < 0.05 * len(merged):
            gate.update({"mode": "off", "why": "البوابة أسقطت %d من %d — عُطّلت احتياطاً" % (len(dropped), len(merged))})
            print("بوابة الصلة: تعطيل احتياطى —", gate["why"])
        else:
            merged = keep
            gate.update({"mode": "drop", "kept": len(keep), "dropped": len(dropped),
                         "dropSample": [r.get("title", "")[:90] for r in dropped[:5]]})
            print("بوابة الصلة: يبقى %d من %d (%.0f%%) · حُذف %d" % (len(keep), gate["total"], 100.0 * len(keep) / max(gate["total"], 1), len(dropped)))
    prev_at_ms = (cur or {}).get("at") or 0
    new_rows = carry_seen(merged, old_items, int(started * 1000), prev_at_ms)
    latency = latency_stats(new_rows, int(started * 1000))
    print("تأخير الوصول: جديد %d · طازج %d · وسيط %s د · p90 %s د · ≤١٥د %d" % (latency["new"], latency["fresh"], latency["medianMin"], latency["p90Min"], latency["within15"]))
    r_done, r_fail, r_wait = resolve_rows(merged)
    named = unwrap_cheap(merged)
    if r_done or named: merged = dedupe(merged)
    resolve_stat = {"done": r_done, "fail": r_fail, "waiting": r_wait, "named": named}
    print("حلّ الروابط: %d حُلّ · %d فشل · %d بالانتظار" % (r_done, r_fail, resolve_stat["waiting"]))
    # موجز اليوم — بعد الدمج وحلّ الروابط ليحمل العناوين النهائية. معزول
    # تماماً: أى فشل فيه لا يمسّ اللقطة ولا يغيّر رمز خروج الجولة.
    brief_note = "بلا مفتاح" if not AI_KEY else ""
    if AI_KEY:
        try:
            since = int(started) - int(job.get("briefAt") or 0)
            if since < BRIEF_MIN_GAP_SEC:
                brief_note = "هدنة (%d ث)" % since
            else:
                import daily_brief
                brief, brief_note = daily_brief.build(merged, int(started * 1000), AI_KEY)
                if brief:
                    write(BRIEF_URL, "PUT", brief, timeout=30)
                    write(JOB_URL, "PATCH", {"briefAt": int(started), "brief": {
                        "at": brief["at"], "n": brief["n"], "by": brief["by"]}}, timeout=20)
        except Exception as e:
            brief_note = "تعذّر: " + str(e)[:120]
    print("موجز اليوم:", brief_note)

    status = merge_status(prev_status, results, now, active_ids if purge_ok else None)
    live_ok = sum(1 for r in status if r.get("state") == "ok")
    lat48 = [x for x in ((job.get("latencyLog") or []) if isinstance(job.get("latencyLog"), list) else []) if isinstance(x, dict) and x.get("medianMin") is not None and started * 1000 - (x.get("at") or 0) <= 48 * 3600000]
    med48 = sorted(x["medianMin"] for x in lat48)
    health_latency = {"medianMin": latency["medianMin"], "p90Min": latency["p90Min"], "fresh": latency["fresh"], "within15": latency["within15"],
                      "median48h": (med48[len(med48) // 2] if med48 else None), "rounds48h": len(lat48)}
    health = {"latency": health_latency, "state": "ok" if ok_feeds >= (len(take) + 1) // 2 and len(merged) >= 10 else "degraded",
              "successfulFeeds": live_ok, "totalFeeds": len(feeds),
              "sliceOk": ok_feeds, "sliceSize": len(take), "cursor": cursor,
              "failedFeeds": len(feeds) - live_ok,
              "emptyFeeds": len(empty), "emptyFeedNames": empty[:8],
              "feedStatus": status, "merged": True,
              "window": "%dd" % days, "round": round_no, "purgedRetired": purged,
              "collectionIntervalSec": gap_sec(started), "sweepIntervalSec": SWEEP_INTERVAL_SEC,
              "nextCollectionAt": (int(started) + gap_sec(started)) * 1000,
              "lastSweepAt": int((started if sweep else float(job.get("lastSweepAt") or 0)) * 1000),
              "runMs": int((time.time() - started) * 1000), "errors": errors[:8], "feedsSrc": src,
              "resolve": resolve_stat}
    print("شريحة %d/%d (مؤشر %d→%d) · جديد %d · مدموج %d · %s · %.1fث"
          % (ok_feeds, len(take), cursor, next_cursor, len(fresh), len(merged), health["state"], time.time() - started))
    for e in errors[:6]: print("  ", e)

    h = content_hash(merged)
    stamp = {"at": now, "checkedAt": now, "generatedAt": datetime.now(timezone.utc).isoformat(),
             "by": "central-github", "producer": "github-actions", "health": health}
    if not fresh:
        # لا شىء جديد وصل: تُحدَّث checkedAt والحالة فقط، ويبقى at كما هو.
        # كتابة at جديداً هنا تجعل لقطةً قديمة تبدو «جُمعت الآن» فى التطبيق —
        # وهو الفشل الصامت نفسه فى ثوب الحداثة.
        write(NEWS_URL, "PATCH", {"checkedAt": now, "health": health,
                                 "lastError": (errors or ["لا عناصر جديدة"])[0]}, timeout=30)
        state = "kept(%d)" % len(merged)
    elif cur and cur.get("contentHash") == h and cur.get("items"):
        write(NEWS_URL, "PATCH", dict(stamp, count=len(merged)), timeout=30); state = "unchanged"
    else:
        write(NEWS_URL, "PUT", dict(stamp, schema=1, contentHash=h, count=len(merged),
                                   n=len(merged), items=merged), timeout=60)
        state = "stored(%d+%d→%d)" % (len(fresh), len(old_items), len(merged))

    # النجاح = الشريحة أنتجت. زاوية مخنوقة فى جولة تعود فى جولتها التالية.
    ok = ok_feeds > 0 and bool(merged)
    summary = "%s · نافذة %dd · شريحة %d/%d · زوايا حية %d/%d · عناصر %d · %.0fث" % (
        state, days, ok_feeds, len(take), live_ok, len(feeds), len(merged), time.time() - started)
    try:
        body = {"cursor": next_cursor, "roundNo": round_no,
                "collectionIntervalSec": gap_sec(started), "sweepIntervalSec": SWEEP_INTERVAL_SEC,
                "nextCollectionAt": (int(started) + gap_sec(started)) * 1000,
                "last_run": {"at": int(time.time()), "by": "github-actions",
                                                    "summary": summary, "errors": errors[:6]}}
        if ok: body.update({"last_ok": int(time.time()), "last_err": None, "fail_streak": 0})
        else: body.update({"last_err": (errors or ["?"])[0][:200],
                           "fail_streak": int(job.get("fail_streak") or 0) + 1})
        if sweep: body["lastSweepAt"] = int(started)
        write(JOB_URL, "PATCH", body, timeout=20)
    except Exception as e: print("heartbeat:", e)
    # سجلّ متدحرج لآخر ٩٦ جولة (~يومان) فى عقدة المهمة — منه يُحسب تقرير الـ٤٨ ساعة
    log = [x for x in ((job.get("latencyLog") or []) if isinstance(job.get("latencyLog"), list) else []) if isinstance(x, dict)]
    log.append({"at": int(started * 1000), "roundNo": round_no, "window": "7d" if sweep else "1d", "fresh": latency["fresh"], "medianMin": latency["medianMin"], "p90Min": latency["p90Min"], "within15": latency["within15"], "within60": latency["within60"]})
    log = log[-96:]
    try: write(JOB_URL, "PATCH", {"relevanceGate": gate, "latency": dict(latency, at=int(started * 1000), roundNo=round_no), "latencyLog": log})
    except Exception as e: print("relevanceProbe:", e)
    if served_req:
        # http() يُسلسل الجسم بنفسه — يُمرَّر dict لا bytes. (تعارض توقيع
        # دوال: التمرير المُسلسَل مسبقاً رفعه "Object of type bytes is not
        # JSON serializable" فمرّ الرفع وفشل التسجيل صامتاً فى أول جولة.)
        try: write(JOB_URL, "PATCH", {"refreshServedAt": served_req})
        except Exception as e: print("refreshServedAt:", e)
    print("state:", state)
    sys.exit(0 if ok else 1)

if __name__ == "__main__":
    main()
