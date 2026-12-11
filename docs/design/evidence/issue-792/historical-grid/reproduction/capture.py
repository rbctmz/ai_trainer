from pathlib import Path
import json
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright
base=Path(__file__).resolve().parent
build=base/'web/.next'
out=base/'audit/screenshots'
app=build/'server/app'
fixtures=base/'tests/e2e/fixtures/today_preview'
origin='http://m0-audit.invalid'
reads={
'/api/dashboard/summary':{'has_data':False,'summary':None},
'/api/activities':{'has_data':False,'count':0,'totals':{},'items':[]},
'/api/coach/history':{'chats':[]},
'/api/planning/swim-calendar':{'cycle_id':None,'checkpoint_id':None,'assignments':[]},
'/api/planning/status':{'has_plan':False,'has_actionable_plan':False,'checkpoint':None,'metrics':{'ctl':0,'atl':0,'tsb':0,'form':'—'}},
'/api/sleep/summary':{'has_data':False},
'/api/hrv/summary':{'has_data':False},
'/api/swim-imports':{'items':[]},
'/api/swim-programs':{'items':[]},
}
routes=[str(p.relative_to(app)).removesuffix('.html') for p in sorted(app.rglob('*.html')) if p.stem not in ('_not-found','index')]
import sys
width_value=int(sys.argv[1]); theme_value=sys.argv[2]
records=[]
with sync_playwright() as p, p.chromium.launch(args=['--single-process','--no-zygote']) as browser:
 for width in (width_value,):
  for theme in (theme_value,):
   context=browser.new_context(viewport={'width':width,'height':900},color_scheme=theme,service_workers='block')
   context.add_init_script(f"localStorage.setItem('theme','{theme}')")
   page=context.new_page()
   for name,variant in [(r,'ordinary') for r in routes]+[('today',i) for i in ('two','completed','partial-brick','stale','missing')]+[('sleep','error'),('hrv','error'),('planning','error'),('activities','error'),('dashboard','error')]:
    errors=[]; requests=[]; writes=[]
    def serve(route):
     req=route.request
     parts=urlsplit(req.url)
     path=parts.path
     if parts.netloc!='m0-audit.invalid' or req.method!='GET':
      writes.append((req.method,path)); return route.abort()
     if path.startswith('/api/'):
      requests.append(path)
      if path=='/api/today':
       return route.fulfill(json=json.loads((fixtures/(variant+'.json')).read_text()))
      if path in reads and variant!='error': return route.fulfill(json=reads[path])
      return route.fulfill(status=503,json={'detail':'Synthetic audit: no fixture'})
     if path.startswith('/_next/static/'):
      f=build/path.removeprefix('/_next/')
      if f.is_file(): return route.fulfill(path=str(f))
     if req.is_navigation_request() and path=='/'+name:
      return route.fulfill(path=str(app/(name+'.html')),content_type='text/html')
     return route.fulfill(status=404,body='')
    page.route('**/*',serve)
    err=lambda e:errors.append(str(e))
    page.on('pageerror',err)
    stem=f'{name.replace("/","-")}--{variant}--{width}--{theme}'
    page.goto(origin+'/'+name,wait_until='networkidle',timeout=15000)
    page.locator('body').wait_for()
    page.screenshot(path=out/(stem+'.png'),full_page=True,animations='disabled')
    briefs=page.evaluate("""() => ({main:document.querySelector('main')?.innerText.slice(0,210), h1:[...document.querySelectorAll('h1')].map(e=>e.innerText), overflow:document.documentElement.scrollWidth>innerWidth, theme:document.documentElement.classList.contains('dark'), details:document.querySelectorAll('details').length})""")
    if briefs['details']:
     page.locator('details').evaluate_all('(els) => els.forEach(e => e.open = true)')
     page.screenshot(path=out/(stem+'--expanded.png'),full_page=True,animations='disabled')
    records.append(dict(name=name,variant=variant,width=width,theme=theme,**{k:v for k,v in briefs.items() if k!='theme'},theme_matches=briefs['theme']==(theme=='dark'), file=stem, errors=errors,api=sorted(set(requests)),blocked=writes))
    (base/f'results-{width}-{theme}.json').write_text(json.dumps(records,ensure_ascii=False,indent=2))
    page.remove_listener('pageerror',err)
    page.unroute('**/*',serve)
   context.close()
