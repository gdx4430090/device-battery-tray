# -*- coding: utf-8 -*-
"""CDP 挂钩 NuPhY IO 网页 WebHID 收发帧（对照 cdp_hid.py，域名改为 nuphy）。

用法：
  python cdp_nuphy.py install    # 注入 hook
  python cdp_nuphy.py log        # 读取已记录日志
  python cdp_nuphy.py devices    # 列出当前已授权设备
"""
import json
import sys
import urllib.request

import websocket

CDP_HTTP = "http://127.0.0.1:9222"


def get_page_target():
    with urllib.request.urlopen(CDP_HTTP + "/json") as r:
        targets = json.load(r)
    for t in targets:
        if t["type"] == "page" and "nuphy" in t["url"]:
            return t
    raise SystemExit("未找到 NuPhY IO 页面目标")


def cdp_eval(ws, expr, return_by_value=True):
    ws.send(json.dumps({
        "id": 1,
        "method": "Runtime.evaluate",
        "params": {"expression": expr, "returnByValue": return_by_value, "awaitPromise": True},
    }))
    while True:
        msg = json.loads(ws.recv())
        if msg.get("id") == 1:
            return msg.get("result", {}).get("result", {}).get("value")


HOOK_JS = r"""
(function(){
  function hex(arr){ return Array.from(arr).map(b=>b.toString(16).padStart(2,'0')).join(' '); }
  const proto = HIDDevice.prototype;

  if(!proto.__sendHooked){
    proto.__sendHooked = true;
    const origSend = proto.sendReport;
    proto.sendReport = function(reportId, data){
      try { window.__hidLog.push({dir:'out', rid:reportId, data: hex(data)}); } catch(e){}
      return origSend.call(this, reportId, data);
    };
    const origSendFeat = proto.sendFeatureReport;
    proto.sendFeatureReport = function(reportId, data){
      try { window.__hidLog.push({dir:'feat-out', rid:reportId, data: hex(data)}); } catch(e){}
      return origSendFeat.call(this, reportId, data);
    };
    const origRecv = proto.receiveFeatureReport;
    proto.receiveFeatureReport = async function(reportId){
      const view = await origRecv.call(this, reportId);
      try { window.__hidLog.push({dir:'feat-in', rid:reportId, data: hex(new Uint8Array(view.buffer))}); } catch(e){}
      return view;
    };
  }

  function wrapDevice(d){
    if(d.__wrapped) return;
    d.__wrapped = true;
    d.addEventListener('inputreport', (ev)=>{
      try { window.__hidLog.push({dir:'in', rid:ev.reportId, data: hex(new Uint8Array(ev.data.buffer))}); } catch(e){}
    });
  }
  async function poll(){
    const devs = await navigator.hid.getDevices();
    devs.forEach(wrapDevice);
  }
  if(!window.__hidLog) window.__hidLog = [];
  setInterval(poll, 500);
  poll();
  return 'hook installed';
})()
"""


def cdp_call(ws, method, params=None, msg_id=2):
    ws.send(json.dumps({"id": msg_id, "method": method, "params": params or {}}))
    while True:
        msg = json.loads(ws.recv())
        if msg.get("id") == msg_id:
            return msg.get("result", {})


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "log"
    target = get_page_target()
    ws = websocket.create_connection(target["webSocketDebuggerUrl"], timeout=10)
    try:
        if cmd == "install":
            print(cdp_eval(ws, HOOK_JS))
        elif cmd == "enum":
            js = ("JSON.stringify((function(){const out={};function walk(o,path,d){if(d>4||!o||typeof o!=='object')return;"
                  "for(const k of Object.keys(o)){try{if(/^(EG|E\\$|P3|S4)$/.test(k)){out[path+'.'+k]=o[k]}"
                  "const v=o[k];if(v&&typeof v==='object'&&d<4)walk(v,path+'.'+k,d+1)}catch(e){}}}"
                  "walk(window.keyboardApi,'api',0);return out})())")
            print(cdp_eval(ws, js))
        elif cmd == "state":
            js = ("JSON.stringify((function(){const out={};function walk(o,path,d){if(d>3||!o||typeof o!=='object')return;"
                  "for(const k of Object.keys(o)){try{const v=o[k];if(/percent|battery|level|status|charge/i.test(k)&&(typeof v!=='object'||v==null)){out[path+'.'+k]=v}"
                  "if(v&&typeof v==='object'&&d<3)walk(v,path+'.'+k,d+1)}}catch(e){}}walk(window.keyboardApi,'api',0);return out})())")
            print(cdp_eval(ws, js))
        elif cmd == "parse":
            js = ("JSON.stringify({parse:(window.keyboardApi.parseReportData?window.keyboardApi.parseReportData.toString():null),"
                  "kbHIDkeys:window.keyboardApi.kbHID?Object.keys(window.keyboardApi.kbHID):null,"
                  "state:window.keyboardApi.lastKeyboardState})")
            open("nuphy_api.json", "w", encoding="utf-8").write(cdp_eval(ws, js) or "{}")
            print("saved nuphy_api.json")
        elif cmd == "api":
            js = ("JSON.stringify({keys:Object.keys(window.keyboardApi||{}),"
                  "bat:(window.keyboardApi&&window.keyboardApi.getBatteryState?window.keyboardApi.getBatteryState.toString():null)})")
            print(cdp_eval(ws, js))
        elif cmd == "scripts":
            print(cdp_eval(ws, "[...document.scripts].map(s=>s.src).filter(Boolean).join('\\n')"))
        elif cmd == "topdom":
            js = ("[...document.querySelectorAll('button,div[role=button]')]"
                  ".map((x,i)=>i+'|'+x.tagName+'|'+(x.className||'').toString().slice(0,24)+'|'+(x.innerText||'').trim().slice(0,16))"
                  ".filter(s=>!/\\|\\|$/.test(s)).slice(0,40).join('\\n')")
            print(cdp_eval(ws, js))
        elif cmd == "top":
            js = ("[...document.querySelectorAll('header,div,span,svg,img')]"
                  ".filter(x=>/battery|电池|电量|power|level|charge/i.test((x.className||'')+' '+(x.getAttribute('aria-label')||'')+' '+(x.getAttribute('title')||'')))"
                  ".map(x=>(x.tagName+'.'+(x.className||'').toString().slice(0,30)+' aria='+(x.getAttribute('aria-label')||'')+' title='+(x.getAttribute('title')||'')+' txt='+x.innerText.trim().slice(0,20))).join('\\n')")
            print(cdp_eval(ws, js))
        elif cmd == "shot":
            import base64
            res = cdp_call(ws, "Page.captureScreenshot", {"format": "png"})
            open("nuphy_page.png", "wb").write(base64.b64decode(res["data"]))
            print("saved nuphy_page.png", cdp_eval(ws, "[innerWidth,innerHeight].join('x')"))
        elif cmd == "shot_top":
            import base64
            w = cdp_eval(ws, "innerWidth"); h = cdp_eval(ws, "innerHeight")
            res = cdp_call(ws, "Page.captureScreenshot",
                           {"format": "png", "clip": {"x": w - 360, "y": 0, "width": 360, "height": 70, "scale": 2}})
            open("nuphy_top.png", "wb").write(base64.b64decode(res["data"]))
            print("saved nuphy_top.png", f"{w}x{h}")
        elif cmd == "dump":
            log = cdp_eval(ws, "JSON.stringify(window.__hidLog||[])")
            entries = json.loads(log or "[]")
            with open("nuphy_hid_log.json", "w", encoding="utf-8") as f:
                json.dump(entries, f, ensure_ascii=False, indent=1)
            print(f"saved {len(entries)} entries -> nuphy_hid_log.json")
        elif cmd == "batt":
            js = ("[...document.querySelectorAll('*')].map(x=>x.childNodes.length===1&&x.firstChild.nodeType===3?x.firstChild.textContent.trim():null)"
                  ".filter(t=>t&&(/电池|电量|battery|\\d+%/i.test(t))).slice(0,40).join('\\n')")
            print(cdp_eval(ws, js))
        elif cmd == "inspect":
            js = ("[...document.querySelectorAll('button,div,span,a')]"
                  ".filter(x=>x.innerText&&x.innerText.includes('授权'))"
                  ".map(x=>x.tagName+' | '+x.className+' | '+x.innerText.trim().slice(0,30)).join('\\n')")
            print(cdp_eval(ws, js))
        elif cmd == "clickauth":
            js = ("(function(){const b=[...document.querySelectorAll('div,button')]"
                  ".find(x=>(x.className||'').toString().includes('btnInside')||x.innerText.trim()==='授权连接');"
                  "if(b){b.click();return 'clicked'}return 'not found'})()")
            print(cdp_eval(ws, js))
        elif cmd == "goto":
            url = sys.argv[2]
            cdp_eval(ws, f"location.href={json.dumps(url)}")
            print("navigating", url)
        elif cmd == "text":
            print(cdp_eval(ws, "document.body.innerText.slice(0,1500)"))
        elif cmd == "devices":
            print(cdp_eval(ws,
                "(async()=>{const d=await navigator.hid.getDevices();"
                "return d.map(x=>x.vendorId.toString(16)+':'+x.productId.toString(16)+' '+x.productName).join('\n')})()"))
        elif cmd == "log":
            log = cdp_eval(ws, "JSON.stringify(window.__hidLog||[])")
            entries = json.loads(log or "[]")
            print(f"共 {len(entries)} 条收发记录")
            for e in entries:
                print(f"[{e['dir']}] rid={e['rid']}  {e['data']}")
    finally:
        ws.close()


if __name__ == "__main__":
    main()
