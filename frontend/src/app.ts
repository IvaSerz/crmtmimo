import htmx from "htmx.org";
import {createIcons, Sun, Moon, LayoutDashboard, Users, Contact, Boxes, Folder,
  BookOpen, ShieldCheck, Blocks, History, X, Building2, ChevronsUpDown,
  Search, Settings, PanelLeft, ChevronRight, Plus, Check, CalendarDays,
  ArrowUpRight, Layers, Component, Orbit, Hexagon, Box, File, Download} from "lucide";

const icons = {Sun, Moon, LayoutDashboard, Users, Contact, Boxes, Folder,
  BookOpen, ShieldCheck, Blocks, History, X, Building2, ChevronsUpDown,
  Search, Settings, PanelLeft, ChevronRight, Plus, Check, CalendarDays,
  ArrowUpRight, Layers, Component, Orbit, Hexagon, Box, File, Download};
Object.assign(htmx.config, {historyCacheSize:0, allowEval:false,
  allowScriptTags:false, includeIndicatorStyles:false, selfRequestsOnly:true});
const root = document.documentElement;
const byId = (id:string) => document.getElementById(id)!;
const save = (key:string, value:string) => {
  try { localStorage.setItem(key,value); } catch { /* Session-only preference. */ }
};
function theme(mode:string) {
  root.dataset.theme = mode;
  document.querySelectorAll<HTMLButtonElement>("[data-mode]").forEach(button => {
    button.setAttribute("aria-pressed", String(button.dataset.mode === mode));
    button.onclick = () => { theme(button.dataset.mode!); save("theme",root.dataset.theme!); };
  });
}
theme(root.dataset.theme || "light");
createIcons({icons});
window.addEventListener("pageshow", e => { if (e.persisted) location.reload(); });

function workspace(){
  const mobile = matchMedia("(max-width: 800px)");
  const side = byId("side"), toggle = byId("toggle"), shade = byId("shade");
  const resize = byId("resize");
  function drawer(open:boolean) {
    side.classList.toggle("open",open);
    side.inert = mobile.matches && !open;
    byId("work").inert = open;
    shade.hidden = !open;
    toggle.setAttribute("aria-expanded",String(mobile.matches ? open : !root.classList.contains("compact")));
  }
  function close(){ drawer(false); toggle.focus(); }
  drawer(false);
  mobile.onchange = () => drawer(false);
  shade.onclick = byId("close").onclick = close;
  toggle.onclick = () => {
    if(mobile.matches) {drawer(true); byId("close").focus();}
    else {save("compact", String(root.classList.toggle("compact"))); drawer(false);}
  };
  function width(px:number){
    const value = String(Math.max(222,Math.min(360,px)));
    root.style.setProperty("--side",value+"px");
    resize.setAttribute("aria-valuenow",value);
  }
  try {width(Number(localStorage.getItem("sidebar")) || 256);} catch {width(256);}
  const persist = () => save("sidebar", resize.getAttribute("aria-valuenow")!);
  resize.onpointerdown = e => resize.setPointerCapture(e.pointerId);
  resize.onpointermove = e => {if(resize.hasPointerCapture(e.pointerId)) width(e.clientX);};
  resize.onlostpointercapture = persist;
  resize.onkeydown = e => {
    if(["ArrowLeft","ArrowRight"].includes(e.key)){
      e.preventDefault(); width(side.offsetWidth+(e.key==="ArrowLeft"?-12:12)); persist();
    }
  };
  const input = document.querySelector<HTMLInputElement>("#palette input")!;
  function show(id:string){
    const dialog = byId(id) as HTMLDialogElement;
    dialog.showModal();
    if(id==="palette"){
      input.value="";
      byId("results").replaceChildren();
      input.focus(); htmx.trigger(input,"refresh");
    }
  }
  document.querySelectorAll<HTMLButtonElement>("[data-open]").forEach(b=>b.onclick=()=>show(b.dataset.open!));
  document.querySelectorAll<HTMLButtonElement>("[data-close]").forEach(b=>b.onclick=()=>b.closest("dialog")!.close());
  document.addEventListener("keydown", e=>{
    if(document.querySelector("dialog[open]")) return;
    if((e.ctrlKey||e.metaKey) && e.code==="KeyK"){e.preventDefault();show("palette");}
    if(!shade.hidden && e.key==="Escape") close();
    if(!shade.hidden && e.key==="Tab"){
      const last=side.querySelector<HTMLElement>(".account")!;
      const first=side.querySelector<HTMLElement>(".brand")!;
      if(e.shiftKey && document.activeElement===first){ e.preventDefault();last.focus(); }
      else if(!e.shiftKey && document.activeElement===last){ e.preventDefault();first.focus(); }
    }
  });
  input.onkeydown = e=>{
    if(e.key==="ArrowDown") {e.preventDefault();byId("results").querySelector("a")?.focus();}
  };
  document.body.addEventListener("htmx:afterSwap",()=>createIcons({icons}));
  for(const name of ["htmx:responseError","htmx:sendError"])
    document.body.addEventListener(name,()=>byId("results").textContent="Поиск недоступен. Обновите страницу.");
}
if(byId("side")) workspace();
