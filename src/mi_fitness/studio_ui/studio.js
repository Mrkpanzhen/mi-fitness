"use strict";
const $ = (q) => document.querySelector(q);
const icons = {
  pulse:"<path d='M2 12h4l3-7 4 14 3-10 2 3h4'/>",
  bars:"<path d='M5 19v-5m7 5V9m7 10V4'/>",
  sleep:"<path d='M3 18v-9m0 5h18v4M6 11V8h5a3 3 0 0 1 3 3M14 10h4a3 3 0 0 1 3 3v1'/>",
  steps:"<circle cx='16' cy='4' r='2'/><path d='m5 10 4-3 5 2 3 4h4M14 9l-3 5 3 3-2 4m-1-7-3 4H3'/>",
  heart:"<path d='M20.5 5.5a5 5 0 0 0-7 0L12 7l-1.5-1.5a5 5 0 0 0-7 7L12 21l8.5-8.5a5 5 0 0 0 0-7z'/>",
  moon:"<path d='M21 13a9 9 0 1 1-10-10 7 7 0 0 0 10 10z'/>",
  sync:"<path d='M20 7h-5m5-5v5M4 17h5m-5 5v-5m0-5a8 8 0 0 1 14-6l2 1M4 17l2 1a8 8 0 0 0 14-6'/>",
  lock:"<rect x='5' y='11' width='14' height='10' rx='2'/><path d='M8 11V8a4 4 0 0 1 8 0v3'/>",
  trend:"<path d='m3 18 6-6 4 3 7-9m-5 0h5v5'/>",
  calendar:"<rect x='3' y='5' width='18' height='16' rx='2'/><path d='M7 3v4m10-4v4M3 10h18m-14 5h2m3 0h2'/>",
};
const icon = (name) => "<svg aria-hidden='true' viewBox='0 0 24 24' fill='none' stroke='currentColor' stroke-width='1.9' stroke-linecap='round' stroke-linejoin='round'>" + icons[name] + "</svg>";
for (const n of document.querySelectorAll("[data-icon]")) n.innerHTML = icon(n.dataset.icon);
const metrics = {
  avg_bpm:["平均心率","bpm"], resting_bpm:["静息心率","bpm"], max_bpm:["最高心率","bpm"],
  min_bpm:["最低心率","bpm"], sleep_minutes:["睡眠时长","分钟"], sleep_score:["睡眠评分","分"],
  steps:["每日步数","步"], distance_m:["步行距离","米"], activity_kcal:["活动消耗","千卡"],
  stand_count:["有效站立","次"], active_minutes:["中高强度活动","分钟"], avg_spo2:["平均血氧","%"],
};
const pages = {
  overview:["健康总览","把每天的变化，连成一条看得懂的线。","avg_bpm"],
  sleep:["睡眠","看看你的睡眠时长、分期和作息。","sleep_minutes"],
  steps:["活动","看步数、运动时长与每天的活动目标。","steps"],
  heart:["心率","对照日均、静息、最高与最低心率。","avg_bpm"],
  sync:["数据同步","首次导入历史，或补齐最近的记录。","avg_bpm"],
};
const labels = {
  sleep:"睡眠", steps:"步数", heart_rate:"心率", spo2:"血氧", calories:"活动消耗",
  valid_stand:"有效站立", intensity:"中高强度活动", weight:"体重", blood_pressure:"血压",
};
const state = {days:7,end:"",page:"overview",metric:"avg_bpm",report:null,detail:{},request:0};
const num = (x) => Number.isFinite(x) ? new Intl.NumberFormat("zh-CN",{maximumFractionDigits:1}).format(x) : "—";
const dur = (x) => Number.isFinite(x) ? Math.floor(x / 60) + "小时" + (x % 60) + "分" : "—";
const short = (date) => date.slice(5).replace("-","/");
const formatTime = (v) => {
  if (!Number.isFinite(v) || v <= 0) return "—";
  return new Intl.DateTimeFormat("zh-CN",{timeZone:"Asia/Shanghai",month:"numeric",day:"numeric",
    hour:"2-digit",minute:"2-digit",hourCycle:"h23"}).format(new Date(v > 1e10 ? v : v * 1000));
};
const esc = (v) => String(v).replace(/[&<>"']/g, (c) => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const plain = (key,v) => !Number.isFinite(v) ? "—" : (key === "sleep_minutes" ? dur(v) : num(v) + " " + metrics[key][1]);
const absDate = (value) => {
  const parts = Object.fromEntries(new Intl.DateTimeFormat("en-CA",{timeZone:"Asia/Shanghai",
    year:"numeric",month:"2-digit",day:"2-digit"}).formatToParts(value).map((p)=>[p.type,p.value]));
  return [parts.year,parts.month,parts.day].join("-");
};
const banner = (msg) => {$("#status").textContent = msg || ""; $("#status").hidden = !msg;};

async function request(path, options) {
  const res = await fetch(path, options);
  const body = await res.json();
  if (!res.ok) throw new Error(body.error || "本地应用暂时无响应。");
  return body;
}
function setPage(page) {
  state.page = page;
  state.metric = pages[page][2];
  $("#title").textContent = pages[page][0];
  $("#subtitle").textContent = pages[page][1];
  $("#sync-view").hidden = page !== "sync";
  $("#dashboard").hidden = page === "sync";
  for (const btn of document.querySelectorAll("nav button")) {
    if (btn.dataset.section === page) btn.setAttribute("aria-current","page");
    else btn.removeAttribute("aria-current");
  }
  render();
}
async function refresh() {
  const id = ++state.request;
  $("#dashboard").setAttribute("aria-busy","true");
  try {
    const qs = new URLSearchParams({days:String(state.days),end:state.end});
    const report = await request("/api/report?" + qs);
    const detail = await request("/api/day?" + new URLSearchParams({day:state.end}));
    if (id !== state.request) return;
    state.report = report;
    state.detail = detail;
    render();
  } catch (e) {
    if (id === state.request) banner(e.message);
  } finally {
    if (id === state.request) $("#dashboard").setAttribute("aria-busy","false");
  }
}

function render() {
  if (!state.report) return;
  const r = state.report, curr = r.days.at(-1), prev = r.days.at(-2) || {};
  $("#demo").hidden = !r.demo;
  banner(!r.demo && !r.days.some((d) => Object.keys(d).length > 1) ?
    "这段日期暂无记录。首次使用请打开「数据同步」；未上传的日期不会显示为 0。" : "");
  $("#sync-state").textContent = r.demo ? "正在浏览演示数据。要连接本人账号，请用普通模式启动。"
    : (r.configured ? "已在本机配置小米账号。" : "还没有配置小米账号。") +
      (r.last_sync ? " 上次同步：" + formatTime(new Date(r.last_sync).getTime()) : "");
  $("#run-sync").disabled = r.demo || !r.configured || $("#run-sync").dataset.busy === "1";
  $("#connection-guide").hidden = r.demo || r.configured || desktop;
  $("#desktop-connect").hidden = r.demo || !desktop;
  const warnings = $("#warnings");
  warnings.replaceChildren(...r.sync_warnings.map(({metric,reason}) => {
    const li = document.createElement("li"); li.textContent = (labels[metric] || metric) + "：" + reason; return li;
  }));
  warnings.hidden = !r.sync_warnings.length;
  drawKpis(curr,prev);
  const selection = $("#metric");
  if (!selection.options.length) {
    for (const [key,[label,unit]] of Object.entries(metrics)) selection.add(new Option(label + "（" + unit + "）",key));
  }
  selection.value = state.metric;
  drawChart(r.days);
  drawInsight(curr,r.measurements);
  drawTable(r.days);
}
function drawKpis(row, previous) {
  $("#kpis").innerHTML = [
    ["sleep_minutes","sleep","sleep","moon"],["steps","steps","steps","trend"],["avg_bpm","heart","heart","pulse"],
  ].map(([key,kind,shape,wm]) => {
    const n = row[key], p = previous[key];
    const value = !Number.isFinite(n) ? "—" : key === "sleep_minutes" ?
      Math.floor(n / 60) + "<small>小时</small>" + n % 60 + "<small>分</small>"
      : num(n) + (key === "avg_bpm" ? "<small>bpm</small>" : "");
    const delta = Number.isFinite(n) && Number.isFinite(p)
      ? "较前一日 " + (n > p ? "+" : n < p ? "−" : "±") + num(Math.abs(n-p)) + " " + metrics[key][1]
      : Number.isFinite(n) ? "前一日暂无可对照记录" : "所选日期暂无记录";
    return "<button class='tile " + kind + "' data-go='" + kind + "'><span class='tile-name'>" + icon(shape)
      + metrics[key][0] + "</span><span class='watermark'>" + icon(wm) + "</span><span class='value'>"
      + value + "</span><span class='delta'>" + delta + "</span></button>";
  }).join("");
}
function drawChart(rows) {
  const key = state.metric, valid = rows.map((r) => r[key]).filter(Number.isFinite);
  $("#chart-note").textContent = valid.length + "/" + rows.length + " 天有记录 · 缺失日期不补零";
  if (!valid.length) {
    $("#chart").innerHTML = "<p class='empty subtle'>这段时间没有这个指标的记录，试试换个指标或拉长时间范围。</p>";
    return;
  }
  const w = 650, h = 235, left = 51, right = 20, top = 13, bottom = 203;
  const min = Math.min(...valid), max = Math.max(...valid), spread = max-min || Math.max(1, Math.abs(max)*.12);
  const lo = Math.max(0,min-spread*.15), hi = max+spread*.18;
  const x = (i) => left + (w-left-right) * (rows.length === 1 ? .5 : i/(rows.length-1));
  const y = (v) => bottom - (bottom-top)*(v-lo)/(hi-lo);
  const chunks = [];
  let chunk = [];
  for (const [i,r] of rows.entries()) {
    if (Number.isFinite(r[key])) chunk.push([x(i),y(r[key]),r]);
    else if (chunk.length) {chunks.push(chunk);chunk=[];}
  }
  if (chunk.length) chunks.push(chunk);
  const lines = [];
  for (let i=0;i<=5;i++) {
    const n = top+(bottom-top)*i/5;
    lines.push("<line class='grid' x1='"+left+"' y1='"+n+"' x2='"+(w-right)+"' y2='"+n+"'/>"
      + "<text x='"+(left-8)+"' y='"+(n+4)+"' text-anchor='end'>"+num(Math.round(hi-(hi-lo)*i/5))+"</text>");
  }
  const marks = new Set(Array.from({length:Math.min(rows.length,7)},(_,i) =>
    rows.length===1 ? 0 : Math.round(i*(rows.length-1)/Math.min(rows.length-1,6))));
  for (const i of marks) {
    const a = x(i);
    lines.push("<line class='grid' x1='"+a+"' y1='"+top+"' x2='"+a+"' y2='"+bottom+"'/>"
      + "<text x='"+a+"' y='225' text-anchor='middle'>"+short(rows[i].day)+"</text>");
  }
  for (const group of chunks) {
    const points = group.map(([x,y])=>x+","+y).join(" ");
    if (group.length > 1) {
      lines.push("<polygon fill='url(#shade)' points='"+group[0][0]+","+bottom+" "+points+" "+group.at(-1)[0]+","+bottom+"'/>"
        + "<polyline class='line' points='"+points+"'/>");
    }
    for (const [x,y,r] of group) {
      if (rows.length<=30 || group.length<=2 || r===rows.at(-1))
        lines.push("<circle class='point' cx='"+x+"' cy='"+y+"' r='"+(rows.length<10?4.5:2.8)+"'><title>"
          + esc(r.day + " · " + plain(key,r[key]))+"</title></circle>");
    }
  }
  $("#chart").innerHTML = "<svg role='img' aria-label='"+esc(metrics[key][0]+"近"+rows.length+"天趋势")
    +"' viewBox='0 0 "+w+" "+h+"'><defs><linearGradient id='shade' x1='0%' x2='0%' y1='0%' y2='100%'>"
    +"<stop stop-color='#a4eee0' stop-opacity='.83'/><stop offset='1' stop-color='#e9f9f6' stop-opacity='.22'/>"
    +"</linearGradient></defs>"+lines.join("")+"</svg>";
}
function drawInsight(row, measurements) {
  const sd = $("#insight");
  if (state.page==="heart") {
    sd.innerHTML = "<h2>"+icon("heart")+"心率与测量</h2><ul class='timeline'>"
      + ["avg_bpm","resting_bpm","min_bpm","max_bpm","avg_spo2"].map((k)=>"<li>"+metrics[k][0]+"："+plain(k,row[k])+"</li>").join("")
      + measurements.filter((r)=>r.day===row.day&&r.metric==="blood_pressure").map((r)=>
        "<li>"+formatTime(r.unix_seconds)+"：血压 "+num(r.systolic_mmhg)+"/"+num(r.diastolic_mmhg)+" mmHg</li>").join("")
      + "</ul><p class='micro'>仅展示设备已上传的指标。</p>";
    return;
  }
  if (state.page==="steps") {
    const ratio = row.step_goal>0 && Number.isFinite(row.steps) ? Math.round(row.steps/row.step_goal*100) : null;
    sd.innerHTML = "<h2>"+icon("steps")+"活动摘要</h2>"
      + (ratio===null ? "<p class='subtle'>当日尚无步数目标数据。</p>" : stage("步数目标",num(row.steps)+"/"+num(row.step_goal)+" 步",ratio,"teal"))
      + "<ul class='timeline'>"+["distance_m","activity_kcal","active_minutes","stand_count"].map((k)=>
        "<li>"+metrics[k][0]+"："+plain(k,row[k])+"</li>").join("")
      + measurements.filter((r)=>r.day===row.day&&r.metric==="weight").map((r)=>
        "<li>"+formatTime(r.unix_seconds)+"：体重 "+num(r.weight_kg)+" kg</li>").join("")+"</ul>";
    return;
  }
  const fields = [["deep_minutes","深睡",""],["light_minutes","浅睡","teal"],
    ["rem_minutes","快速眼动（REM）","purple"],["awake_minutes","清醒","gray"]];
  const total = fields.reduce((sum,[key])=>sum+(row[key]||0),0);
  const sessions = Array.isArray(state.detail.sleep?.segment_details) ? state.detail.sleep.segment_details : [];
  sd.innerHTML = "<h2>"+icon("sleep")+"睡眠结构</h2>"
    + (total>0 ? fields.map(([k,name,color])=>stage(name,dur(row[k]),Number.isFinite(row[k])? Math.round(row[k]/total*100):null,color)).join("")
    : "<p class='subtle'>当日没有可用的睡眠分期记录。</p>")
    + (state.page==="sleep" && sessions.length ? "<ul class='timeline'>"+sessions.map((s)=>
      "<li>"+formatTime(s.bedtime)+" → "+formatTime(s.wake_up_time)+" · "+dur(s.duration)+"</li>").join("")+"</ul>" : "")
    + "<p class='micro'>"+(Number.isFinite(row.sleep_minutes)?"总睡眠 "+dur(row.sleep_minutes)+"。":"") + "按设备上报日归档，睡眠可跨午夜。</p>";
}
function stage(name,value,ratio,color) {
  return "<div class='stage "+color+"'><div><label>"+name+"</label><b>"+value
    +(Number.isFinite(ratio)?" · "+ratio+"%":"")+"</b></div><progress max='100' value='"
    +(Number.isFinite(ratio)?Math.min(ratio,100):0)+"' aria-label='"+name+"'></progress></div>";
}
function drawTable(rows) {
  const cols = {sleep:["sleep_minutes","sleep_score","avg_bpm"],steps:["steps","distance_m","active_minutes"],
    heart:["avg_bpm","resting_bpm","max_bpm"],overview:["sleep_minutes","steps","avg_bpm"]}[state.page] || ["sleep_minutes","steps","avg_bpm"];
  $("#record-head").innerHTML = "<tr><th scope='col'>日期</th>"+cols.map(k=>"<th scope='col'>"+metrics[k][0]+"</th>").join("")+"</tr>";
  $("#record-body").innerHTML = rows.slice(-8).reverse().map(r=>"<tr><td><button class='row-date' data-date='"
    +r.day+"'>"+r.day+"</button></td>"+cols.map(k=>"<td>"+plain(k,r[k])+"</td>").join("")+"</tr>").join("");
}
document.querySelector("nav").addEventListener("click",(e)=>{
  const item=e.target.closest("[data-section]"); if (item) setPage(item.dataset.section);
});
$("#open-sync").addEventListener("click",()=>setPage("sync"));
$("#kpis").addEventListener("click",(e)=>{
  const item=e.target.closest("[data-go]"); if (item) setPage(item.dataset.go);
});
$(".segmented").addEventListener("click",(e)=>{
  const item=e.target.closest("[data-days]"); if(!item) return;
  state.days=Number(item.dataset.days);
  for(const b of $(".segmented").querySelectorAll("button")) b.setAttribute("aria-pressed",String(b===item));
  refresh();
});
$("#date").addEventListener("change",(e)=>{if(e.target.value){state.end=e.target.value;refresh();}});
$("#record-body").addEventListener("click",(e)=>{
  const row=e.target.closest("[data-date]"); if(row){state.end=row.dataset.date;$("#date").value=state.end;refresh();}
});
$("#metric").addEventListener("change",(e)=>{state.metric=e.target.value;if(state.report)drawChart(state.report.days);});
$("#run-sync").addEventListener("click",async()=>{
  const button=$("#run-sync"), progress=$("#sync-progress");
  button.disabled=true;button.dataset.busy="1";progress.textContent="正在从小米读取历史。首次同步较长窗口可能需要几分钟…";
  try {
    const result=await request("/api/sync",{method:"POST",headers:{"Content-Type":"application/json","X-Mi-Studio":"local"},body:JSON.stringify({days:Number($("#sync-days").value)})});
    progress.textContent=result.metrics.length ? "同步完成：新增或更新 "+num(result.changes)+" 条。"
      +(result.warnings.length?" 有部分指标未取到，见下方。":"") : "这次没有成功同步指标，请查看下方说明。";
    await refresh();
  } catch(e) {progress.textContent=e.message;}
  finally {delete button.dataset.busy;button.disabled=!state.report?.configured||state.report.demo;}
});
state.end = absDate(new Date());
$("#date").value = state.end;
refresh();


let desktop = false, desktopPoll = 0, shownPhase = "";
const wakeDesktop = () => {
  if (desktop || !window.pywebview?.api) return;
  desktop = true;
  $("#connection-guide").hidden = true;
  refresh();
};
window.addEventListener("pywebviewready", wakeDesktop);
wakeDesktop();
const desktopMode = new URLSearchParams(location.search).get("section");
if (location.search.includes("desktop=")) history.replaceState(null, "", "/");
if (desktopMode === "sync") setPage("sync");

function showAccount(result) {
  const message = $("#desktop-status"), qr = $("#desktop-qr"), owner = $("#desktop-owner");
  const busy = ["loading","scan","saving"].includes(result.phase);
  $("#desktop-scan").disabled = busy;
  $("#desktop-token").disabled = busy;
  qr.hidden = result.phase !== "scan";
  owner.hidden = result.phase !== "choose";
  message.textContent = result.message || ({
    loading:"正在连接小米，请稍候…", scan:"请用手机的小米运动健康扫码，按手机提示确认。",
    choose:"请选择你自己的记录，不要选其他亲友。", complete:"已连接。现在可以点击「开始同步」。",
    saving:"正在保存本机连接…",
  })[result.phase] || "";
  if (!qr.hidden && qr.getAttribute("src") !== result.qr) qr.src = result.qr;
  if (qr.hidden) qr.removeAttribute("src");
  if (!owner.hidden && shownPhase !== "choose") {
    $("#desktop-members").replaceChildren(new Option("请选择",""), ...result.members.map(
      ({uid,label}) => new Option(label + "（UID " + uid + "）", uid)
    ));
  }
  shownPhase = result.phase;
  return busy;
}
async function pollAccount() {
  clearTimeout(desktopPoll);
  try {
    if (showAccount(await window.pywebview.api.account_state())) {
      desktopPoll = setTimeout(pollAccount, 950);
    }
  } catch (_) {
    showAccount({phase:"error",message:"无法检查连接状态，请重试。"});
  }
}
async function beginAccount(call) {
  $("#desktop-scan").disabled = true;
  $("#desktop-token").disabled = true;
  $("#desktop-status").textContent = "正在准备…";
  try {
    await window.pywebview.api[call]();
    await pollAccount();
  } catch (_) {
    showAccount({phase:"error",message:"无法启动连接，请重试。"});
  }
}
$("#desktop-scan").addEventListener("click",() => beginAccount("start_qr"));
$("#desktop-token").addEventListener("click",() => beginAccount("choose_token"));
$("#desktop-confirm").addEventListener("click",async () => {
  const choice = $("#desktop-members").value;
  if (!choice) {$("#desktop-status").textContent = "请先选择你自己的共享记录。"; return;}
  const button = $("#desktop-confirm");
  button.disabled = true;
  try {
    const result = await window.pywebview.api.confirm_owner(choice);
    if (!result.ok) {showAccount({phase:"error",message:result.message}); return;}
    showAccount({phase:"complete"});
    await refresh();
  } catch (_) {
    showAccount({phase:"error",message:"无法保存连接，请重试。"});
  } finally {button.disabled = false;}
});
