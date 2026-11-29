import obspython as obs
import os, time, threading, queue, json, urllib.request, urllib.parse, urllib.error, uuid, mimetypes, webbrowser
from pathlib import Path

YT='' 
TW='' 
ROOT=Path(os.getenv('APPDATA', str(Path.home()))) / 'OBS Stream Notify'
STATE=ROOT/'history.json'
TOKEN=ROOT/'token.dpapi'
cfg={}; results=queue.Queue(); busy=False; active=False; generation=0; last_stop=0
current_session=None; pending_end=None; live_post=None; job_kind=None
settings_ref=None
waiting=[]; endings={}; running_session=None

# Windows DPAPI encrypts secrets for the current Windows user.
def crypt(data, decrypt=False):
    import ctypes as c
    from ctypes import wintypes as w
    class Blob(c.Structure):
        _fields_=[('size',w.DWORD),('data',c.POINTER(c.c_ubyte))]
    buf=c.create_string_buffer(data); src=Blob(len(data),c.cast(buf,c.POINTER(c.c_ubyte))); dst=Blob()
    fn=c.windll.crypt32.CryptUnprotectData if decrypt else c.windll.crypt32.CryptProtectData
    fn.argtypes=[c.POINTER(Blob),c.c_void_p,c.c_void_p,c.c_void_p,c.c_void_p,w.DWORD,c.POINTER(Blob)]
    fn.restype=w.BOOL
    if not fn(c.byref(src),None,None,None,None,1,c.byref(dst)): raise OSError('DPAPI: nie można przetworzyć tokenu')
    try: return c.string_at(dst.data,dst.size)
    finally:
        c.windll.kernel32.LocalFree.argtypes=[c.c_void_p]; c.windll.kernel32.LocalFree(dst.data)

def history():
    try: return json.loads(STATE.read_text(encoding='utf-8'))
    except FileNotFoundError: return []

def record(row):
    ROOT.mkdir(parents=True,exist_ok=True); rows=history(); rows.append(row)
    tmp=STATE.with_suffix('.tmp'); tmp.write_text(json.dumps(rows[-200:],ensure_ascii=False,indent=2),encoding='utf-8'); os.replace(tmp,STATE)

def request(path, token, fields=None, photo=None):
    url='https://graph.facebook.com/v27.0/'+path
    headers={'Authorization':'Bearer '+token}; body=None
    if photo:
        b=uuid.uuid4().hex; chunks=[]
        for k,v in fields.items(): chunks.append(('--'+b+'\r\nContent-Disposition: form-data; name="'+k+'"\r\n\r\n'+v+'\r\n').encode())
        p=Path(photo); mime=mimetypes.guess_type(str(p))[0] or 'application/octet-stream'
        chunks.extend([('--'+b+'\r\nContent-Disposition: form-data; name="source"; filename="image'+p.suffix+'"\r\nContent-Type: '+mime+'\r\n\r\n').encode(),p.read_bytes(),('\r\n--'+b+'--\r\n').encode()]); body=b''.join(chunks); headers['Content-Type']='multipart/form-data; boundary='+b
    elif fields is not None: body=urllib.parse.urlencode(fields).encode()
    try:
        with urllib.request.urlopen(urllib.request.Request(url,data=body,headers=headers),timeout=20) as r: return json.load(r)
    except urllib.error.HTTPError as e:
        try: code=json.loads(e.read()).get('error',{}).get('code','?')
        except Exception: code='?'
        raise RuntimeError('Meta HTTP '+str(e.code)+', kod '+str(code)) from None

def links(c):
    for key in ('youtube','twitch'):
        if c['mode'] in (key,'both') and not c.get(key,'').strip():
            raise RuntimeError('Uzupełnij adres kanału: '+key)
    return '\n'.join(x for x in [('🔴 YouTube: '+c['youtube']) if c['mode'] in ('youtube','both') else '', ('🟣 Twitch: '+c['twitch']) if c['mode'] in ('twitch','both') else ''] if x)

def worker(c,test):
    try:
        token=crypt(TOKEN.read_bytes(),True).decode()
        for attempt in range(3):
            try:
                me=request('me?fields=id,name',token); break
            except (urllib.error.URLError, TimeoutError, OSError):
                if attempt==2: raise
                time.sleep(2**attempt)
        if me.get('id')!=c['page_id']: raise RuntimeError('Token nie pasuje do ID fanpage’a')
        if c.get('verify_only'): results.put((True,'Połączono: '+me.get('name',''),False,None)); return
        if c.get('end_post'):
            post=c['end_post']; minutes=max(0,int((c['ended']-post['start'])/60))
            duration=f'{minutes//60} godz. {minutes%60} min' if minutes>=60 else f'{minutes} min'
            request(post['id'],token,{'message':post['message']+'\n\n⚫ Transmisja zakończona. Czas trwania: '+duration+'.'})
            record({'time':time.time(),'test':False,'status':'ended','post_id':post['id']})
            results.put((True,'Zaktualizowano zakończoną transmisję.',False,None)); return
        if not test:
            if any(not x.get('test') and x.get('session')==c.get('session') and x.get('status') in ('pending','ok','unknown') for x in history()):
                results.put((True,'Pominięto: ta sesja została już obsłużona.',False,None)); return
        msg=c['message'].replace('{stream_url}',links(c)).replace('{platform}',{'both':'YouTube i Twitch','youtube':'YouTube','twitch':'Twitch'}[c['mode']])
        if '{stream_url}' not in c['message']: msg+='\n\n'+links(c)
        msg=msg.replace('{title}',c.get('title') or 'Transmisja na żywo').replace('{game}',c.get('game') or 'Gaming').replace('{scene}',c.get('scene') or '')
        if test: msg='[TEST OBS Stream Notify]\n'+msg
        photo=c['photo']
        if photo and (not Path(photo).is_file() or Path(photo).stat().st_size>10*1024*1024): raise RuntimeError('Grafika nie istnieje lub przekracza 10 MB')
        row={'time':time.time(),'test':test,'status':'pending','session':c.get('session')}; record(row)
        try:
            r=request(c['page_id']+('/photos' if photo else '/feed'),token,{'message':msg},photo)
        except Exception:
            record(dict(row,status='unknown')); raise
        pid=r.get('post_id') or (r.get('id') if not photo else None)
        if not (pid or r.get('id')): raise RuntimeError('Meta nie zwróciła identyfikatora publikacji; sprawdź fanpage.')
        record(dict(row,status='ok',post_id=pid or r.get('id')))
        post={'id':pid or r.get('id'),'message':msg,'start':c.get('start',time.time()),'session':c.get('session'),'page_id':c['page_id'],'edit_end':c.get('edit_end',False)} if (pid or r.get('id')) else None
        if post:
            post['editable']=bool(pid)
        results.put((True,'Opublikowano: '+str(pid or r.get('id')),True,post))
    except Exception as e:
        results.put((False,str(e) if isinstance(e,RuntimeError) else type(e).__name__+' – sprawdź konfigurację i połączenie',False,None))

def resolved_config():
    c=dict(cfg)
    service=None; data=None; scene=None
    try:
        if c.get('mode')=='auto':
            service=obs.obs_frontend_get_streaming_service()
            if service:
                data=obs.obs_service_get_settings(service)
                name=(obs.obs_data_get_string(data,'service')+' '+obs.obs_data_get_string(data,'server')).lower()
                if 'twitch' in name: c['mode']='twitch'
                elif 'youtube' in name or 'rtmp.youtube' in name: c['mode']='youtube'
            if c['mode']=='auto': raise RuntimeError('Nie rozpoznano platformy. Wybierz ją ręcznie.')
        scene=obs.obs_frontend_get_current_scene()
        c['scene']=obs.obs_source_get_name(scene) if scene else ''
    finally:
        if data: obs.obs_data_release(data)
        if scene: obs.obs_source_release(scene)
    return c

def launch(test=False,verify=False,end=None,session=None):
    global busy,job_kind,running_session
    if busy: print('[Stream Notify] Trwa poprzednie zadanie.'); return False
    try: c=dict(cfg) if verify or end else resolved_config()
    except Exception as e: print('[Stream Notify] '+str(e)); return False
    c['verify_only']=verify
    if end:
        c['end_post'],c['ended']=end; c['page_id']=c['end_post']['page_id']
    elif not test and not verify:
        session=session or current_session
        if not session: return False
        c['session'],c['start']=session
    if not c.get('page_id','').isdigit() or not TOKEN.exists(): print('[Stream Notify] Ustaw ID strony i zapisz token.'); return False
    busy=True; job_kind='end' if end else 'verify' if verify else 'test' if test else 'live'
    running_session=c.get('session')
    threading.Thread(target=worker,args=(c,test),daemon=True).start(); return True

def start_session():
    global active,current_session,live_post
    if active: return
    active=True; current_session=(uuid.uuid4().hex,time.time()); live_post=None
    if cfg.get('enabled'):
        waiting.append(current_session)
        print('[Stream Notify] Wykryto start transmisji. Dodano powiadomienie do kolejki.')

def stop_session():
    global active,current_session,live_post,last_stop
    if not active: return
    active=False; last_stop=time.time()
    if current_session:
        sid=current_session[0]
        if live_post and live_post.get('session')==sid:
            if live_post.get('edit_end'): endings[sid]=(live_post,last_stop)
        elif running_session==sid or any(x[0]==sid for x in waiting):
            endings[sid]=(None,last_stop)
    current_session=None; live_post=None

def tick():
    global busy,live_post,job_kind,running_session
    # Polling catches missed frontend events. Duplicate events are harmless.
    try:
        if obs.obs_frontend_streaming_active(): start_session()
        else: stop_session()
    except Exception: pass
    try: ok,msg,open_page,post=results.get_nowait()
    except queue.Empty: pass
    else:
        kind=job_kind; sid=running_session; busy=False; job_kind=None; running_session=None
        print('[Stream Notify] '+msg)
        if kind=='live':
            if sid in endings:
                _,ended=endings.pop(sid)
                if post and post.get('editable') and post.get('edit_end'): endings[sid]=(post,ended)
            elif post and post.get('editable') and current_session and current_session[0]==sid: live_post=post
        if ok and open_page and post: open_fanpage()
    if busy: return
    for sid,(post,ended) in list(endings.items()):
        if post is not None:
            endings.pop(sid); launch(end=(post,ended)); return
    if waiting:
        session=waiting.pop(0)
        if not launch(session=session):
            endings.pop(session[0],None)
            print('[Stream Notify] Publikacja nie wystartowała. Sprawdź ustawienia i dziennik.')

def event(e):
    if e==obs.OBS_FRONTEND_EVENT_STREAMING_STARTED: start_session()
    elif e==obs.OBS_FRONTEND_EVENT_STREAMING_STOPPED: stop_session()

def open_fanpage():
    try:
        if not cfg.get('page_id','').isdigit(): raise RuntimeError('page ID')
        if not webbrowser.open('https://www.facebook.com/'+cfg['page_id']): raise RuntimeError('browser')
        print('[Stream Notify] Otwarto fanpage do weryfikacji publikacji.')
    except Exception:
        print('[Stream Notify] Nie udało się otworzyć fanpage’a. Publikacja pozostaje zapisana.')

def script_description(): return 'OBS Stream Notify 1.3.3 | Lukasek5151\nAutomatyczna publikacja i otwieranie fanpage’a po udanej publikacji.\nUstawienia konta znajdziesz w ustawieniach zaawansowanych.'
def script_defaults(s):
    for k,v in {'youtube':YT,'twitch':TW,'mode':'both','page_id':'','title':'','game':'','message':'🔴 JESTEM NA ŻYWO!\nWbijajcie na transmisję! 🎮\n\n{stream_url}'}.items(): obs.obs_data_set_default_string(s,k,v)
    obs.obs_data_set_default_bool(s,'advanced',False)

def script_update(s):
    global cfg
    cfg={k:obs.obs_data_get_string(s,k) for k in ('youtube','twitch','mode','message','page_id','photo','title','game')}
    cfg.update({k:obs.obs_data_get_bool(s,k) for k in ('enabled','edit_end')})


def token_status():
    try:
        if not TOKEN.exists(): return 'Brak zapisanego tokenu'
        if not crypt(TOKEN.read_bytes(),True).decode().strip(): return 'Zapisany token jest pusty'
        return 'Token zapisany lokalnie (DPAPI)'
    except Exception: return 'Nie można odczytać zapisanego tokenu'

def save_token_btn(p,x):
    if settings_ref is None: return False
    token=obs.obs_data_get_string(settings_ref,'token').strip()
    if not token:
        print('[Stream Notify] '+token_status()+'. Puste pole nie usuwa zapisanego tokenu.')
        return True
    tmp=TOKEN.with_suffix('.tmp')
    try:
        ROOT.mkdir(parents=True,exist_ok=True)
        tmp.write_bytes(crypt(token.encode()))
        if crypt(tmp.read_bytes(),True).decode()!=token: raise RuntimeError('DPAPI')
        os.replace(tmp,TOKEN)
        obs.obs_data_set_string(settings_ref,'token','')
        print('[Stream Notify] Token zapisany i odczytany poprawnie. Nie trzeba wpisywać ponownie.')
    except Exception:
        print('[Stream Notify] Błąd zapisu tokenu. Poprzedni zapis pozostaje bez zmian.')
    finally:
        try: tmp.unlink(missing_ok=True)
        except OSError: pass
    return True

def script_save(s):
    for key in ('group','group_test','cooldown'):
        obs.obs_data_unset_user_value(s,key)
    # Never persist plaintext credentials in OBS script settings.
    if obs.obs_data_get_string(s,'token').strip():
        print('[Stream Notify] Niezapisane pole tokenu wyczyszczono. Użyj przycisku Zapisz token strony.')
    obs.obs_data_set_string(s,'token','')

def clear_photo_btn(p,x):
    if settings_ref is None:
        print('[Stream Notify] Nie można odczytać ustawień skryptu.')
        return False
    obs.obs_data_set_string(settings_ref,'photo','')
    cfg['photo']=''
    print('[Stream Notify] Usunięto grafikę z ustawień. Następne posty będą bez grafiki.')
    return True

def test_btn(p,x): launch(True); return False
def verify_btn(p,x): launch(verify=True); return False
def fanpage_btn(p,x): open_fanpage(); return False
def post_btn(p,x):
    try:
        row=next(r for r in reversed(history()) if r.get('status')=='ok' and r.get('post_id') and not r.get('test'))
        webbrowser.open('https://www.facebook.com/'+urllib.parse.quote(str(row['post_id']),safe=''))
    except StopIteration: print('[Stream Notify] Brak wcześniejszej publikacji live.')
    return False

def hist_btn(p,x): ROOT.mkdir(parents=True,exist_ok=True); os.startfile(str(ROOT)); return False

ADVANCED_FIELDS = ('youtube','twitch','page_id','token','save_token','title','game','edit_end','verify','post','history')

def advanced_visibility(p, show):
    for key in ADVANCED_FIELDS:
        prop=obs.obs_properties_get(p,key)
        if prop is not None: obs.obs_property_set_visible(prop,show)

def advanced_changed(p, prop, settings):
    advanced_visibility(p,obs.obs_data_get_bool(settings,'advanced'))
    return True

def script_properties():
    p=obs.obs_properties_create()
    obs.obs_properties_add_bool(p,'enabled','Automatyczne powiadomienia o streamie')
    m=obs.obs_properties_add_list(p,'mode','Gdzie streamujesz?',obs.OBS_COMBO_TYPE_LIST,obs.OBS_COMBO_FORMAT_STRING)
    for label,val in [('Automatycznie (główne wyjście OBS)','auto'),('YouTube i Twitch','both'),('YouTube','youtube'),('Twitch','twitch')]: obs.obs_property_list_add_string(m,label,val)
    obs.obs_properties_add_text(p,'message','Treść posta',obs.OBS_TEXT_MULTILINE)
    obs.obs_properties_add_path(p,'photo','Grafika (opcjonalna)',obs.OBS_PATH_FILE,'Obrazy (*.png *.jpg *.jpeg)',None)
    obs.obs_properties_add_button(p,'clear_photo','Usuń grafikę',clear_photo_btn)
    obs.obs_properties_add_button(p,'test','Opublikuj post testowy',test_btn)
    obs.obs_properties_add_button(p,'open_fanpage','Otwórz fanpage',fanpage_btn)
    adv=obs.obs_properties_add_bool(p,'advanced','Pokaż ustawienia zaawansowane')
    obs.obs_property_set_modified_callback(adv,advanced_changed)
    for k,label in [('youtube','Adres YouTube'),('twitch','Adres Twitch'),('page_id','ID fanpage’a')]: obs.obs_properties_add_text(p,k,label,obs.OBS_TEXT_DEFAULT)
    obs.obs_properties_add_text(p,'token','Nowy token strony (tylko przy zmianie)',obs.OBS_TEXT_PASSWORD)
    obs.obs_properties_add_button(p,'save_token','Zapisz token — '+token_status(),save_token_btn)
    obs.obs_properties_add_text(p,'title','Tytuł transmisji (ręcznie)',obs.OBS_TEXT_DEFAULT)
    obs.obs_properties_add_text(p,'game','Gra (ręcznie)',obs.OBS_TEXT_DEFAULT)
    obs.obs_properties_add_bool(p,'edit_end','Edytuj post po zakończeniu transmisji')
    for k,label,fn in [('verify','Sprawdź połączenie (bez publikacji)',verify_btn),('post','Otwórz ostatni post live',post_btn),('history','Otwórz historię',hist_btn)]: obs.obs_properties_add_button(p,k,label,fn)
    advanced_visibility(p,settings_ref is not None and obs.obs_data_get_bool(settings_ref,'advanced'))
    return p

def script_load(s):
    global active,settings_ref
    obs.obs_data_addref(s); settings_ref=s
    active=obs.obs_frontend_streaming_active(); obs.obs_frontend_add_event_callback(event); obs.timer_add(tick,500)

def script_unload():
    global settings_ref
    obs.timer_remove(tick); obs.obs_frontend_remove_event_callback(event)
    if settings_ref is not None:
        obs.obs_data_release(settings_ref); settings_ref=None
