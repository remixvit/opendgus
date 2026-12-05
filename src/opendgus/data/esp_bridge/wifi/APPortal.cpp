#include <cJSON.h>
#include <cstdlib>
#include "APPortal.h"

static const char PORTAL_HTML[] PROGMEM = R"rawhtml(
<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>mpcb-iot — WiFi Setup</title>
<style>
  *{box-sizing:border-box;margin:0;padding:0}
  body{font-family:sans-serif;background:#1a1a2e;color:#eee;min-height:100vh;display:flex;align-items:center;justify-content:center}
  .card{background:#16213e;border-radius:16px;padding:32px;width:100%;max-width:400px;box-shadow:0 8px 32px rgba(0,0,0,.4)}
  h1{font-size:1.4rem;margin-bottom:8px;color:#e94560}
  p.sub{font-size:.85rem;color:#888;margin-bottom:24px}
  label{display:block;font-size:.85rem;color:#aaa;margin-bottom:4px;margin-top:16px}
  input,select{width:100%;padding:10px 14px;border-radius:8px;border:1px solid #333;background:#0f3460;color:#eee;font-size:1rem}
  [hidden]{display:none!important}
  button{width:100%;padding:12px;border:none;border-radius:8px;font-size:1rem;cursor:pointer;transition:opacity .2s}
  button:hover{opacity:.85}
  button:disabled{opacity:.4;cursor:default}
  .primary{margin-top:24px;background:#e94560;color:#fff}
  .danger{margin-top:8px;background:#7b2feb;color:#fff}
  #status{margin-top:16px;text-align:center;font-size:.9rem;min-height:1.2em}
  #sta-info{display:none;margin-top:16px;padding:12px;background:#0f3460;border-radius:8px;text-align:center}
  #sta-info .ip{font-size:1.3rem;font-weight:700;color:#4caf50;margin:8px 0}
  .ok{color:#4caf50}.err{color:#e94560}.spin{color:#aaa}
  #hint{font-size:.75rem;color:#666;margin-top:4px}
</style>
</head>
<body>
<div class="card">
  <h1>&#x1F4F6; mpcb-iot Setup</h1>
  <p class="sub">Выберите WiFi сеть или введите вручную</p>

  <div id="step1">
    <label for="netlist">Сеть Wi-Fi</label>
    <select id="netlist" disabled>
      <option value="">Поиск сетей…</option>
    </select>
    <div id="manual-ssid" hidden>
      <label for="ssid">Название сети (SSID)</label>
      <input type="text" id="ssid" placeholder="Введите название сети" autocomplete="off">
    </div>

    <label>Пароль</label>
    <input type="password" id="pass" placeholder="Пароль WiFi">

    <button id="btn" class="primary" onclick="connect()">Подключить</button>
    <div id="status"></div>
  </div>

  <div id="sta-info">
    <span class="ok">&#x2713; Подключено!</span>
    <div class="ip" id="sta-ip"></div>
    <div style="font-size:.85rem;color:#888">Устройство доступно по этому IP</div>
    <button class="danger" onclick="closeAP()">Закрыть точку доступа</button>
  </div>
</div>
<script>
var pollTimer=null, networks=[];
var list=document.getElementById('netlist');
var manual=document.getElementById('manual-ssid');
var ssidInput=document.getElementById('ssid');
list.addEventListener('change',function(){
  manual.hidden=list.value!=='manual';
  if(!manual.hidden) ssidInput.focus();
});
function addOption(value,text){
  var option=document.createElement('option');
  option.value=value;
  option.textContent=text;
  list.appendChild(option);
}
function renderNetworks(nets){
  var seen=Object.create(null);
  networks=[];
  list.textContent='';
  nets.forEach(function(n){
    if(!n || typeof n.ssid!=='string' || !n.ssid || seen[n.ssid])return;
    seen[n.ssid]=true;
    networks.push(n);
  });
  addOption('',networks.length ? 'Выберите сеть ('+networks.length+')' : 'Сети не найдены');
  networks.forEach(function(n,i){addOption(String(i),n.ssid+' ('+n.rssi+' dBm)');});
  addOption('manual','Ввести название вручную');
  list.value=networks.length ? '' : 'manual';
  manual.hidden=list.value!=='manual';
  list.disabled=false;
}
function loadNetworks(){
  fetch('/scan').then(function(r){return r.json();}).then(function(nets){
    renderNetworks(Array.isArray(nets) ? nets : []);
  }).catch(function(){renderNetworks([]);});
}
function connect(){
  var selection=list.value;
  var ssid=selection==='manual' ? ssidInput.value :
    (selection!=='' && networks[Number(selection)] ? networks[Number(selection)].ssid : '');
  var pass=document.getElementById('pass').value;
  if(!ssid){
    document.getElementById('status').textContent='Выберите сеть или введите её название';
    return;
  }
  document.getElementById('btn').disabled=true;
  document.getElementById('status').innerHTML='<span class="spin">Подключаемся...</span>';
  fetch('/connect',{method:'POST',headers:{'Content-Type':'application/x-www-form-urlencoded'},
    body:'ssid='+encodeURIComponent(ssid)+'&pass='+encodeURIComponent(pass)})
  .then(function(r){return r.json();}).then(function(d){
    if(d.ok){
      document.getElementById('status').innerHTML='<span class="spin">Ожидаем подключения к WiFi...</span>';
      startPolling();
    } else {
      document.getElementById('status').innerHTML='<span class="err">&#x2717; Ошибка подключения</span>';
      document.getElementById('btn').disabled=false;
    }
  }).catch(function(){document.getElementById('btn').disabled=false;});
}
function startPolling(){
  if(pollTimer)clearInterval(pollTimer);
  pollTimer=setInterval(function(){
    fetch('/status').then(function(r){return r.json();}).then(function(d){
      if(d.connected){
        clearInterval(pollTimer);
        document.getElementById('step1').style.display='none';
        document.getElementById('sta-info').style.display='block';
        document.getElementById('sta-ip').textContent=d.ip;
      }
      if(d.failed){
        clearInterval(pollTimer);
        document.getElementById('status').innerHTML='<span class="err">&#x2717; Неверный пароль или сеть недоступна</span>';
        document.getElementById('btn').disabled=false;
      }
    });
  },1500);
}
function closeAP(){
  fetch('/close-ap',{method:'POST'}).then(function(r){return r.json();}).then(function(d){
    if(d.ok){
      document.getElementById('sta-info').innerHTML='<span class="ok">Точка доступа закрыта. Устройство в сети.</span>';
    }
  });
}
window.onload=loadNetworks;
</script>
</body>
</html>
)rawhtml";

APPortal::APPortal(const String& apName) : _apName(apName) {}

bool APPortal::begin() {
    _staConnecting = _staConnected = _staFailed = false;
    _staIP = _pendingSsid = _pendingPassword = "";
    WiFi.mode(WIFI_STA);
    delay(200);
    int n = WiFi.scanNetworks();
    cJSON *array = cJSON_CreateArray();
    for (int i = 0; array && i < n && i < 32; i++) {
        cJSON *item = cJSON_CreateObject();
        if (!item) break;
        cJSON_AddStringToObject(item, "ssid", WiFi.SSID(i).c_str());
        cJSON_AddNumberToObject(item, "rssi", WiFi.RSSI(i));
        cJSON_AddBoolToObject(item, "enc", WiFi.encryptionType(i) != WIFI_AUTH_OPEN);
        cJSON_AddItemToArray(array, item);
    }
    char *json = array ? cJSON_PrintUnformatted(array) : nullptr;
    _cachedScan = json ? json : "[]";
    cJSON_free(json);
    cJSON_Delete(array);
    WiFi.scanDelete();

    WiFi.mode(WIFI_AP);
    if (!WiFi.softAP(_apName.c_str(), nullptr, 1, false, 1)) return false;
    _dns.start(53, "*", WiFi.softAPIP());
    if (!_routes) {
        _server.on("/", [this](){ if (_fromAP()) _handleRoot(); });
        _server.on("/scan", [this](){ if (_fromAP()) _handleScan(); });
        _server.on("/connect", HTTP_POST, [this](){ if (_fromAP()) _handleConnect(); });
        _server.on("/status", [this](){ if (_fromAP()) _handleStatus(); });
        _server.on("/close-ap", HTTP_POST, [this](){ if (_fromAP()) _handleCloseAP(); });
        _server.onNotFound([this](){ if (_fromAP()) _handleNotFound(); });
        _routes = true;
    }
    _server.begin();
    return true;
}

bool APPortal::_fromAP() {
    if (_server.client().localIP() == WiFi.softAPIP()) {
        _server.sendHeader("Cache-Control", "no-store");
        return true;
    }
    _server.send(404, "text/plain", "Not found");
    return false;
}

void APPortal::loop() {
    _dns.processNextRequest();
    _server.handleClient();
    if (_staConnecting && _sta.isConnected() && WiFi.localIP() != IPAddress()) {
        _staConnecting = false;
        _staConnected = true;
        _staIP = _sta.ip();
        if (_onConnect) _onConnect(_pendingSsid, _pendingPassword);
        _pendingPassword = "";
    } else if (_staConnecting && millis() - _attemptAt > 20000) {
        _staConnecting = false;
        _staFailed = true;
        _pendingPassword = "";
        WiFi.disconnect(false, false);
    }
}

void APPortal::stop() {
    _server.stop();
    _dns.stop();
    WiFi.softAPdisconnect(true);
}

void APPortal::_handleRoot() {
    _server.send_P(200, "text/html", PORTAL_HTML);
}

void APPortal::_handleScan() {
    _server.send(200, "application/json", _cachedScan);
}

void APPortal::_handleConnect() {
    String ssid = _server.arg("ssid");
    String password = _server.arg("pass");
    if (_staConnecting || _staConnected || ssid.isEmpty() || ssid.length() > 32 ||
        password.length() > 64 || strlen(ssid.c_str()) != ssid.length() ||
        strlen(password.c_str()) != password.length()) {
        _server.send(400, "application/json", "{\"ok\":false}");
        return;
    }
    _pendingSsid = ssid;
    _pendingPassword = password;
    _staFailed = false;
    _staConnecting = true;
    _attemptAt = millis();
    _sta.beginSTA(ssid, password);
    _server.send(200, "application/json", "{\"ok\":true}");
}

void APPortal::_handleStatus() {
    String json = "{\"connected\":";
    json += _staConnected ? "true" : "false";
    if (_staConnected) json += ",\"ip\":\"" + _staIP + "\"";
    if (_staFailed) json += ",\"failed\":true";
    if (_staConnecting) json += ",\"connecting\":true";
    json += "}";
    _server.send(200, "application/json", json);
}

void APPortal::_handleCloseAP() {
    if (!_staConnected) {
        _server.send(409, "application/json", "{\"ok\":false}");
        return;
    }
    _server.send(200, "application/json", "{\"ok\":true}");
    if (_onClose) _onClose();
}

void APPortal::_handleNotFound() {
    _server.sendHeader("Location", "http://192.168.4.1/", true);
    _server.send(302, "text/plain", "");
}
