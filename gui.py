"""Local browser GUI for the Blender rescue dataset generator."""

import base64
import argparse
import errno
import json
import os
import re
import subprocess
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse


ROOT = Path(__file__).resolve().parent
PROJECTS_ROOT = ROOT / "projects"
DEFAULT_OUTPUT = PROJECTS_ROOT
GUI_PORT = int(os.environ.get("GC_RESCUE_PORT", "8765"))
state_lock = threading.Lock()
job = {"process": None, "log": "", "command": "", "finished": False, "auto_export": None, "config_file": None}


PAGE = r"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>GC-Rescue27-DataRender</title><style>
:root{color-scheme:light;--bg:#f3f5f7;--panel:#fff;--line:#dce2e8;--muted:#687482;--accent:#165dca;--text:#182330;--soft:#f7f9fb}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font:14px/1.55 "DM Sans","Noto Sans CJK SC",sans-serif}
main{max-width:1160px;margin:34px auto;padding:0 28px}.top{display:flex;align-items:center;justify-content:space-between;margin-bottom:24px;padding-bottom:20px;border-bottom:1px solid var(--line)}h1{font-size:27px;letter-spacing:-.035em;margin:0;font-weight:650}.engine{color:var(--muted);font-size:13px}
.layout{display:grid;grid-template-columns:minmax(0,1.65fr) minmax(0,.8fr);gap:18px;align-items:start}.card{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:22px;box-shadow:0 2px 8px #24364a08}.fields{display:grid;grid-template-columns:1fr 1fr;gap:16px 18px}.field label{display:block;color:#354252;font-size:12px;font-weight:600;margin-bottom:6px}.field input,.field select{width:100%;background:#fff;color:var(--text);border:1px solid #cbd4de;border-radius:7px;padding:10px 11px;font:13px "DM Sans","Noto Sans CJK SC",sans-serif;min-height:40px}.field input:focus,.field select:focus{outline:3px solid #165dca24;border-color:var(--accent)}.check{display:flex;gap:10px;align-items:center;margin-top:13px;color:#354252;font-size:13px}.check input{accent-color:var(--accent);width:16px;height:16px}.actions{display:flex;gap:10px;align-items:center;flex-wrap:wrap}.button{border:1px solid transparent;border-radius:7px;padding:10px 15px;font-weight:650;font-size:13px;cursor:pointer;transition:background .15s,border-color .15s}.primary{background:var(--accent);color:white}.primary:hover{background:#104da9}.secondary{background:white;border-color:var(--line);color:#354252}.secondary:hover{background:var(--soft)}button:disabled{opacity:.45;cursor:default}.status{color:var(--muted);font-size:12px;margin-left:auto}.log{height:230px;overflow:auto;background:#111a24;border:1px solid #263748;border-radius:8px;padding:14px;white-space:pre-wrap;overflow-wrap:anywhere;color:#d5e2ef;font:12px/1.6 "IBM Plex Mono",monospace}.hint{color:var(--muted);font-size:12px;margin:10px 0 0}.error{color:#b42318}.section-title{font-size:15px;font-weight:650;margin:0 0 15px}.section-note{color:var(--muted);font-size:12px;margin:-9px 0 17px}.divider{height:1px;background:var(--line);margin:21px 0}.side-stack{display:grid;gap:18px}.project-path{color:#344456;font:12px/1.5 "IBM Plex Mono",monospace;overflow-wrap:anywhere;margin:12px 0 0}.preview-frame{aspect-ratio:4/3;overflow:hidden;border-radius:8px;background:#edf1f5;border:1px solid var(--line);position:relative}.preview-canvas{width:100%;height:100%;display:block}.preview-canvas[hidden],.preview-state[hidden]{display:none}.preview-state{position:absolute;inset:0;display:grid;place-items:center;padding:22px;text-align:center;color:var(--muted);font-size:13px}@media(max-width:760px){main{margin:20px auto;padding:0 15px}.layout,.fields{grid-template-columns:1fr}.top{align-items:flex-start;gap:12px}.engine{max-width:150px;text-align:right}}
.color-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px 18px}.color-item>label{display:block;color:#354252;font-size:12px;font-weight:600;margin-bottom:6px}.color-control{display:grid;grid-template-columns:44px minmax(0,1fr);gap:8px}.color-control input[type=color]{width:44px;height:40px;padding:3px;cursor:pointer}.color-control input[type=text]{font:13px "IBM Plex Mono",monospace;text-transform:uppercase}.color-control input[type=text].invalid{border-color:#b42318;outline-color:#b4231824}@media(max-width:760px){.color-grid{grid-template-columns:1fr}}
.sampling-settings{margin-top:18px;border:1px solid var(--line);border-radius:8px;padding:12px 14px}.sampling-settings summary{cursor:pointer;color:#354252;font-weight:650}.sampling-settings .fields{margin-top:14px}.scenario-grid{display:grid;grid-template-columns:1fr 1fr;gap:4px 14px}.scenario-grid .check{margin-top:6px}.sampling-settings .hint{margin-top:6px}
</style></head><body><main>
<header class="top"><h1>GC-Rescue27-DataRender</h1><div class="engine">GC2093 · YOLOv5</div></header>
<section class="layout"><div class="card"><h2 class="section-title">生成设置</h2><p class="section-note">每次运行会创建独立项目目录，保存图片、标注和本次参数。</p><div class="fields">
<div class="field"><label for="blender">Blender 可执行文件</label><input id="blender" value="blender"></div>
<div class="field"><label for="samples">生成图片数量</label><input id="samples" type="number" min="1" value="200"></div>
<div class="field"><label for="seed">随机种子</label><input id="seed" type="number" value="27"></div>
<div class="field"><label for="coreCloseupPercent">各类目标近景比例（%）</label><input id="coreCloseupPercent" type="number" min="0" max="100" value="40"></div>
<div class="field"><label for="targetFreePercent">无目标背景比例（%）</label><input id="targetFreePercent" type="number" min="0" max="100" value="10"></div>
<div class="field"><label for="fov">水平视场角（度）</label><input id="fov" type="number" min="20" max="140" value="70"></div>
<div class="field"><label for="spp">渲染采样数</label><input id="spp" type="number" min="1" value="64"></div>
<div class="field" style="grid-column:1/-1"><label for="projectName">项目名称</label><input id="projectName" value="rescue-run-01" maxlength="80"></div>
</div>
<p class="hint">核心目标近景会让相机靠近真实尺寸的核心目标。无目标背景图用于减少场地线条和阴影误报，开启安全区识别时仍会标注安全区。</p>
<details class="sampling-settings"><summary>类别覆盖与易混淆场景</summary><div class="fields">
<div class="field"><label for="ordinaryCoverage">普通物资画面覆盖目标（%）</label><input id="ordinaryCoverage" type="number" min="0" max="100" value="55"></div>
<div class="field"><label for="coreCoverage">核心目标画面覆盖目标（%）</label><input id="coreCoverage" type="number" min="0" max="100" value="55"></div>
<div class="field"><label for="casualtyCoverage">伤员目标画面覆盖目标（%）</label><input id="casualtyCoverage" type="number" min="0" max="100" value="55"></div>
<div class="field"><label for="hazardCoverage">危险目标画面覆盖目标（%）</label><input id="hazardCoverage" type="number" min="0" max="100" value="70"></div>
<div class="field"><label for="hardCasePercent">易混淆场景占比（%）</label><input id="hardCasePercent" type="number" min="0" max="60" value="25"></div>
<div class="field"><label for="colorNoisePercent">同类颜色扰动（%）</label><input id="colorNoisePercent" type="number" min="0" max="20" step="1" value="6"></div>
<div class="field" style="grid-column:1/-1"><label>专门场景</label><div class="scenario-grid">
<label class="check"><input id="caseCasualtyRed" type="checkbox" checked>橘色伤员放入红安全区</label>
<label class="check"><input id="caseHazardBlue" type="checkbox" checked>浅蓝危险目标放入蓝安全区</label>
<label class="check"><input id="caseHazardGreen" type="checkbox" checked>浅蓝危险目标靠近绿色物资</label>
<label class="check"><input id="caseCoreDark" type="checkbox">黑色核心目标处于较暗光照</label>
<label class="check"><input id="caseOrdinaryCasualty" type="checkbox" checked>绿色物资与橘色目标成对出现</label>
<label class="check"><input id="caseOrdinaryHazard" type="checkbox" checked>绿色物资与浅蓝目标成对出现</label>
<label class="check"><input id="caseCasualtyHazard" type="checkbox" checked>橘色目标与浅蓝目标成对出现</label>
<label class="check"><input id="caseCoreOrdinary" type="checkbox" checked>黑色核心目标与绿色物资成对出现</label>
</div></div>
</div><p class="hint">覆盖目标按含目标图片数估算。生成器会优先把尚未达目标覆盖率的类别放到视野中心附近，近景比例会按四类分别补齐。颜色扰动只在各类别基准色附近浮动，不跨越其他类别的典型颜色。结束后查看 sampling_report.json 核对类别组合、尺度分布和实际覆盖率。</p></details>
<div class="divider"></div><h2 class="section-title">相机、渲染与导出</h2><div class="fields">
<div class="field"><label for="renderer">渲染器</label><select id="renderer"><option value="EEVEE">EEVEE（较快）</option><option value="CYCLES">Cycles（CPU）</option></select></div>
<div class="field"><label for="imageFormat">图片格式</label><select id="imageFormat"><option value="JPEG">JPEG</option><option value="PNG">PNG</option></select></div>
<div class="field"><label for="resolutionPreset">分辨率预设</label><select id="resolutionPreset"><option value="640x480">GC2093 常用 640 × 480</option><option value="1280x720">HD 1280 × 720</option><option value="1280x960">4:3 1280 × 960</option><option value="1920x1080">Full HD 1920 × 1080</option><option value="custom">自定义</option></select></div>
<div class="field"><label for="width">宽度（像素）</label><input id="width" type="number" min="64" max="8192" value="640"></div>
<div class="field"><label for="height">高度（像素）</label><input id="height" type="number" min="64" max="8192" value="480"></div>
<div class="field"><label for="cameraHeight">相机估计高度（米）</label><input id="cameraHeight" type="number" min="0.25" step="0.05" value="0.75"></div>
<div class="field"><label for="heightSpread">高度变化比例</label><input id="heightSpread" type="number" min="0.05" max="1.5" step="0.05" value="0.35"></div>
<div class="field"><label for="lightStrength">光照强度比例</label><input id="lightStrength" type="number" min="0.1" max="1.5" step="0.05" value="0.8"></div>
<div class="field"><label for="lightVariation">光照变化幅度（%）</label><input id="lightVariation" type="number" min="0" max="60" step="5" value="20"></div>
<div class="field"><label for="exposure">曝光补偿（EV）</label><input id="exposure" type="number" min="-3" max="2" step="0.1" value="-0.25"></div>
<div class="field"><label for="exportFormat">数据集导出格式</label><select id="exportFormat"><option value="yolo">YOLOv5 数据集目录</option><option value="kendryte">勘智平台 Pascal VOC ZIP</option></select></div>
<div class="field" style="grid-column:1/-1"><label for="classNames">目标类别名称（按顺序，用英文逗号分隔）</label><input id="classNames" value="ordinary_supply, core_supply, casualty, hazard"></div>
<div class="field" style="grid-column:1/-1"><label>目标和安全区颜色</label><div class="color-grid">
<div class="color-item"><label for="ordinaryColorHex">普通物资</label><div class="color-control"><input id="ordinaryColorPicker" type="color" value="#06924D" aria-label="选择普通物资颜色"><input id="ordinaryColorHex" type="text" value="#06924D" maxlength="7" spellcheck="false" aria-label="普通物资 HEX 颜色"></div></div>
<div class="color-item"><label for="coreColorHex">核心物资</label><div class="color-control"><input id="coreColorPicker" type="color" value="#080A0D" aria-label="选择核心物资颜色"><input id="coreColorHex" type="text" value="#080A0D" maxlength="7" spellcheck="false" aria-label="核心物资 HEX 颜色"></div></div>
<div class="color-item"><label for="casualtyColorHex">伤员目标</label><div class="color-control"><input id="casualtyColorPicker" type="color" value="#F34700" aria-label="选择伤员目标颜色"><input id="casualtyColorHex" type="text" value="#F34700" maxlength="7" spellcheck="false" aria-label="伤员目标 HEX 颜色"></div></div>
<div class="color-item"><label for="hazardColorHex">危险目标</label><div class="color-control"><input id="hazardColorPicker" type="color" value="#5EBDDB" aria-label="选择危险目标颜色"><input id="hazardColorHex" type="text" value="#5EBDDB" maxlength="7" spellcheck="false" aria-label="危险目标 HEX 颜色"></div></div>
<div class="color-item"><label for="redSafetyColor">红色安全区</label><div class="color-control"><input id="redSafetyColorPicker" type="color" value="#A72B47" aria-label="选择红色安全区颜色"><input id="redSafetyColor" type="text" value="#A72B47" maxlength="7" spellcheck="false" aria-label="红色安全区 HEX 颜色"></div></div>
<div class="color-item"><label for="blueSafetyColor">蓝色安全区</label><div class="color-control"><input id="blueSafetyColorPicker" type="color" value="#1F75B7" aria-label="选择蓝色安全区颜色"><input id="blueSafetyColor" type="text" value="#1F75B7" maxlength="7" spellcheck="false" aria-label="蓝色安全区 HEX 颜色"></div></div>
</div></div>
<div class="field safety-name"><label for="redSafetyName">红色安全区类别</label><input id="redSafetyName" value="red_safety_zone"></div><div class="field safety-name"><label for="blueSafetyName">蓝色安全区类别</label><input id="blueSafetyName" value="blue_safety_zone"></div>
</div>
<label class="check"><input id="includeSafety" type="checkbox">把安全区作为额外检测类别（安全区内目标仍单独标注）</label>
<label class="check"><input id="reuse" type="checkbox">使用现有 rescue_arena.blend 场景</label>
<div class="divider"></div><div class="actions"><button class="button primary" id="start">开始生成</button><button class="button secondary" id="stop" disabled>停止任务</button><span class="status" id="status">空闲</span></div><p class="project-path" id="projectPath"></p><p class="hint error" id="error"></p></div>
<aside class="side-stack"><div class="card"><h2 class="section-title">单张测试与标注预览</h2><p class="section-note">用当前参数渲染一张图，并叠加 YOLO 标注框。</p><div class="preview-frame"><div class="preview-state" id="previewState">点击“测试渲染”预览场景和标签框</div><canvas class="preview-canvas" id="previewCanvas" width="640" height="480" hidden></canvas></div><div class="actions" style="margin-top:14px"><button class="button secondary" id="testRender">测试渲染</button><span class="status" id="previewStatus"></span></div><p class="hint error" id="previewError"></p></div><div class="card"><h2 class="section-title">平台导出</h2><p class="section-note">将已有 YOLOv5 数据集转为勘智 Pascal VOC ZIP。</p><div class="fields"><div class="field" style="grid-column:1/-1"><label for="packageSource">YOLOv5 数据集目录</label><input id="packageSource" value="__OUTPUT__"></div><div class="field" style="grid-column:1/-1"><label for="packageOutput">ZIP 保存位置</label><input id="packageOutput" value="__ARCHIVE__"></div></div><div class="actions" style="margin-top:14px"><button class="button secondary" id="package">转换并导出 ZIP</button></div><p class="hint">默认文件名为“项目名__dataset.zip”，ZIP 根目录包含 images、xml 和 labels.txt。</p></div><div class="card"><h2 class="section-title">任务日志</h2><div class="log" id="log">等待启动 Blender…</div></div></aside></section></main>
<script>
const $=id=>document.getElementById(id);let poller;
let lastOutput='';let packageOutputEdited=false;function updatePackageFilename(){if(!packageOutputEdited){const name=$('projectName').value.trim()||'dataset';$('packageOutput').value=`__PROJECTS__/`+name+`__dataset.zip`;}}async function refresh(){try{const r=await fetch('/api/status');const s=await r.json();$('log').textContent=s.log||'等待启动 Blender…';$('log').scrollTop=$('log').scrollHeight;$('status').textContent=s.running?'运行中':(s.finished?'已完成':'空闲');$('start').disabled=s.running;$('stop').disabled=!s.running;if(s.output){$('projectPath').textContent='项目目录：'+s.output;if(s.output!==lastOutput){$('packageSource').value=s.output;lastOutput=s.output;}}}catch(e){$('error').textContent='无法连接到本地生成服务';}}
function renderSettings(){const targetColorIds=['ordinaryColorHex','coreColorHex','casualtyColorHex','hazardColorHex'];return {projectName:$('projectName').value,blender:$('blender').value,samples:$('samples').value,seed:$('seed').value,coreCloseupPercent:$('coreCloseupPercent').value,targetFreePercent:$('targetFreePercent').value,coveragePercent:['ordinaryCoverage','coreCoverage','casualtyCoverage','hazardCoverage'].map(id=>$(id).value),hardCasePercent:$('hardCasePercent').value,colorNoisePercent:$('colorNoisePercent').value,hardCaseScenarios:[['caseCasualtyRed','casualty_red_zone'],['caseHazardBlue','hazard_blue_zone'],['caseHazardGreen','hazard_near_ordinary'],['caseCoreDark','core_low_light'],['caseOrdinaryCasualty','ordinary_casualty_pair'],['caseOrdinaryHazard','ordinary_hazard_pair'],['caseCasualtyHazard','casualty_hazard_pair'],['caseCoreOrdinary','core_ordinary_pair']].filter(([id])=>$(id).checked).map(([,scenario])=>scenario),fov:$('fov').value,spp:$('spp').value,reuse:$('reuse').checked,renderer:$('renderer').value,imageFormat:$('imageFormat').value,width:$('width').value,height:$('height').value,cameraHeight:$('cameraHeight').value,heightSpread:$('heightSpread').value,lightStrength:$('lightStrength').value,lightVariation:$('lightVariation').value,exposure:$('exposure').value,exportFormat:$('exportFormat').value,classNames:$('classNames').value,targetColors:targetColorIds.map(id=>$(id).value).join(', '),redSafetyColor:$('redSafetyColor').value,blueSafetyColor:$('blueSafetyColor').value,redSafetyName:$('redSafetyName').value,blueSafetyName:$('blueSafetyName').value,includeSafety:$('includeSafety').checked};}
function bindColorPicker(hexId,pickerId){const hex=$(hexId),picker=$(pickerId);picker.addEventListener('input',()=>{hex.value=picker.value.toUpperCase();hex.classList.remove('invalid');});hex.addEventListener('input',()=>{const valid=/^#[0-9a-fA-F]{6}$/.test(hex.value);hex.classList.toggle('invalid',!valid);if(valid)picker.value=hex.value;});}
[['ordinaryColorHex','ordinaryColorPicker'],['coreColorHex','coreColorPicker'],['casualtyColorHex','casualtyColorPicker'],['hazardColorHex','hazardColorPicker'],['redSafetyColor','redSafetyColorPicker'],['blueSafetyColor','blueSafetyColorPicker']].forEach(([hexId,pickerId])=>bindColorPicker(hexId,pickerId));
function drawPreview(result){const canvas=$('previewCanvas'),ctx=canvas.getContext('2d'),image=new Image();canvas.width=result.width;canvas.height=result.height;image.onload=()=>{ctx.drawImage(image,0,0,canvas.width,canvas.height);const lineWidth=Math.max(2,canvas.width/320);ctx.lineWidth=lineWidth;ctx.font=`${Math.max(12,canvas.width/48)}px sans-serif`;for(const box of result.boxes){const x=(box.x-box.w/2)*canvas.width,y=(box.y-box.h/2)*canvas.height,w=box.w*canvas.width,h=box.h*canvas.height,color=`hsl(${(box.id*71+15)%360} 82% 48%)`;ctx.strokeStyle=color;ctx.fillStyle=color;ctx.strokeRect(x,y,w,h);const label=result.names[box.id]||String(box.id);const labelWidth=ctx.measureText(label).width+10,labelHeight=Math.max(20,canvas.width/32);ctx.fillRect(x,y-labelHeight,labelWidth,labelHeight);ctx.fillStyle='#fff';ctx.fillText(label,x+5,y-5);}$('previewState').hidden=true;canvas.hidden=false;};image.src=`data:${result.mime};base64,${result.image}`;}
$('start').onclick=async()=>{ $('error').textContent='';$('start').disabled=true;try{const r=await fetch('/api/start',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(renderSettings())});const result=await r.json();if(!r.ok)$('error').textContent=result.error;await refresh();}catch(e){$('error').textContent='无法连接到本地生成服务';$('start').disabled=false;}};
$('testRender').onclick=async()=>{$('previewError').textContent='';$('previewStatus').textContent='渲染中…';$('testRender').disabled=true;try{const r=await fetch('/api/test-render',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(renderSettings())});const result=await r.json();if(!r.ok)throw new Error(result.error);drawPreview(result);$('previewStatus').textContent=`${result.boxes.length} 个标注框`;}catch(e){$('previewError').textContent=e.message||'测试渲染失败';$('previewStatus').textContent='';}finally{$('testRender').disabled=false;}};
$('package').onclick=async()=>{ $('error').textContent='';const payload={source:$('packageSource').value,output:$('packageOutput').value};const r=await fetch('/api/export',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});const result=await r.json();if(!r.ok)$('error').textContent=result.error;await refresh();};
$('projectName').addEventListener('input',updatePackageFilename);$('packageOutput').addEventListener('input',()=>{packageOutputEdited=true;});
$('resolutionPreset').onchange=()=>{const [width,height]=$('resolutionPreset').value.split('x');if(width&&height){$('width').value=width;$('height').value=height;}};['width','height'].forEach(id=>$(id).oninput=()=>$('resolutionPreset').value='custom');$('includeSafety').onchange=()=>document.querySelectorAll('.safety-name').forEach(field=>field.hidden=!$('includeSafety').checked);$('includeSafety').onchange();$('stop').onclick=async()=>{await fetch('/api/stop',{method:'POST'});await refresh();};poller=setInterval(refresh,900);refresh();
</script></body></html>""".replace("__OUTPUT__", str(DEFAULT_OUTPUT)).replace("__ARCHIVE__", str(PROJECTS_ROOT / "rescue-run-01__dataset.zip")).replace("__PROJECTS__", str(PROJECTS_ROOT))


def parse_render_settings(form):
    project_name = form["projectName"].strip()
    if (not re.fullmatch(r"[\w.-]{1,80}", project_name, re.UNICODE)
            or project_name in {".", ".."} or project_name.startswith(".")):
        raise ValueError("项目名称只能包含中文、字母、数字、点、短横线和下划线，且不能以点开头")

    blender = form["blender"].strip()
    samples = int(form["samples"])
    seed = int(form["seed"])
    core_closeup_percent = float(form["coreCloseupPercent"])
    target_free_percent = float(form["targetFreePercent"])
    coverage_percent = [
        float(value) for value in form.get("coveragePercent", [55, 55, 55, 70])
    ]
    hard_case_percent = float(form.get("hardCasePercent", 25))
    color_noise_percent = float(form.get("colorNoisePercent", 6))
    hard_case_scenarios = list(form.get("hardCaseScenarios", [
        "casualty_red_zone",
        "hazard_blue_zone",
        "hazard_near_ordinary",
        "ordinary_casualty_pair",
        "ordinary_hazard_pair",
        "casualty_hazard_pair",
        "core_ordinary_pair",
    ]))
    fov = float(form["fov"])
    spp = int(form["spp"])
    width = int(form["width"])
    height = int(form["height"])
    camera_height = float(form["cameraHeight"])
    height_spread = float(form["heightSpread"])
    light_strength = float(form["lightStrength"])
    light_variation = float(form.get("lightVariation", 20))
    exposure = float(form["exposure"])
    class_names = [name.strip() for name in form["classNames"].split(",")]
    target_colors = [color.strip() for color in form["targetColors"].split(",")]
    safety_colors = [form["redSafetyColor"].strip(), form["blueSafetyColor"].strip()]
    if (not blender or samples < 1 or spp < 1 or not 0 <= core_closeup_percent <= 100
            or not 0 <= target_free_percent <= 100 or not 20 <= fov <= 140
            or len(coverage_percent) != 4
            or any(not 0 <= percent <= 100 for percent in coverage_percent)
            or not 0 <= hard_case_percent <= 60
            or not 0 <= color_noise_percent <= 20
            or not 64 <= width <= 8192 or not 64 <= height <= 8192
            or camera_height < 0.25 or not 0.05 <= height_spread <= 1.5
            or not 0.1 <= light_strength <= 1.5 or not 0 <= light_variation <= 60
            or not -3 <= exposure <= 2
            or len(class_names) != 4 or any(not name for name in class_names)
            or len(target_colors) != 4
            or any(not re.fullmatch(r"#[0-9a-fA-F]{6}", color) for color in target_colors)
            or len(safety_colors) != 2
            or any(not re.fullmatch(r"#[0-9a-fA-F]{6}", color) for color in safety_colors)):
        raise ValueError("请检查分辨率、类别名称、目标颜色和相机、光照参数")

    image_format = form["imageFormat"].upper()
    renderer = form["renderer"].upper()
    export_format = form["exportFormat"]
    if image_format not in {"JPEG", "PNG"} or renderer not in {"EEVEE", "CYCLES"}:
        raise ValueError("图片格式或渲染器选项无效")
    if export_format not in {"yolo", "kendryte"}:
        raise ValueError("数据集导出格式无效")
    valid_scenarios = {
        "casualty_red_zone",
        "hazard_blue_zone",
        "hazard_near_ordinary",
        "core_low_light",
        "ordinary_casualty_pair",
        "ordinary_hazard_pair",
        "casualty_hazard_pair",
        "core_ordinary_pair",
    }
    if any(scenario not in valid_scenarios for scenario in hard_case_scenarios):
        raise ValueError("易混淆场景选项无效")

    safety_names = [form["redSafetyName"].strip(), form["blueSafetyName"].strip()]
    include_safety = bool(form.get("includeSafety"))
    selected_names = class_names + (safety_names if include_safety else [])
    if include_safety and any(not name for name in safety_names):
        raise ValueError("红色和蓝色安全区类别名称不能为空")
    if len(set(selected_names)) != len(selected_names):
        raise ValueError("类别名称不能重复")

    return {
        "project_name": project_name,
        "blender": blender,
        "samples": samples,
        "seed": seed,
        "fov": fov,
        "spp": spp,
        "reuse": bool(form.get("reuse")),
        "export_format": export_format,
        "config": {
            "renderer": renderer,
            "image_format": image_format,
            "width": width,
            "height": height,
            "camera_height": camera_height,
            "height_spread": height_spread,
            "core_closeup_fraction": core_closeup_percent / 100,
            "target_free_fraction": target_free_percent / 100,
            "class_coverage_fraction": [percent / 100 for percent in coverage_percent],
            "hard_case_fraction": hard_case_percent / 100,
            "hard_case_scenarios": hard_case_scenarios,
            "color_noise_percent": color_noise_percent,
            "light_strength": light_strength,
            "light_variation_percent": light_variation,
            "exposure": exposure,
            "class_names": class_names,
            "target_colors": target_colors,
            "safety_colors": safety_colors,
            "include_safety_class": include_safety,
            "safety_class_names": safety_names,
        },
    }


def build_blender_command(settings, output, preview_only=False):
    config = {
        **settings["config"],
        "samples": 1 if preview_only else settings["samples"],
        "seed": settings["seed"],
        "fov": settings["fov"],
        "samples_per_pixel": settings["spp"],
        "export_format": settings["export_format"],
        "blender_executable": settings["blender"],
        "reuse_scene": settings["reuse"],
        "project_name": settings["project_name"],
    }
    config_file = output / ("preview_config.json" if preview_only else "generation_config.json")
    config_file.write_text(json.dumps(config, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    command = [settings["blender"], "-b"]
    if settings["reuse"]:
        command.append(str(ROOT / "rescue_arena.blend"))
    command.extend([
        "--python", str(ROOT / "rescue_synth.py"), "--", "--samples",
        str(1 if preview_only else settings["samples"]), "--seed", str(settings["seed"]),
        "--fov", str(settings["fov"]), "--samples-per-pixel", str(settings["spp"]),
        "--output", str(output), "--config", str(config_file),
    ])
    if settings["reuse"]:
        command.append("--reuse-scene")
    if preview_only:
        command.append("--preview-only")
    return command


def tail_process(process):
    for line in iter(process.stdout.readline, ""):
        with state_lock:
            job["log"] += line
            job["log"] = job["log"][-30000:]
    process.wait()
    auto_export = job.get("auto_export")
    config_file = job.get("config_file")
    if config_file:
        Path(config_file).unlink(missing_ok=True)
    if process.returncode == 0 and auto_export:
        export_command = [sys.executable, str(ROOT / "kendryte_export.py"),
                          "--source", auto_export["source"], "--output", auto_export["output"]]
        with state_lock:
            job["log"] += "\n$ " + " ".join(export_command) + "\n\n"
        export_process = subprocess.Popen(export_command, cwd=ROOT, stdout=subprocess.PIPE,
                                          stderr=subprocess.STDOUT, text=True, bufsize=1)
        with state_lock:
            job["process"] = export_process
        for line in iter(export_process.stdout.readline, ""):
            with state_lock:
                job["log"] += line
                job["log"] = job["log"][-30000:]
        export_process.wait()
        process.returncode = export_process.returncode
    with state_lock:
        job["finished"] = True
        job["log"] += f"\nBlender 退出，状态码 {process.returncode}\n"


class Handler(BaseHTTPRequestHandler):
    def send_json(self, status, payload):
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if urlparse(self.path).path == "/":
            data = PAGE.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        elif urlparse(self.path).path == "/api/status":
            with state_lock:
                process = job["process"]
                self.send_json(200, {"running": process is not None and process.poll() is None,
                    "finished": job["finished"], "log": job["log"],
                                     "output": job.get("output")})
        else:
            self.send_error(404)

    def do_POST(self):
        endpoint = urlparse(self.path).path
        if endpoint == "/api/stop":
            with state_lock:
                process = job["process"]
                if process is not None and process.poll() is None:
                    process.terminate()
            self.send_json(200, {"ok": True})
            return
        if endpoint == "/api/test-render":
            try:
                length = int(self.headers.get("Content-Length", "0"))
                settings = parse_render_settings(json.loads(self.rfile.read(length)))
                with state_lock:
                    process = job["process"]
                    if process is not None and process.poll() is None:
                        self.send_json(409, {"error": "已有任务正在运行"})
                        return
                    preview_output = PROJECTS_ROOT / ".previews" / settings["project_name"]
                    preview_output.mkdir(parents=True, exist_ok=True)
                    command = build_blender_command(settings, preview_output, preview_only=True)
                    environment = os.environ.copy()
                    environment.setdefault("ALSOFT_DRIVERS", "null")
                    process = subprocess.Popen(command, cwd=ROOT, stdout=subprocess.PIPE,
                                               stderr=subprocess.STDOUT, text=True, env=environment)
                    job.update(process=process, log="$ " + " ".join(command) + "\n\n",
                               command=" ".join(command), finished=False,
                               auto_export=None, config_file=None)
                try:
                    process_output, _ = process.communicate(timeout=900)
                except subprocess.TimeoutExpired:
                    process.terminate()
                    process_output, _ = process.communicate()
                    raise TimeoutError("测试渲染超过 15 分钟，已停止")
                with state_lock:
                    job["log"] += process_output[-30000:]
                    job["finished"] = True
                if process.returncode != 0:
                    raise RuntimeError(process_output[-3000:] or "Blender 测试渲染失败")

                image_path = preview_output / ("preview.png" if settings["config"]["image_format"] == "PNG" else "preview.jpg")
                label_path = preview_output / "preview.txt"
                boxes = []
                for line in label_path.read_text(encoding="utf-8").splitlines():
                    values = line.split()
                    if len(values) == 5:
                        boxes.append({"id": int(values[0]), "x": float(values[1]), "y": float(values[2]),
                                      "w": float(values[3]), "h": float(values[4])})
                names = list(settings["config"]["class_names"])
                if settings["config"]["include_safety_class"]:
                    names.extend(settings["config"]["safety_class_names"])
                self.send_json(200, {
                    "image": base64.b64encode(image_path.read_bytes()).decode("ascii"),
                    "mime": "image/png" if image_path.suffix == ".png" else "image/jpeg",
                    "width": settings["config"]["width"],
                    "height": settings["config"]["height"],
                    "boxes": boxes,
                    "names": names,
                })
            except (ValueError, KeyError, json.JSONDecodeError, OSError, RuntimeError, TimeoutError) as error:
                with state_lock:
                    job["finished"] = True
                self.send_json(400, {"error": str(error)})
            return
        if endpoint != "/api/start":
            if endpoint == "/api/export":
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    form = json.loads(self.rfile.read(length))
                    source = Path(form["source"]).expanduser().resolve()
                    output = Path(form["output"]).expanduser().resolve()
                    if not output.is_relative_to(PROJECTS_ROOT.resolve()):
                        raise ValueError(f"ZIP 输出必须位于 projects/ 目录内：{PROJECTS_ROOT}")
                    command = [sys.executable, str(ROOT / "kendryte_export.py"),
                               "--source", str(source), "--output", str(output)]
                    with state_lock:
                        if job["process"] is not None and job["process"].poll() is None:
                            self.send_json(409, {"error": "已有任务正在运行"})
                            return
                        process = subprocess.Popen(command, cwd=ROOT, stdout=subprocess.PIPE,
                                                   stderr=subprocess.STDOUT, text=True, bufsize=1)
                        job.update(process=process, log="$ " + " ".join(command) + "\n\n",
                                   command=" ".join(command), finished=False,
                                   auto_export=None, config_file=None)
                        threading.Thread(target=tail_process, args=(process,), daemon=True).start()
                    self.send_json(200, {"ok": True})
                except (ValueError, KeyError, json.JSONDecodeError, OSError) as error:
                    self.send_json(400, {"error": str(error)})
                return
            self.send_error(404)
            return

        try:
            length = int(self.headers.get("Content-Length", "0"))
            settings = parse_render_settings(json.loads(self.rfile.read(length)))
            output = PROJECTS_ROOT / settings["project_name"]
            with state_lock:
                if job["process"] is not None and job["process"].poll() is None:
                    self.send_json(409, {"error": "已有任务正在运行"})
                    return
                PROJECTS_ROOT.mkdir(parents=True, exist_ok=True)
                if output.exists():
                    self.send_json(409, {"error": f"项目目录已存在：{output}。请换一个项目名称，避免覆盖旧结果。"})
                    return
                output.mkdir()
                command = build_blender_command(settings, output)
                auto_export = None
                if settings["export_format"] == "kendryte":
                    auto_export = {
                        "source": str(output),
                        "output": str(PROJECTS_ROOT / f"{settings['project_name']}__dataset.zip"),
                    }
                environment = os.environ.copy()
                environment.setdefault("ALSOFT_DRIVERS", "null")
                process = subprocess.Popen(command, cwd=ROOT, stdout=subprocess.PIPE,
                                           stderr=subprocess.STDOUT, text=True, bufsize=1,
                                           env=environment)
                job.update(process=process, log="$ " + " ".join(command) + "\n\n",
                           command=" ".join(command), finished=False,
                           auto_export=auto_export,
                           config_file=None, output=str(output))
                threading.Thread(target=tail_process, args=(process,), daemon=True).start()
            self.send_json(200, {"ok": True})
        except (ValueError, KeyError, json.JSONDecodeError, OSError) as error:
            self.send_json(400, {"error": str(error)})

    def log_message(self, _format, *_args):
        pass


def main():
    parser = argparse.ArgumentParser(description="GC-Rescue27-DataRender local GUI")
    parser.add_argument(
        "--port",
        type=int,
        default=GUI_PORT,
        help=f"preferred local HTTP port (default: {GUI_PORT}, or GC_RESCUE_PORT)",
    )
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("--port must be between 1 and 65535")

    server = None
    port = args.port
    last_port = min(65535, args.port + 99)
    for port in range(args.port, last_port + 1):
        try:
            server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
            break
        except OSError as error:
            if error.errno != errno.EADDRINUSE:
                raise
    if server is None:
        raise RuntimeError(f"端口 {args.port} 到 {last_port} 均已被占用")

    url = f"http://127.0.0.1:{port}"
    if port != args.port:
        print(f"端口 {args.port} 已被占用，已切换到空闲端口 {port}")
    print(f"GC-Rescue27-DataRender: {url}")
    print("按 Ctrl+C 关闭 GUI")
    try:
        webbrowser.open(url)
        server.serve_forever()
    except KeyboardInterrupt:
        with state_lock:
            process = job["process"]
            if process is not None and process.poll() is None:
                process.terminate()
        server.server_close()


if __name__ == "__main__":
    main()
