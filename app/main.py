import asyncio,ipaddress,json,logging,os,time
from urllib.parse import quote
from email.utils import parsedate_to_datetime
from contextlib import asynccontextmanager
from datetime import datetime,timezone
from pathlib import Path
from typing import Optional
import httpx
import paho.mqtt.client as mqtt
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from fastapi import FastAPI,HTTPException,BackgroundTasks
from fastapi.responses import FileResponse
from pydantic import BaseModel,Field
from sqlalchemy import create_engine,String,Integer,Boolean,DateTime,Text,ForeignKey,select,desc,inspect,text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import DeclarativeBase,Mapped,mapped_column,relationship,sessionmaker
logging.basicConfig(level=os.getenv("LOG_LEVEL","INFO"));log=logging.getLogger("ipmonitor")
STATIC=Path(__file__).parent/"static"
engine=create_engine(os.getenv("DATABASE_URL","sqlite:///./ipmonitor.db"),pool_pre_ping=True);Session=sessionmaker(engine,expire_on_commit=False)
scheduler=AsyncIOScheduler(timezone="UTC")
_probe_lock=asyncio.Lock()
_probe_last_request=0.0

_mqtt_client=None
_mqtt_pending_clears=set()
_mqtt_pending_states={}

def mqtt_topic(ip):
 prefix=os.getenv("MQTT_TOPIC_PREFIX","ip-monitor").strip("/") or "ip-monitor"
 return f"{prefix}/{ip}/state"

def mqtt_publish(ip,status):
 if status not in ("reachable","unreachable"):return
 _mqtt_pending_states[ip]=status
 client=_mqtt_client
 if client is None or not client.is_connected():
  log.info("MQTT state queued until broker connection: ip=%s status=%s",ip,status)
  return
 try:
  info=client.publish(mqtt_topic(ip),payload="1" if status=="reachable" else "0",qos=1,retain=True)
  if info.rc==mqtt.MQTT_ERR_SUCCESS:
   _mqtt_pending_states.pop(ip,None)
   log.info("MQTT state queued for publish: ip=%s status=%s topic=%s retain=true",ip,status,mqtt_topic(ip))
  else:log.warning("MQTT publish failed for %s: rc=%s; state remains queued",ip,info.rc)
 except Exception:
  log.exception("MQTT publish failed for %s; state remains queued",ip)

def mqtt_clear(ip):
 _mqtt_pending_states.pop(ip,None)
 client=_mqtt_client
 if client is None:return
 topic=mqtt_topic(ip)
 if not client.is_connected():
  _mqtt_pending_clears.add(topic)
  return
 try:client.publish(topic,payload=None,qos=1,retain=True)
 except Exception:
  _mqtt_pending_clears.add(topic)
  log.exception("MQTT retained state cleanup failed for %s",ip)

def mqtt_sync():
 if _mqtt_client is None or not _mqtt_client.is_connected():return
 try:
  with Session() as db:
   rows=db.scalars(select(Target)).all()
   published=0
   for target in rows:
    if target.network_status in ("reachable","unreachable"):
     mqtt_publish(target.ip,target.network_status)
     published+=1
   log.info("MQTT state synchronization completed: eligible=%s queued=%s",published,len(_mqtt_pending_states))
 except Exception:log.exception("MQTT state synchronization failed")

def mqtt_start():
 global _mqtt_client
 if os.getenv("MQTT_ENABLED","false").lower()!="true":
  log.info("MQTT integration is disabled")
  return
 host=os.getenv("MQTT_HOST","").strip()
 if not host:
  log.warning("MQTT_ENABLED=true but MQTT_HOST is empty; MQTT integration is disabled")
  return
 try:
  client=mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,client_id=os.getenv("MQTT_CLIENT_ID","ip-monitor"))
  username=os.getenv("MQTT_USERNAME","");password=os.getenv("MQTT_PASSWORD","")
  if username:client.username_pw_set(username,password or None)
  prefix=os.getenv("MQTT_TOPIC_PREFIX","ip-monitor").strip("/") or "ip-monitor"
  client.will_set(prefix+"/availability","offline",qos=1,retain=True)
  def on_connect(c,userdata,flags,reason_code,properties):
   if not reason_code.is_failure:
    log.info("MQTT connected to %s:%s",host,os.getenv("MQTT_PORT","44444"))
    c.publish(prefix+"/availability","online",qos=1,retain=True)
    for topic in tuple(_mqtt_pending_clears):
     c.publish(topic,payload=None,qos=1,retain=True)
     _mqtt_pending_clears.discard(topic)
    mqtt_sync()
   else:log.error("MQTT connection rejected: %s",reason_code)
  client.on_connect=on_connect
  client.on_disconnect=lambda c,userdata,disconnect_flags,reason_code,properties:log.warning("MQTT disconnected: %s",reason_code)
  _mqtt_client=client
  client.connect_async(host,int(os.getenv("MQTT_PORT","44444")),keepalive=30)
  client.loop_start()
  log.info("MQTT connection scheduled: %s:%s",host,os.getenv("MQTT_PORT","44444"))
 except Exception:
  _mqtt_client=None
  log.exception("Unable to start MQTT integration")

def mqtt_stop():
 global _mqtt_client
 if _mqtt_client is not None:
  try:_mqtt_client.disconnect();_mqtt_client.loop_stop()
  except Exception:log.exception("MQTT shutdown failed")
  _mqtt_client=None
def now():return datetime.now(timezone.utc)
class Base(DeclarativeBase):pass
class Target(Base):
 __tablename__="targets"
 id:Mapped[int]=mapped_column(primary_key=True)
 ip:Mapped[str]=mapped_column(String(45),unique=True,index=True)
 name:Mapped[str]=mapped_column(String(120),default="")
 notes:Mapped[str]=mapped_column(Text,default="")
 enabled:Mapped[bool]=mapped_column(Boolean,default=True)
 interval_minutes:Mapped[int]=mapped_column(Integer,default=5)
 notify_blocked:Mapped[bool]=mapped_column(Boolean,default=True)
 notify_tcp:Mapped[bool]=mapped_column(Boolean,default=False)
 last_check:Mapped[Optional[datetime]]=mapped_column(DateTime(timezone=True),nullable=True)
 blocked:Mapped[Optional[bool]]=mapped_column(Boolean,nullable=True)
 probe_status:Mapped[str]=mapped_column(String(32),default="unknown")
 network_status:Mapped[str]=mapped_column(String(32),default="unknown")
 checks:Mapped[list["Check"]]=relationship(back_populates="target",cascade="all,delete-orphan")
class Check(Base):
 __tablename__="checks"
 id:Mapped[int]=mapped_column(primary_key=True)
 target_id:Mapped[int]=mapped_column(ForeignKey("targets.id",ondelete="CASCADE"),index=True)
 checked_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=now)
 duration_ms:Mapped[int]=mapped_column(Integer,default=0)
 blocked:Mapped[Optional[bool]]=mapped_column(Boolean,nullable=True)
 check_data:Mapped[str]=mapped_column(Text,default="{}")
 probe_data:Mapped[str]=mapped_column(Text,default="{}")
 network_data:Mapped[str]=mapped_column(Text,default="{}")
 error:Mapped[str]=mapped_column(Text,default="")
 target:Mapped["Target"]=relationship(back_populates="checks")

def initialize_database():
 attempts=int(os.getenv("DB_CONNECT_RETRIES","30"))
 for attempt in range(1,attempts+1):
  try:
   Base.metadata.create_all(engine)
   with engine.begin() as conn:
    cols={c["name"] for c in inspect(engine).get_columns("targets")}
    for col,ddl in [("interval_minutes","INTEGER NOT NULL DEFAULT 5"),("notify_blocked","BOOLEAN NOT NULL DEFAULT TRUE"),("notify_tcp","BOOLEAN NOT NULL DEFAULT FALSE")]:
     if col not in cols:conn.execute(text(f"ALTER TABLE targets ADD COLUMN {col} {ddl}"))
   log.info("Database schema is ready")
   return
  except OperationalError:
   if attempt>=attempts:
    log.exception("Database is unavailable after %s attempts",attempts)
    raise
   log.warning("Database is not ready (attempt %s/%s); retrying in 2 seconds",attempt,attempts)
   time.sleep(2)

initialize_database()

class TargetIn(BaseModel):
 ip:str
 name:str=Field("",max_length=120)
 notes:str=Field("",max_length=2000)
 enabled:bool=True
 interval_minutes:int=Field(5,ge=1,le=1440)
 notify_blocked:bool=True
 notify_tcp:bool=False
class TargetPatch(BaseModel):
 ip:Optional[str]=None
 name:Optional[str]=Field(None,max_length=120)
 notes:Optional[str]=Field(None,max_length=2000)
 enabled:Optional[bool]=None
 interval_minutes:Optional[int]=Field(None,ge=1,le=1440)
 notify_blocked:Optional[bool]=None
 notify_tcp:Optional[bool]=None
def norm_ip(s):
 try:x=ipaddress.ip_address(s.strip())
 except ValueError:raise HTTPException(422,"Некорректный IPv4/IPv6 адрес")
 if x.is_unspecified or x.is_multicast:raise HTTPException(422,"Этот тип адреса не поддерживается")
 return str(x)
def dump(x):return json.dumps(x,ensure_ascii=False,default=str)
async def lists(ip):
 base=os.getenv("CHEBURCHECK_BASE_URL","https://cheburcheck.ru/api/v1").rstrip("/")
 async with httpx.AsyncClient(timeout=20) as c:
  r=await c.get(base+"/check",params={"target":ip});r.raise_for_status();return r.json()
async def probe(ctx):
 token=os.getenv("CHEBURCHECK_API_TOKEN","").strip()
 if not token:return {"status":"not_configured","message":"Не задан CHEBURCHECK_API_TOKEN"}
 base=os.getenv("CHEBURCHECK_BASE_URL","https://cheburcheck.ru/api/v1").rstrip("/")
 min_interval=max(0,float(os.getenv("CHEBURCHECK_PROBE_MIN_INTERVAL_SECONDS","15")))
 retries=max(0,int(os.getenv("CHEBURCHECK_PROBE_RETRIES","3")))
 retry_base=max(1,float(os.getenv("CHEBURCHECK_PROBE_RETRY_DELAY_SECONDS","30")))
 events=[];result={"status":"pending","events":events};event="message"
 global _probe_last_request
 # Один общий lock и интервал на весь процесс: параллельные проверки IP не создают шквал Probe-запросов.
 async with _probe_lock:
  for attempt in range(retries+1):
   wait=min_interval-(time.monotonic()-_probe_last_request)
   if _probe_last_request and wait>0:await asyncio.sleep(wait)
   try:
    async with httpx.AsyncClient(timeout=httpx.Timeout(65,read=65)) as c:
     async with c.stream("GET",base+"/probe/"+quote(ctx,safe=""),headers={"Authorization":"Bearer "+token,"Accept":"text/event-stream"}) as r:
      _probe_last_request=time.monotonic()
      if r.status_code==429:
       body=(await r.aread()).decode("utf8","replace")[:300]
       retry_after=r.headers.get("Retry-After","").strip()
       delay=0.0
       if retry_after:
        try:delay=max(0,float(retry_after))
        except ValueError:
         try:delay=max(0,(parsedate_to_datetime(retry_after)-datetime.now(timezone.utc)).total_seconds())
         except Exception:delay=0.0
       delay=min(300,max(delay,retry_base*(2**attempt)))
       if attempt>=retries:
        raise RuntimeError("Probe HTTP 429: превышен лимит запросов после повторных попыток. "+body)
       log.warning("Cheburcheck Probe rate limited (429); retry %s/%s in %.1f seconds",attempt+1,retries,delay)
       await asyncio.sleep(delay)
       continue
      if r.status_code>=400:raise RuntimeError("Probe HTTP "+str(r.status_code)+": "+(await r.aread()).decode("utf8","replace")[:300])
      async for line in r.aiter_lines():
       if not line:event="message";continue
       if line.startswith("event:"):event=line[6:].strip()
       elif line.startswith("data:"):
        try:data=json.loads(line[5:].strip())
        except Exception:data={"raw":line[5:].strip()}
        events.append({"event":event,"data":data})
        if event in ("started","done"):result.update(data)
        if event=="done":result["status"]="done";break
        if len(events)>=200:break
      break
   except httpx.HTTPStatusError:
    raise
 result["events"]=events
 if result.get("status")!="done":result["status"]="partial" if events else "no_results"
 return result
async def tcp(ip):
 ports=[int(x) for x in os.getenv("TCP_CHECK_PORTS","443,80,22").split(",") if x.strip()];rows=[]
 for port in ports:
  start=time.monotonic()
  try:
   _,w=await asyncio.wait_for(asyncio.open_connection(ip,port),5);w.close()
   try:await w.wait_closed()
   except Exception:pass
   rows.append({"port":port,"reachable":True,"latency_ms":round((time.monotonic()-start)*1000)})
  except Exception as e:rows.append({"port":port,"reachable":False,"error":type(e).__name__})
 return {"status":"reachable" if any(x["reachable"] for x in rows) else "unreachable","ports":rows,"note":"Проверка из сети сервера IP Monitor; таймаут не доказывает блокировку."}
async def notify(msg):
 token=os.getenv("TELEGRAM_BOT_TOKEN","");chat=os.getenv("TELEGRAM_CHAT_ID","")
 if token and chat:
  async with httpx.AsyncClient(timeout=10) as c:
   r=await c.post("https://api.telegram.org/bot"+token+"/sendMessage",json={"chat_id":chat,"text":msg});r.raise_for_status()
async def run_check(tid):
 log.info("Check started target_id=%s",tid)
 with Session() as db:
  t=db.get(Target,tid)
  if not t or not t.enabled:return
  ip,name=t.ip,t.name
  notify_blocked,notify_tcp=t.notify_blocked,t.notify_tcp
 started=time.monotonic();blocked=None;cd={};pd={"status":"not_started"};nd={};errors=[]
 try:
  cd=await lists(ip);blocked=cd.get("blocked") if isinstance(cd.get("blocked"),bool) else None
  if cd.get("id"):
   try:pd=await probe(str(cd["id"]))
   except Exception as e:pd={"status":"error","message":str(e)};errors.append("Probe: "+str(e))
  else:pd={"status":"unavailable","message":"Cheburcheck не вернул id"}
 except Exception as e:cd={"error":str(e)};errors.append("Cheburcheck: "+str(e))
 try:nd=await tcp(ip)
 except Exception as e:nd={"status":"error","message":str(e)};errors.append("TCP: "+str(e))
 with Session() as db:
  t=db.get(Target,tid)
  if not t:return
  old=t.blocked;old_net=t.network_status;t.last_check=now();t.blocked=blocked;t.probe_status=pd.get("status","unknown");t.network_status=nd.get("status","error")
  db.add(Check(target_id=tid,checked_at=now(),duration_ms=int((time.monotonic()-started)*1000),blocked=blocked,check_data=dump(cd),probe_data=dump(pd),network_data=dump(nd),error="\n".join(errors)));db.commit()
 mqtt_publish(ip,nd.get("status","unknown"))
 log.info("Check finished target_id=%s blocked=%s probe=%s network=%s errors=%s",tid,blocked,pd.get("status"),nd.get("status"),len(errors))
 try:
  recovery=os.getenv("TELEGRAM_NOTIFY_RECOVERY","true").lower()=="true"
  label=(name+" — " if name else "")
  if notify_blocked and blocked is True and old is not True:await notify("🚨 IP Monitor: обнаружена блокировка\n"+label+ip)
  elif notify_blocked and blocked is False and old is True and recovery:await notify("✅ IP Monitor: блокировка больше не определяется\n"+label+ip)
  if notify_tcp and nd.get("status")=="unreachable" and old_net!="unreachable":await notify("🔴 IP Monitor: TCP не отвечает с сервера\n"+label+ip)
  elif notify_tcp and nd.get("status")=="reachable" and old_net=="unreachable" and recovery:await notify("🟢 IP Monitor: TCP-доступность восстановлена\n"+label+ip)
 except Exception:log.exception("Telegram notify failed")
async def check_all():
 with Session() as db:
  ts=db.scalars(select(Target).where(Target.enabled.is_(True))).all()
  current=now()
  ids=[t.id for t in ts if t.last_check is None or (current-t.last_check).total_seconds()>=t.interval_minutes*60]
 sem=asyncio.Semaphore(4)
 async def one(i):
  async with sem:
   try: await run_check(i)
   except Exception: log.exception("Unhandled check failure target_id=%s",i)
 await asyncio.gather(*(one(i) for i in ids))
@asynccontextmanager
async def lifespan(app):
 scheduler.add_job(check_all,"interval",minutes=1,id="periodic",replace_existing=True,max_instances=1);scheduler.start()
 mqtt_start()
 if os.getenv("CHECK_ON_STARTUP","true").lower()=="true":asyncio.create_task(check_all())
 yield;scheduler.shutdown(wait=False);mqtt_stop()
app=FastAPI(title="IP Monitor",lifespan=lifespan)
@app.get("/api/health")
def health():return {"status":"ok"}
def pack(t,last=None):
 probe={}
 if last:
  try:probe=json.loads(last.probe_data or "{}")
  except (TypeError,ValueError):probe={}
 events=probe.get("events") if isinstance(probe.get("events"),list) else []
 answered=probe.get("response_count")
 if answered is None:answered=sum(1 for event in events if isinstance(event,dict) and event.get("event")=="result")
 expected=probe.get("online_probes")
 return {"id":t.id,"ip":t.ip,"name":t.name,"notes":t.notes,"enabled":t.enabled,"interval_minutes":t.interval_minutes,"notify_blocked":t.notify_blocked,"notify_tcp":t.notify_tcp,"last_check":t.last_check,"blocked":t.blocked,"probe_status":t.probe_status,"probe_expected":expected,"probe_answered":answered,"network_status":t.network_status,"duration_ms":last.duration_ms if last else None}
@app.get("/api/targets")
def get_targets():
 with Session() as db:
  ts=db.scalars(select(Target).order_by(Target.id.desc())).all()
  return [pack(t,db.scalar(select(Check).where(Check.target_id==t.id).order_by(desc(Check.checked_at)).limit(1))) for t in ts]
@app.post("/api/targets",status_code=201)
def add(data:TargetIn,background_tasks:BackgroundTasks):
 ip=norm_ip(data.ip)
 with Session() as db:
  if db.scalar(select(Target).where(Target.ip==ip)):raise HTTPException(409,"IP уже добавлен")
  t=Target(ip=ip,name=data.name.strip(),notes=data.notes.strip(),enabled=data.enabled,interval_minutes=data.interval_minutes,notify_blocked=data.notify_blocked,notify_tcp=data.notify_tcp);db.add(t);db.commit();db.refresh(t);tid=t.id
 background_tasks.add_task(run_check,tid);return {"id":tid,"ip":ip}
@app.get("/api/targets/{tid}")
def detail(tid:int):
 with Session() as db:
  t=db.get(Target,tid)
  if not t:raise HTTPException(404,"IP не найден")
  cs=db.scalars(select(Check).where(Check.target_id==tid).order_by(desc(Check.checked_at)).limit(100)).all()
  return {"target":pack(t,cs[0] if cs else None),"checks":[{"checked_at":x.checked_at,"duration_ms":x.duration_ms,"blocked":x.blocked,"check":json.loads(x.check_data),"probe":json.loads(x.probe_data),"network":json.loads(x.network_data),"error":x.error} for x in cs]}
@app.patch("/api/targets/{tid}")
def patch(tid:int,data:TargetPatch,background_tasks:BackgroundTasks):
 with Session() as db:
  t=db.get(Target,tid)
  if not t:raise HTTPException(404,"IP не найден")
  changes=data.model_dump(exclude_unset=True)
  old_ip=t.ip
  ip_changed=False
  if "ip" in changes and changes["ip"] is not None:
   new_ip=norm_ip(changes["ip"])
   duplicate=db.scalar(select(Target).where(Target.ip==new_ip,Target.id!=tid))
   if duplicate:raise HTTPException(409,"Этот IP уже добавлен")
   ip_changed=new_ip!=t.ip
   t.ip=new_ip
  if "name" in changes and changes["name"] is not None:t.name=changes["name"].strip()
  if "notes" in changes and changes["notes"] is not None:t.notes=changes["notes"].strip()
  if "enabled" in changes and changes["enabled"] is not None:t.enabled=changes["enabled"]
  if "interval_minutes" in changes and changes["interval_minutes"] is not None:t.interval_minutes=changes["interval_minutes"]
  if "notify_blocked" in changes and changes["notify_blocked"] is not None:t.notify_blocked=changes["notify_blocked"]
  if "notify_tcp" in changes and changes["notify_tcp"] is not None:t.notify_tcp=changes["notify_tcp"]
  if ip_changed:
   db.query(Check).filter(Check.target_id==tid).delete(synchronize_session=False)
   t.last_check=None;t.blocked=None;t.probe_status="unknown";t.network_status="unknown"
  db.commit()
  enabled=t.enabled
 if ip_changed:
  mqtt_clear(old_ip)
  if enabled:background_tasks.add_task(run_check,tid)
 return {"ok":True,"ip_changed":ip_changed,"check_scheduled":bool(ip_changed and enabled)}
@app.delete("/api/targets/{tid}")
def delete(tid:int):
 with Session() as db:
  t=db.get(Target,tid)
  if not t:raise HTTPException(404,"IP не найден")
  old_ip=t.ip
  db.delete(t);db.commit()
 mqtt_clear(old_ip)
 return {"ok":True}
@app.post("/api/targets/{tid}/check")
def manual(tid:int,background_tasks:BackgroundTasks):
 with Session() as db:
  if not db.get(Target,tid):raise HTTPException(404,"IP не найден")
 background_tasks.add_task(run_check,tid);return {"ok":True}
@app.get("/")
def index():return FileResponse(STATIC/"index.html")
@app.get("/assets/{name}")
def assets(name:str):
 p=(STATIC/name).resolve()
 if p.parent!=STATIC.resolve() or not p.is_file():raise HTTPException(404)
 return FileResponse(p)
