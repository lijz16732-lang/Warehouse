# -*- coding: utf-8 -*-
"""生成带示例数据的预览页（仅用于本地截图核对，不打包）。"""
import io
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HTML = os.path.join(ROOT, "android", "assets", "index.html")
OUT = os.path.join(ROOT, "android", "assets", "_preview.html")

SEED = {
    "items": [
        {"lid": 1, "code": "MI-00012", "brand": "小米", "model": "Redmi K70", "condition": "95 新",
         "price": 1899, "qty": 6, "shelf": "A3-02", "category": "手机", "remark": "", "sold_out": 0, "dirty": 0, "listed": 1},
        {"lid": 2, "code": "HW-00031", "brand": "华为", "model": "Mate60 Pro", "condition": "99 新",
         "price": 5499, "qty": 2, "shelf": "A1-08", "category": "手机", "remark": "", "sold_out": 0, "dirty": 1, "listed": 1},
        {"lid": 3, "code": "OP-00007", "brand": "OPPO", "model": "Find X7", "condition": "95 新",
         "price": 3299, "qty": 4, "shelf": "B2-01", "category": "手机", "remark": "", "sold_out": 0, "dirty": 0, "listed": 1},
        {"lid": 4, "code": "VV-00003", "brand": "vivo", "model": "X100", "condition": "9 成新",
         "price": 2999, "qty": 0, "shelf": "", "category": "手机", "remark": "", "sold_out": 1, "dirty": 1, "listed": 1},
        {"lid": 5, "code": "RY-00019", "brand": "荣耀", "model": "Magic6", "condition": "99 新",
         "price": 4199, "qty": 9, "shelf": "C1-05", "category": "手机", "remark": "", "sold_out": 0, "dirty": 0, "listed": 1},
    ],
    "sales": [
        {"lid": 101, "lidRef": 1, "code": "HW-00031", "brand": "华为", "model": "Mate60 Pro", "qty": 1,
         "price": 5499, "total": 5499, "buyer": "张先生", "sale_date": "2026-11-30 09:12", "out_type": "出售", "remark": "", "dirty": 0},
        {"lid": 102, "lidRef": 3, "code": "OP-00007", "brand": "OPPO", "model": "Find X7", "qty": 1,
         "price": 3299, "total": 3299, "buyer": "李女士", "sale_date": "2026-11-29 16:40", "out_type": "出售", "remark": "", "dirty": 1},
        {"lid": 103, "lidRef": 1, "code": "MI-00012", "brand": "小米", "model": "Redmi K70", "qty": 2,
         "price": 1899, "total": 3798, "buyer": "王老板", "sale_date": "2026-11-29 10:05", "out_type": "出售", "remark": "", "dirty": 0},
    ],
    "seq": 20, "prefix": "WK", "dev": "7F3", "theme": "light",
    "locCols": ["code", "brand", "model", "qty", "price", "shelf"], "kwHist": [],
    "share": {"base": "192.168.1.100:8500", "code": "", "token": "", "auto": 1,
              "last": "2026-11-30 09:32", "phBase": "", "phVer": ""},
}

EXTRA = """<script>
var SEED = %s;
window.addEventListener('load',function(){
  DB.items=SEED.items; DB.sales=SEED.sales; DB.prefix=SEED.prefix; DB.dev=SEED.dev;
  DB.share=SEED.share; DB.locCols=SEED.locCols; DB.theme='light'; DB.kwHist=[];
  document.body.classList.remove('dark');
  renderFlts(); loadLoc(''); loadRec(); refreshHead(); renderSync(); renderData();
  var q=new URLSearchParams(location.search);
  setTimeout(function(){
    if(q.get('mock')==='1'){
      DB.share.token='mock'; base=DB.share.base;
      api=function(m,p,b){
        var d=Promise.resolve({ok:true});
        if(p.indexOf('/m/api/stats')===0) d=Promise.resolve({range:{sales:'58420',amount:'54120',profit:'9860',refund:'4300',orders:32,qty:41,days:7},
          stock:{items:128,qty:160,value:'322000'},
          low:[{code:'HW-00031',brand:'华为',model:'Mate60 Pro',qty:2,shelf:'A1-08'},{code:'IP-00005',brand:'iPhone',model:'15 保护壳',qty:1,shelf:'B2-01'}],
          low_count:11,thr:3,unpaid:{total:4300},
          top:[{model:'华为 Mate60 Pro',profit:3240},{model:'小米 Redmi K70',profit:2260},{model:'OPPO Find X7',profit:1590},{model:'荣耀 Magic6',profit:1050}]});
        else if(p.indexOf('/m/api/customers')===0) d=Promise.resolve({customers:[{name:'李女士',amount:12890,debt:2900,count:6},{name:'王老板',amount:30210,debt:1400,count:9},{name:'张先生',amount:5499,debt:0,count:1}]});
        else if(p.indexOf('/m/api/wf?q=stages')===0) d=Promise.resolve({stages:['维修','组装','质检','入库','完成'],kinds:[],stations:[{name:'质检',stage:2,owner:'张伟'}],counts:[1,2,2,1],done:3,cancelled:0,last:4});
        else if(p.indexOf('/m/api/wf?q=list')===0) d=Promise.resolve({rows:[
          {no:'WF-00021',title:'小米 K70 主板维修',stage:2,stage_name:'质检',urgent:1,mine:1,handler:'李强',days:1,status:'active',station:''},
          {no:'WF-00020',title:'华为充电口更换',stage:1,stage_name:'组装',urgent:0,mine:0,handler:'赵敏',days:2,status:'active',station:'维修站'},
          {no:'WF-00019',title:'OPPO 屏幕总成',stage:3,stage_name:'入库',urgent:0,mine:1,handler:'张伟',days:1,status:'active',station:''}]});
        return d.then(function(x){x.ok=true;return x;});
      };
      refreshHead(); renderShare(); renderSync();
    }
    var t=q.get('tab'); if(t) tab2(t);
    var sub=q.get('sub');
    if(sub==='add') showSub('pAdd');
    if(sub==='sell'){ $('sCode').value='MI-00012'; showSub('pSell'); renderSellSum(); }
    if(q.get('panel')==='1'){ openItemPanel(DB.items[0]); }
    if(q.get('dark')==='1'){ document.body.classList.add('dark'); }
  },400);
});
</script>
""" % json.dumps(SEED, ensure_ascii=False)

s = io.open(HTML, encoding="utf-8").read()
s = s.replace("</body>", EXTRA + "</body>")
io.open(OUT, "w", encoding="utf-8", newline="\n").write(s)
print("preview ->", OUT)
