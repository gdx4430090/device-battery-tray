# -*- coding: utf-8 -*-
"""CDP 挂钩迈从官方驱动页 WebHID 收发帧。

流程：
  1. 取 /json 中 mchose.com.cn 的 page 目标；
  2. WebSocket 连接 CDP，注入 HIDDevice.prototype.sendReport 与 inputreport 监听；
  3. 轮询 navigator.hid.getDevices() 自动包装新连接设备；
  4. 读取 window.__hidLog 记录的收发字节。

用法：
  python cdp_hid.py install    # 注入 hook
  python cdp_hid.py log       # 读取已记录日志
  python cdp_hid.py devices    # 列出当前已授权设备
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
        if t["type"] == "page" and "mchose.com.cn" in t["url"]:
            return t
    raise SystemExit("未找到迈从驱动页目标")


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


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "log"
    target = get_page_target()
    ws = websocket.create_connection(target["webSocketDebuggerUrl"], timeout=10)
    try:
        if cmd == "install":
            print(cdp_eval(ws, HOOK_JS))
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
