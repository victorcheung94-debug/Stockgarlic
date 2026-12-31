#!/usr/bin/env python3
"""Upgrade of Victor's 6-site monitor. Run with existing scheduler and seen.json."""
import datetime as dt
import html
import json
import os
import re
import tempfile
import time
import urllib.request
import urllib.error
from decimal import Decimal, InvalidOperation
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlsplit, urlunsplit
from urllib.robotparser import RobotFileParser
from zoneinfo import ZoneInfo
import xml.etree.ElementTree as ET

BASE='https://firestormgames.co.uk/'
PAGES=['card-games/dragonball-super-card-game','collectables/dragonball-z-collectables','latest-and-pre-release/?show=pre-release','latest-and-pre-release/?show=new-release']
PRODUCT=re.compile(r'https://(www\.)?firestormgames\.co\.uk/[^/?#]*dragon-?ball[^/?#]*$',re.I)
HART='https://gamersathart.co.uk/wp-json/wc/store/v1/products?search=dragon+ball&per_page=100'
SUMMON='https://gamesummon.co.uk/wp-json/wc/store/v1/products?search=dragon+ball&per_page=100'
REPUBLIC='https://www.tabletoprepublic.com/store-products-sitemap.xml'
HAMMER='https://www.hammerheadtcg.co.uk/collections/dragon-ball-pre-orders'
UK=ZoneInfo('Europe/London'); UA='PersonalStockAlert/2.0'; ROBOTS={}; LAST={}; BLOCKED={}
STATE=Path(os.environ.get('SEEN_FILE','seen.json'))
CYCLE_CACHE={}; LAST_SUCCESS={}
DRY_RUN=os.environ.get('DRY_RUN','').lower()=='true'

def clean(v):return ' '.join(html.unescape(str(v or '')).split())
def canonical(url):
    s=urlsplit(url);return urlunsplit((s.scheme,s.netloc,s.path,'',''))

def _read(url):
    p=urlsplit(url);origin=p.scheme+'://'+p.netloc
    if p.scheme!='https' or not p.hostname:raise ValueError('HTTPS URL required')
    if BLOCKED.get(origin,0)>time.time():raise RuntimeError('Host is cooling down after an access restriction')
    time.sleep(max(0,2-(time.monotonic()-LAST.get(origin,0))));LAST[origin]=time.monotonic()
    try:
        req=urllib.request.Request(url,headers={'User-Agent':UA,'Accept':'application/json,text/html,text/xml,*/*;q=0.5'})
        with urllib.request.urlopen(req,timeout=25) as r:
            if urlsplit(r.geturl()).hostname.removeprefix('www.')!=p.hostname.removeprefix('www.'):raise ValueError('Unexpected external redirect')
            b=r.read(6_000_001)
            if len(b)>6_000_000:raise ValueError('Response exceeds 6MB')
            return b.decode('utf-8','replace')
    except urllib.error.HTTPError as e:
        if e.code in (401,403,429):
            try: wait=max(1800,int(e.headers.get('Retry-After','1800')))
            except (AttributeError,ValueError):wait=1800
            BLOCKED[origin]=time.time()+wait
        raise

def get(url):
    if url in CYCLE_CACHE:return CYCLE_CACHE[url]
    p=urlsplit(url);origin=p.scheme+'://'+p.netloc
    if origin not in ROBOTS or time.time()-ROBOTS[origin][0]>86400:
        rp=RobotFileParser();rp.set_url(origin+'/robots.txt')
        try:rp.parse(_read(origin+'/robots.txt').splitlines())
        except urllib.error.HTTPError as e:
            if e.code==404:rp.parse([])
            else:raise
        ROBOTS[origin]=(time.time(),rp)
    rp=ROBOTS[origin][1]
    if not rp.can_fetch(UA,url):raise RuntimeError('robots.txt disallows URL')
    delay=max(rp.crawl_delay(UA) or rp.crawl_delay('*') or 0,2)
    time.sleep(max(0,delay-(time.monotonic()-LAST.get(origin,0))))
    result=_read(url);CYCLE_CACHE[url]=result;return result

def gbp(value,minor=0):
    try:
        x=Decimal(str(value).replace(',',''))/(Decimal(10)**int(minor))
        return str(x.quantize(Decimal('0.01'))) if x>=0 else None
    except (ValueError,TypeError,InvalidOperation):return None

def price_from_text(text):
    m=re.search(r'£\s*([\d,]+\.\d{2})',text)
    return gbp(m[1]) if m else None

def status(text):
    t=clean(text).lower()
    if any(x in t for x in ('out of stock','not in stock','sold out','unavailable','notify me','coming soon')):return False
    if re.search(r'\bin stock\b|\badd to (?:cart|basket)\b',t):return True
    return None

def item(name,buyable,price=None,**extra):return {'name':clean(name),'buyable':buyable,'price_gbp':price,**extra}

class Links(HTMLParser):
    def __init__(self):super().__init__();self.url=None;self.text=[];self.found={}
    def handle_starttag(self,tag,attrs):
        if tag=='a':
            url=canonical(urljoin(BASE,dict(attrs).get('href') or ''));self.url=url if PRODUCT.match(url) else None;self.text=[]
    def handle_data(self,data):
        if self.url:self.text.append(data)
    def handle_endtag(self,tag):
        if tag=='a' and self.url:
            t=clean(' '.join(self.text));prev=self.found.get(self.url)
            # Retain real status when several links point at the same product.
            buy=status(t)
            if t and (prev is None or (prev['buyable'] is None and buy is not None) or len(t)>len(prev['name'])):
                if prev and buy is None:buy=prev['buyable']
                self.found[self.url]=item(t,buy,price_from_text(t) or (prev or {}).get('price_gbp'))
            self.url=None

def firestorm():
    found={}
    for page in PAGES:
        p=Links();p.feed(get(BASE+page));found.update(p.found)
    if not found:raise ValueError('no products found')
    return found

def woo(url,allow_empty=False):
    found={}
    for page in range(1,11):
        try:data=json.loads(get(url+f'&page={page}'))
        except urllib.error.HTTPError as e:
            if e.code==400 and page>1:break
            raise
        if not isinstance(data,list):raise ValueError('unexpected WooCommerce response')
        for p in data:
            prices=p.get('prices') or {};price=gbp(prices.get('price'),prices.get('currency_minor_unit',2)) if prices.get('currency_code')=='GBP' else None
            if price=='0.00':price=None
            state=p.get('is_in_stock') is True and p.get('is_purchasable') is True if isinstance(p.get('is_in_stock'),bool) and isinstance(p.get('is_purchasable'),bool) else None
            # Protected store pages may still expose price; never treat them as buyable on API evidence alone.
            if not p.get('description') and not p.get('short_description') and state is True:state=None
            found[canonical(p['permalink'])]=item(p['name'],state,price)
        if len(data)<100:break
    if not found and not allow_empty:raise ValueError('no product results')
    return found

def hart():return woo(HART)
def summon():return woo(SUMMON)

def lvlup_collections(names):
    found={}
    for name in names:
        for page in range(1,5):
            data=json.loads(get(f'https://lvlupgaming.co.uk/collections/{name}/products.json?limit=250&page={page}'))['products']
            for p in data:
                vs=p.get('variants',[]); known=[v for v in vs if isinstance(v.get('available'),bool)]; available=[v for v in known if v['available']]
                pricevals=[gbp(v.get('price')) for v in (available or known)];pricevals=[x for x in pricevals if x is not None]
                # This is the original user's UK-specific Shopify source. Price currency is unverified on this feed; omit price unless GBP is explicit.
                price=min(pricevals,key=Decimal) if pricevals and p.get('currency')=='GBP' else None
                found['https://lvlupgaming.co.uk/products/'+p['handle']]=item(p['title'],bool(available) if known else None,price)
            if len(data)<250:break
    if not found:raise ValueError('no products found')
    return found

def lvlup():return lvlup_collections(('dragon-ball-super-sealed-pre-order','dragon-ball-super-card-game-sealed'))

class Hills(HTMLParser):
    def __init__(self):super().__init__();self.url=None;self.found={}
    def handle_starttag(self,tag,attrs):
        if tag=='a':
            u=canonical(urljoin('https://www.hillscards.co.uk/',dict(attrs).get('href') or ''))
            self.url=u if re.search(r'/dragon-ball[^/]*-p\d+$',u) else None
            if self.url:
                n=u.rsplit('/',1)[-1].rsplit('-p',1)[0].replace('-',' ');self.found.setdefault(u,item(n,None))
    def handle_data(self,data):
        if self.url and data.strip().lower()=='buy':self.found[self.url]['buyable']=True
        elif self.url and status(data) is False:self.found[self.url]['buyable']=False
    def handle_endtag(self,tag):
        if tag=='a':self.url=None

def hills():
    p=Hills()
    for i in range(1,5):p.feed(get('https://www.hillscards.co.uk/trading-card-games-c78/sealed-products-c92/'+f'dragon-ball-super-card-game-m58?page={i}'))
    if not p.found:raise ValueError('no products found')
    return p.found

def republic():
    root=ET.fromstring(get(REPUBLIC));urls=[x.text for x in root.iter() if x.tag.split('}')[-1]=='loc' and x.text]
    if not urls:raise ValueError('no products in sitemap')
    return {canonical(u):item(u.rsplit('/',1)[-1].replace('-',' '),None,listing_only=True) for u in urls if re.search(r'dragon-?ball',u,re.I)}

# Additions are independent baseline groups so existing items never flood alerts.
SEALED=re.compile(r'booster|starter.deck|double.pack|premium.card|gift.collection|illustration.box|anniversary|devil.fruit|collector.s? (?:box|set)|tin.pack|limited.starter',re.I)
FOREIGN=re.compile(r'\b(?:japanese|korean|chinese)\b',re.I)
TCG_GROUPS=(('one-piece',re.compile(r'one[ -]?piece',re.I)),('naruto',re.compile(r'naruto',re.I)),('dragon-ball',re.compile(r'dragon[ -]?ball|fusion[ -]?world',re.I)))
def relevant(found,group):
    pattern=dict(TCG_GROUPS)[group]
    result={}
    for url,entry in found.items():
        name=entry['name']
        if not pattern.search(name+' '+url) or not SEALED.search(name+' '+url):continue
        # English version of a Japanese anniversary is a legitimate English release.
        if FOREIGN.search(name) and not re.search(r'english',name,re.I):continue
        if group=='naruto' and re.search(r'kayou|mythos',name,re.I):continue
        result[url]={**entry,'group':group}
    return result

HART_ONE='https://gamersathart.co.uk/wp-json/wc/store/v1/products?search=one+piece+card+game&per_page=100'
HART_NARUTO='https://gamersathart.co.uk/wp-json/wc/store/v1/products?search=naruto+card+game&per_page=100'
ROUTE_ONE='https://routeonecards.co.uk/wp-json/wc/store/v1/products?search=one+piece&per_page=100'
def hart_one_piece():return relevant(woo(HART_ONE),'one-piece')
def hart_naruto():return relevant(woo(HART_NARUTO,allow_empty=True),'naruto')
def route_one_piece():return relevant(woo(ROUTE_ONE),'one-piece')
def lvlup_one_piece():return relevant(lvlup_collections(('one-piece-pre-orders','one-piece-card-game-sealed')),'one-piece')
def republic_tcg():
    root=ET.fromstring(get(REPUBLIC))
    urls=[x.text for x in root.iter() if x.tag.split('}')[-1]=='loc' and x.text]
    if not urls:raise ValueError('empty sitemap')
    found={canonical(u):item(u.rsplit('/',1)[-1].replace('-',' '),None,listing_only=True) for u in urls if '/product-page/' in u}
    result={}
    for group,_ in TCG_GROUPS:result.update(relevant(found,group))
    return result

class FireTCG(HTMLParser):
    def __init__(self):super().__init__();self.url=None;self.text=[];self.found={}
    def handle_starttag(self,t,a):
        if t=='a':
            url=canonical(urljoin(BASE,dict(a).get('href') or ''))
            path=urlsplit(url).path
            self.url=url if (urlsplit(url).hostname or '').removeprefix('www.')=='firestormgames.co.uk' and re.fullmatch(r'/[^/]+',path) and path not in ('/one-piece-boosters','/one-piece-decks') and any(p.search(path) for _,p in TCG_GROUPS) else None
            self.text=[]
    def handle_data(self,d):
        if self.url:self.text.append(d)
    def handle_endtag(self,t):
        if t=='a' and self.url:
            name=clean(' '.join(self.text));old=self.found.get(self.url)
            if name and (not old or len(name)>len(old['name'])):
                buy=status(name)
                if buy is None and old:buy=old['buyable']
                self.found[self.url]=item(name,buy,price_from_text(name) or (old or {}).get('price_gbp'))
            self.url=None
def firestorm_one_piece():
    p=FireTCG()
    for page in ('card-games/one-piece-card-game','one-piece-boosters','one-piece-decks','latest-and-pre-release/?show=pre-release'):
        p.feed(get(BASE+page))
    return relevant(p.found,'one-piece')

class Page(HTMLParser):
    def __init__(self,raw):super().__init__();self.links=[];self.parts=[];self.scripts=[];self.ld=False;self.skip=False;self.buf=[];self.feed(raw)
    def handle_starttag(self,t,a):
        a=dict(a)
        if t=='a' and a.get('href'):self.links.append(a['href'])
        if t=='script':self.ld=a.get('type','')=='application/ld+json';self.buf=[];self.skip=True
        if t=='style':self.skip=True
    def handle_endtag(self,t):
        if t=='script':
            if self.ld:
                try:self.scripts.append(json.loads(''.join(self.buf)))
                except ValueError:pass
            self.ld=False;self.skip=False
        if t=='style':self.skip=False
    def handle_data(self,data):
        if self.ld:self.buf.append(data)
        if not self.skip:self.parts.append(data)
    @property
    def text(self):return clean(' '.join(self.parts))

def nodes(x):
    if isinstance(x,list):
        for n in x:yield from nodes(n)
    elif isinstance(x,dict):
        yield x
        for v in x.values():
            if isinstance(v,(dict,list)):yield from nodes(v)

def product_page(raw,url,draw=False,now=None):
    p=Page(raw);now=now or dt.datetime.now(UK);offers=[]
    for n in nodes(p.scripts):
        kinds=n.get('@type',[]);kinds=[kinds] if isinstance(kinds,str) else kinds
        if 'Product' not in kinds:continue
        if n.get('url') and canonical(urljoin(url,n['url']))!=canonical(url):continue
        os_=n.get('offers',[]);os_=[os_] if isinstance(os_,dict) else os_
        for o in os_:
            if not isinstance(o,dict):continue
            a=str(o.get('availability','')).split('/')[-1]
            b=True if a in ('InStock','PreOrder','PreSale','LimitedAvailability') else False if a in ('OutOfStock','SoldOut','Discontinued') else None
            price=gbp(o.get('price')) if o.get('priceCurrency')=='GBP' else None
            if n.get('name'):offers.append(item(n['name'],b,price,stock_status=a))
    buyable=[x for x in offers if x['buyable'] is True];known=buyable or offers
    result=min(known,key=lambda x:Decimal(x['price_gbp']) if x['price_gbp'] is not None else Decimal('Infinity')) if known else None
    if draw and 'product launch draw:' in p.text.lower() and 'free account' in p.text.lower():
        m=re.search(r'Entry closes at\s+(\d{1,2}:\d{2}\s*[AP]M)\s+on\s+(\d{2}/\d{2}/\d{2,4})',p.text,re.I)
        if m:
            try:
                day=dt.datetime.strptime(m[2],'%d/%m/%Y' if len(m[2])==10 else '%d/%m/%y').date();clock=dt.datetime.strptime(m[1].replace(' ',''),'%I:%M%p').time();deadline=dt.datetime.combine(day,clock,UK)
                result=result or item(url.rsplit('/',1)[-1].replace('-',' '),False,price_from_text(p.text));result={**result,'buyable':False,'draw_deadline':deadline.isoformat(),'draw_open':deadline>now}
            except ValueError:pass
    return result

def hammerhead():
    page=Page(get(HAMMER));found={};urls=set()
    for h in page.links:
        u=canonical(urljoin(HAMMER,h));p=urlsplit(u)
        m=re.search(r'/products/([^/]+)$',p.path)
        if p.netloc==urlsplit(HAMMER).netloc and m and re.search(r'dragon-ball|fusion-world',m[1],re.I):urls.add(f'https://{p.netloc}/products/{m[1]}')
    for u in sorted(urls)[:20]:
        try:r=product_page(get(u),u,draw=True)
        except Exception:continue
        if r and not re.search(r'Japanese|Korean|Chinese',r['name'],re.I):found[u]=r
    if not found:raise ValueError('no readable product data')
    return found

def extra_sources():
    # Add approved public product URLs in extra_sources.json; generic JSON-LD only.
    p=Path(os.environ.get('EXTRA_SOURCES','extra_sources.json'))
    if not p.exists():return {}
    cfg=json.loads(p.read_text());found={}
    for s in cfg:
        if not s.get('enabled'):continue
        u=canonical(s['url'])
        try:r=product_page(get(u),u)
        except Exception:continue
        if r:found[u]={**r,'group':s.get('group','retail'),'max_price_gbp':s.get('max_price_gbp')}
    return found

def known_cap(new):
    name=new['name'].lower()
    if not re.search(r'booster (?:box|display)|box.*(?:20|24) packs',name):return None
    if re.search(r'\bcase\b',name):return None
    if re.search(r'\b(?:fb[- ]?13|fb[- ]?14|op[- ]?19|op[- ]?20|eb[- ]?06|eb[- ]?07)\b',name):return '125.75'
    if re.search(r'\b(?:st[- ]?02|st[- ]?03|b33)\b',name) and re.search(r'dragon|fusion|ultra',name):return '125.80'
    if re.search(r'\bpeb[- ]?01\b',name):return '100.67'
    return None

def events(old,new):
    if new.get('draw_open') and (not old or not old.get('draw_open') or old.get('draw_deadline')!=new.get('draw_deadline')):return ['Free allocation draw']
    if old is None:return ['New listing']
    if new.get('buyable') is True and old.get('buyable') is not True:return ['Now available' if old.get('buyable') is False else 'Availability confirmed']
    a=old.get('price_gbp');b=new.get('price_gbp')
    if a is not None and b is not None and new.get('buyable') is True and Decimal(b)<Decimal(a):return ['Price drop']
    return []

def atomic_save(state):
    if DRY_RUN:return
    STATE.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w',dir=STATE.parent,delete=False,encoding='utf-8') as f:
        json.dump(state,f,indent=1,sort_keys=True);f.flush();os.fsync(f.fileno());tmp=f.name
    os.replace(tmp,STATE)

def targets(group):
    t=[]
    if os.environ.get('NTFY_TOPIC'):t.append('ntfy')
    env='DISCORD_WEBHOOK_'+group.upper().replace('-','_')
    if os.environ.get(env):t.append(env)
    elif os.environ.get('DISCORD_WEBHOOK'):t.append('DISCORD_WEBHOOK')
    return t

def notify(target,title,message,link):
    if DRY_RUN:print(f'[dry run: {target}] {title}: {message} {link}');return True
    if target=='ntfy':
        body={'topic':os.environ['NTFY_TOPIC'],'title':title,'message':message,'click':link,'priority':5};url='https://ntfy.sh/'
        headers={'Content-Type':'application/json'}
        if os.environ.get('NTFY_TOKEN'):headers['Authorization']='Bearer '+os.environ['NTFY_TOKEN']
    else:
        url=os.environ[target]
        if not re.fullmatch(r'https://(?:discord\.com|discordapp\.com)/api/webhooks/\d+/[\w-]+',url):raise ValueError('invalid Discord webhook')
        url+='?wait=true';headers={'Content-Type':'application/json'}
        body={'username':'UK Stock Alerts','embeds':[{'title':title[:256],'description':message[:4096],'url':link,'color':0x21a366,'timestamp':dt.datetime.now(dt.timezone.utc).isoformat()}],'allowed_mentions':{'parse':[]}}
    with urllib.request.urlopen(urllib.request.Request(url,json.dumps(body).encode(),headers=headers),timeout=25) as r:
        if target!='ntfy' and not json.load(r).get('id'):raise RuntimeError('Discord message not confirmed')
    return True

def enqueue(state,title,message,link,group):
    ts=targets(group) or (['preview'] if DRY_RUN else [])
    if not ts:raise RuntimeError('No ntfy or Discord destination configured')
    state.setdefault('_pending',[]).append({'title':title,'message':message,'link':link,'remaining':ts})

def flush(state):
    pending=state.setdefault('_pending',[])
    for alert in pending[:]:
        for t in alert['remaining'][:]:
            try:notify(t,alert['title'],alert['message'],alert['link'])
            except Exception as e:print(f'::warning::Notification to {t} failed ({type(e).__name__}); retained');continue
            alert['remaining'].remove(t);atomic_save(state)
        if not alert['remaining']:pending.remove(alert);atomic_save(state)

def main():
    CYCLE_CACHE.clear()
    existed=STATE.exists();seen=json.loads(STATE.read_text()) if existed else {};done=seen.setdefault('_sites',['firestorm'] if existed else [])
    migrated=set(seen.setdefault('_v2_sites',[]))
    if not targets('dragon-ball') and not targets('retail') and not DRY_RUN:raise SystemExit('Configure ntfy and/or Discord before running.')
    if os.environ.get('TEST','').lower()=='true':
        enqueue(seen,'Test alert','Notifications are working',BASE,'dragon-ball');atomic_save(seen);flush(seen)
        if os.environ.get('TEST_ONLY','').lower()=='true':return
    flush(seen);ok=0
    sites=[firestorm,hart,lvlup,hart_one_piece,hart_naruto,lvlup_one_piece,firestorm_one_piece,route_one_piece,republic_tcg]
    # Known refused endpoints excluded unless access is restored with retailer permission.
    # Do not probe alternate URLs on a refusing host.
    if os.environ.get('ENABLE_HAMMERHEAD','').lower()=='true':sites.append(hammerhead)
    if Path(os.environ.get('EXTRA_SOURCES','extra_sources.json')).exists():sites.append(extra_sources)
    for site in sites:
        key=site.__name__
        if key=='republic_tcg' and time.time()-LAST_SUCCESS.get(key,0)<900:continue
        try:found=site()
        except Exception as e:print(f'::warning::{key} check failed ({type(e).__name__}: {e})');continue
        if not found:
            if key in ('hart_naruto','firestorm_one_piece'):
                print(key,'0 products (valid empty catalogue)');ok+=1
                if key not in done:done.append(key)
                migrated.add(key);seen['_v2_sites']=sorted(migrated);atomic_save(seen)
            else:print(f'::warning::{key} returned no matching products; baseline unchanged')
            continue
        ok+=1;LAST_SUCCESS[key]=time.time();print(key,len(found),'products')
        for url,new in found.items():
            old=seen.get(url);group=new.get('group','dragon-ball');cap=new.get('max_price_gbp') or known_cap(new);price=new.get('price_gbp')
            reasons=events(old,new) if key in done else []
            # Expanded parsers now find unavailable listings the old tracker never captured.
            # Quietly baseline unknown listings on the first upgraded scan, but retain true status transitions.
            if key not in migrated and old is None and reasons==['New listing']:reasons=[]
            # New draw deserves an alert even on initial opt-in, because a sold-out listing can still have an open draw.
            if key not in done and new.get('draw_open'):reasons=['Free allocation draw']
            if new.get('buyable') is None and old and old.get('buyable') is not None:state_item={**new,'buyable':old['buyable']}
            else:state_item=new
            for reason in reasons:
                if cap is not None and price is not None and (Decimal(price)<=0 or Decimal(price)>Decimal(str(cap))):continue
                if new.get('max_price_gbp') is not None and (price is None or new.get('buyable') is not True):continue
                amount=f'£{price} · ' if price is not None else 'Price unverified · '
                availability='Buyable' if new.get('buyable') is True else 'Listing only / unavailable or unknown'
                if new.get('draw_open'):availability='Free entry, not open stock. Closes '+dt.datetime.fromisoformat(new['draw_deadline']).strftime('%d %b %H:%M %Z')
                enqueue(seen,reason,f'{key}: {new["name"]}\n{amount}{availability}',url,group)
            seen[url]=state_item
        if key not in done:done.append(key)
        migrated.add(key);seen['_v2_sites']=sorted(migrated)
        atomic_save(seen);flush(seen)
    if not ok:raise SystemExit('All site checks failed or empty')

if __name__=='__main__':main()
