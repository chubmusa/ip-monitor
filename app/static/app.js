const $=id=>document.getElementById(id);let targets=[];
const esc=s=>String(s??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
async function api(url,opt={}){const h={...(opt.body?{"Content-Type":"application/json"}:{})};const r=await fetch(url,{...opt,headers:h});const j=await r.json().catch(()=>({}));if(!r.ok)throw Error(j.detail||"HTTP "+r.status);return j}
function pill(v){return v===true?'<i class="pill bad">Блокировка</i>':v===false?'<i class="pill ok">Не обнаружена</i>':'<i class="pill warn">Нет результата</i>'}
function net(v){return v==="reachable"?'<span class="green">TCP доступен</span>':v==="unreachable"?'<span class="tcp-unreachable">TCP не отвечает</span>':'Не проверено'}
function render(){const clear=targets.filter(t=>t.blocked===false).length,bad=targets.filter(t=>t.blocked===true).length;$("total").textContent=targets.length;$("clear").textContent=clear;$("blocked").textContent=bad;$("unknown").textContent=targets.length-clear-bad;$("cards").innerHTML=targets.length?targets.map(t=>{const tcp=t.network_status==="reachable"?'<span class="tcp-badge tcp-available">Доступен</span>':t.network_status==="unreachable"?'<span class="tcp-badge tcp-unavailable">Не доступен</span>':'<span class="tcp-badge tcp-unknown">Не проверено</span>';const monitor=t.enabled?'<strong class="green">Включён</strong>':'<strong class="red">Отключён</strong>';const probe=t.probe_status==="done"?'<strong class="green">done</strong>':t.probe_status==="error"?'<strong class="red">Ошибка</strong>':t.probe_status==="not_configured"?'<strong class="status-muted">Не настроена</strong>':'<strong class="status-muted">Ожидание</strong>';const count=t.probe_expected!=null||t.probe_answered!=null?'<small class="probe-count-card">Ожидалось: '+esc(t.probe_expected??"—")+' · ответов: '+esc(t.probe_answered??0)+'</small>':"";return `<article class="card" data-id="${t.id}"><div class="cardtop"><div><h3>${esc(t.name||t.ip)}</h3><div class="ip">${esc(t.ip)}</div></div>${pill(t.blocked)}</div><div class="metrics"><div><span>Базы Cheburcheck</span><b>${t.blocked===true?'<i class="red">Есть блокировка</i>':t.blocked===false?'<i class="green">Не обнаружена</i>':"Ожидание / ошибка"}</b></div><div><span>TCP с сервера</span><b>${tcp}</b></div><div><span>Probe</span><b>${probe}${count}</b></div><div><span>Мониторинг</span><b>${monitor}</b></div></div><div class="foot"><span>${t.last_check?"Проверен "+new Date(t.last_check).toLocaleString():"Не проверялся"}</span><span>Открыть →</span></div></article>`}).join(""):'<div class="empty">Добавьте первый IP кнопкой выше.</div>';document.querySelectorAll(".card").forEach(x=>x.onclick=()=>detail(+x.dataset.id));$("updated").textContent="Обновлено "+new Date().toLocaleTimeString()}
async function load(){try{targets=await api("/api/targets");render()}catch(e){$("cards").textContent=e.message}}
$("add").onclick=()=>$("adddlg").showModal();$("closeadd").onclick=$("canceladd").onclick=()=>$("adddlg").close();$("closedetail").onclick=()=>$("detaildlg").close();
$("addform").onsubmit=async e=>{e.preventDefault();try{await api("/api/targets",{method:"POST",body:JSON.stringify(({...Object.fromEntries(new FormData(e.target)),interval_minutes:Number($("addinterval").value),notify_blocked:$("addnotifyblocked").checked,notify_tcp:$("addnotifytcp").checked}))});e.target.reset();$("adddlg").close();load()}catch(x){$("adderror").textContent=x.message}};
async function detail(id){$("detail").textContent="Загрузка…";$("detaildlg").showModal();try{const d=await api("/api/targets/"+id),t=d.target,c=d.checks[0]||{},p=c.probe||{},n=c.network||{};$("dtitle").textContent=t.name||t.ip;$("dip").textContent=t.ip;$("detail").innerHTML=`<div class="actions detail-actions"><button class="secondary" id="edit">Изменить</button><button class="secondary" id="remove">Удалить</button><button class="secondary" id="toggle">${t.enabled?"Пауза":"Возобновить"}</button><button id="recheck">Проверить сейчас</button></div><div class="detailgrid"><section class="box"><h3>Базы блокировок</h3><p>${pill(t.blocked)}</p><p>Дата: ${t.last_check?new Date(t.last_check).toLocaleString():"—"}</p> </section><section class="box"><h3>TCP с сервера</h3><p>${net(t.network_status)}</p> </section><section class="box"><button type="button" class="probe-open" id="openprobe"><strong>⌁ Cheburcheck Probe · Открыть результаты →</strong><span>Статус: ${esc(p.status||"нет данных")} · Ожидалось: ${p.online_probes??"—"} · ответов: ${p.response_count??(p.events||[]).filter(x=>x.event==="result").length}</span></button></section> </div><section class="history"><h3>История проверок</h3><div class="history-scroll"><div class="row head"><span>Дата</span><span>Базы</span><span>Сеть</span></div>${d.checks.slice(0,10).map(x=>`<div class="row"><span>${new Date(x.checked_at).toLocaleString()}</span><span>${x.blocked===true?'<i class="red">Блокировка</i>':x.blocked===false?'<i class="green">Чисто</i>':"—"}</span><span>${x.network?.status==="reachable"?'<i class="green">Доступна</i>':x.network?.status==="unreachable"?'<i class="red">Недоступна</i>':"—"}</span></div>`).join("")||'<p class="history-empty">История пока пуста</p>'}</div></section>`;$("openprobe").onclick=()=>openProbe(id);$("edit").onclick=()=>{ $("editip").value=t.ip; $("editname").value=t.name||""; $("editnotes").value=t.notes||""; $("editinterval").value=String(t.interval_minutes||5); $("editnotifyblocked").checked=t.notify_blocked!==false; $("editnotifytcp").checked=!!t.notify_tcp; $("editerror").textContent=""; $("detaildlg").close(); $("editdlg").showModal(); $("editdlg").dataset.id=String(id); };$("remove").onclick=async()=>{if(confirm("Удалить IP и историю?")){await api("/api/targets/"+id,{method:"DELETE"});$("detaildlg").close();load()}};$("toggle").onclick=async()=>{await api("/api/targets/"+id,{method:"PATCH",body:JSON.stringify({enabled:!t.enabled})});$("detaildlg").close();load()};$("recheck").onclick=async()=>{await api("/api/targets/"+id+"/check",{method:"POST"});alert("Проверка запущена")}}catch(e){$("detail").textContent=e.message}}
$("closeedit").onclick=$("canceledit").onclick=()=>$("editdlg").close();
$("editform").onsubmit=async e=>{e.preventDefault();const id=$("editdlg").dataset.id;try{const body={ip:$("editip").value.trim(),name:$("editname").value.trim(),notes:$("editnotes").value.trim(),interval_minutes:Number($("editinterval").value),notify_blocked:$("editnotifyblocked").checked,notify_tcp:$("editnotifytcp").checked};const result=await api("/api/targets/"+id,{method:"PATCH",body:JSON.stringify(body)});$("editdlg").close();await load();if(result.check_scheduled)alert("IP изменён. Новая проверка запущена.");}catch(x){$("editerror").textContent=x.message}};

$("closeprobe").onclick=()=>$("probedlg").close();
function verdictClass(v){
 const a=Array.isArray(v)?v:[];
 if(a.includes("uncertain"))return "uncertain";
 if(a.some(x=>["cdn_block","sni_block","dns_spoofing","tspu_block"].includes(x)))return "alert";
 if(a.includes("ok")||a.includes("whitelist"))return "good";
 return "alert";
}
function verdictText(v){
 const names={ok:"Доступен",uncertain:"Неясно",cdn_block:"CDN block",sni_block:"SNI block",dns_spoofing:"DNS spoofing",tspu_block:"ТСПУ block",whitelist:"Белый список"};
 return (Array.isArray(v)?v:[]).map(x=>names[x]||x).join(", ")||"Вердикт не указан";
}
async function openProbe(id){
 $("probe-target").textContent="Загрузка сохранённых результатов…";
 $("probe-content").innerHTML='<p class="probe-empty">Получаем данные Probe…</p>';
 $("probedlg").showModal();
 try{
  const d=await api("/api/targets/"+id),t=d.target,c=d.checks[0]||{},p=c.probe||{},events=Array.isArray(p.events)?p.events:[];
  const rows=events.filter(x=>x.event==="result"&&x.data).map(x=>x.data);
  const expected=Number(p.online_probes??0),answered=Number(p.response_count??rows.length);
  const good=rows.filter(x=>verdictClass(x.verdicts)==="good").length;
  const uncertain=rows.filter(x=>verdictClass(x.verdicts)==="uncertain").length;
  const alert=rows.length-good-uncertain;
  const noResponse=Math.max(0,expected-answered);
  $("probe-target").textContent=(t.name?t.name+" · ":"")+t.ip;
  const nodes=rows.map((x,i)=>{
   const cls=verdictClass(x.verdicts),label=x.region||x.provider||("Probe "+(x.probe_id||i+1));
   const sub=x.provider&&x.region?x.provider:"";
   return '<div class="probe-node '+cls+'"><b>'+esc(label)+'</b><small>'+esc(sub||verdictText(x.verdicts))+'</small></div>';
  }).join("");
  const fill=(n,total)=>total?Math.min(100,n/total*100):0;
  let message=p.status==="not_configured"?"Не задан CHEBURCHECK_API_TOKEN.":p.status==="error"?(p.message||"Ошибка запроса Probe."):"";
  $("probe-content").innerHTML=`
   <div class="probe-overview">
    <div class="probe-banner"><strong>${p.status==="done"?"ПРОВЕРКА ЗАВЕРШЕНА":esc((p.status||"нет данных").toUpperCase())}</strong><span>${message?esc(message):"Результаты публичных сетевых сканеров"}</span></div>
    <div class="probe-ip"><span>ПРОВЕРЯЕМЫЙ IP-АДРЕС</span><strong>${esc(t.ip)}</strong></div>
   </div>
   <div class="probe-section-title"><span>⌁ РЕЗУЛЬТАТЫ СКАНЕРОВ</span><span class="probe-live">${answered} ответов из ${expected||"—"}</span></div>
   <div class="probe-layout">
    <section class="probe-panel"><div class="probe-map">${nodes||'<div class="probe-empty">Ответы сканеров пока не сохранены. Запустите проверку IP ещё раз.</div>'}</div>
     <div class="probe-legend"><span><i style="background:#13bf5c"></i>Доступен / whitelist</span><span><i style="background:#8c8c8c"></i>Неясно</span><span><i style="background:#82434a"></i>Есть признаки блокировки</span><span><i style="background:#444"></i>Нет ответа</span></div>
    </section>
    <aside class="probe-summary"><h3>Что обнаружено</h3><p>Сводка по ответившим сканерам. Один сканер может вернуть несколько вердиктов.</p>
     <div class="probe-stat"><div><span class="green">Доступен</span><b>${good} / ${expected||rows.length}</b></div><div class="probe-bar"><i style="width:${fill(good,expected||rows.length)}%"></i></div></div>
     <div class="probe-stat uncertain"><div><span>Неясно</span><b>${uncertain} / ${expected||rows.length}</b></div><div class="probe-bar"><i style="width:${fill(uncertain,expected||rows.length)}%"></i></div></div>
     <div class="probe-stat alert"><div><span>Другие вердикты</span><b>${alert} / ${expected||rows.length}</b></div><div class="probe-bar"><i style="width:${fill(alert,expected||rows.length)}%"></i></div></div>
     <div class="probe-stat"><div><span>Не ответили</span><b>${noResponse} / ${expected||"—"}</b></div><div class="probe-bar"><i style="width:${fill(noResponse,expected)}%;background:#777"></i></div></div>
    </aside>
   </div>
    `;
 }catch(e){$("probe-target").textContent="Не удалось загрузить результаты";$("probe-content").innerHTML='<div class="probe-empty">'+esc(e.message)+'</div>'}
}
const sidebar=$("sidebar-toggle"),side=document.querySelector("aside");function setSidebarHidden(hidden){side.classList.toggle("sidebar-hidden",hidden);sidebar.textContent=hidden?"Показать панель":"Скрыть панель";sidebar.setAttribute("aria-expanded",String(!hidden));localStorage.setItem("ip-monitor-sidebar-hidden",hidden?"1":"0")}const savedSidebar=localStorage.getItem("ip-monitor-sidebar-hidden")==="1";setSidebarHidden(savedSidebar);sidebar.onclick=()=>setSidebarHidden(!side.classList.contains("sidebar-hidden"));load();setInterval(load,30000);
