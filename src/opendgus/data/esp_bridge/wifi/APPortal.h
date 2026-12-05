#pragma once
#include <Arduino.h>
#include <WiFi.h>
#include <WebServer.h>
#include <DNSServer.h>
#include <functional>
#include "WiFiConnect.h"

class APPortal {
public:
    using ConnectCallback = std::function<void(const String& ssid, const String& password)>;
    using CloseCallback   = std::function<void()>;

    APPortal(const String& apName);

    bool begin();
    void setName(const String& name) { _apName = name; }
    void loop();
    void stop();
    bool connecting() const { return _staConnecting; }

    void onConnect(ConnectCallback cb) { _onConnect = cb; }
    void onClose(CloseCallback cb)     { _onClose = cb; }

    bool isStaConnected() const { return _staConnected; }
    String staIP()        const { return _staIP; }

private:
    void _handleRoot();
    void _handleScan();
    void _handleConnect();
    void _handleStatus();
    void _handleCloseAP();
    void _handleNotFound();

    String _apName;
    WebServer _server{80};
    DNSServer _dns;
    WiFiConnect _sta;

    ConnectCallback _onConnect;
    CloseCallback   _onClose;

    bool   _staConnecting = false;
    bool   _staConnected  = false;
    String _staIP;
    bool _fromAP();
    bool _routes = false, _staFailed = false;
    uint32_t _attemptAt = 0;
    String _pendingSsid, _pendingPassword;
    String _cachedScan = "[]";
};
