#pragma once
#include <Arduino.h>
#include <WiFi.h>
#include <Preferences.h>
#include <esp_system.h>
#include <lwip/sockets.h>
#include <errno.h>
#include "PhoneAssets.h"

struct PhoneRequest {
  String method, path, token;
  String names[8], values[8];
  uint8_t fields=0;
  String field(const char *name) const {
    for(uint8_t i=0;i<fields;++i) if(names[i]==name) return values[i];
    return String();
  }
};

class PhoneNetwork {
 public:
  using Handler = String (*)(const PhoneRequest &, int &);
  static void randomHex(char *out, size_t bytes) {
    const char hex[]="0123456789abcdef";
    for(size_t i=0;i<bytes;++i) { uint8_t v; esp_fill_random(&v,1); out[i*2]=hex[v>>4];out[i*2+1]=hex[v&15]; }
    out[bytes*2]=0;
  }
  bool begin(Handler handler) {
    handler_=handler;
    // Wi-Fi enables the hardware entropy source before creating credentials.
    if(!WiFi.mode(WIFI_AP)) return false;
    WiFi.setSleep(false);
    Preferences settings;
    if(!settings.begin("hexaphone",false)) return false;
    String stored=settings.getString("password","");
    bool valid=stored.length()==32;
    for(size_t i=0;i<stored.length();++i) if(!isHex(stored[i])) valid=false;
    if(!valid) {
      char generated[33]; randomHex(generated,16); stored=generated;
      if(settings.putString("password",stored)!=stored.length() || settings.getString("password","")!=stored) { settings.end();return false; }
    }
    settings.end(); password_=stored;
    char ssid[24]; snprintf(ssid,sizeof(ssid),"HexaBot-%04X",unsigned((ESP.getEfuseMac()>>32)&0xffff)); ssid_=ssid;
    if(!WiFi.softAPConfig(IPAddress(192,168,4,1),IPAddress(192,168,4,1),IPAddress(255,255,255,0)) ||
       !WiFi.softAP(ssid_.c_str(),password_.c_str(),1,false,2)) return false;
    server_.begin(); ready_=true; return true;
  }
  bool ready() const { return ready_; }
  const String &ssid() const { return ssid_; }
  const String &password() const { return password_; }
  // Work is bounded to four 256-byte reads / 512-byte nonblocking sends per loop.
  // A slow browser never owns the Arduino loop while waiting for data or ACKs.
  void poll() {
    if(!ready_) return;
    WiFiClient incoming=server_.accept();
    if(incoming) {
      bool accepted=false;
      for(auto &s:slots_) if(!s.active) {
        s.client=incoming;s.client.setNoDelay(true);s.active=true;s.started=millis();accepted=true;break;
      }
      if(!accepted) incoming.stop();
    }
    for(auto &s:slots_) if(s.active) {
      if(!s.client.connected() || uint32_t(millis()-s.started)>(s.responding?3000u:1000u)) { close(s);continue; }
      if(s.responding) { sendSome(s);continue; }
      int available=s.client.available();
      if(available<=0) continue;
      size_t amount=size_t(available)>256?256:size_t(available);
      if(s.used+amount>=sizeof(s.request)) { respond(s,413,"application/json","{\"ok\":false,\"message\":\"Request too large\"}");continue; }
      int got=s.client.read(reinterpret_cast<uint8_t *>(s.request+s.used),amount);
      if(got<=0) continue;
      s.used+=size_t(got);s.request[s.used]=0;
      if(!s.headerBytes) {
        char *end=strstr(s.request,"\r\n\r\n");
        if(!end) continue;
        s.headerBytes=size_t(end-s.request)+4;
        if(!parseHeaders(s)) { respond(s,400,"application/json","{\"ok\":false,\"message\":\"Invalid HTTP request\"}");continue; }
      }
      if(s.used>=s.headerBytes+s.contentLength) route(s);
    }
  }
 private:
  struct Slot {
    WiFiClient client;
    bool active=false,responding=false,hasOrigin=false,customHeader=false,crossSite=false;
    uint32_t started=0;
    char request[2048]={};
    size_t used=0,headerBytes=0,contentLength=0,sent=0;
    String method,path,host,origin,contentType,token,header,body;
    const uint8_t *asset=nullptr;size_t assetSize=0;
  } slots_[4];
  WiFiServer server_{80};
  Handler handler_=nullptr;
  bool ready_=false;
  String ssid_,password_;
  static bool isHex(char c) { return (c>='0'&&c<='9')||(c>='a'&&c<='f'); }
  static void close(Slot &s) { s.client.stop();s=Slot(); }
  static bool decimal(const String &s,size_t &value) {
    if(!s.length()||s.length()>4) return false;
    value=0;for(size_t i=0;i<s.length();++i) { if(s[i]<'0'||s[i]>'9')return false;value=value*10+size_t(s[i]-'0'); }
    return value<=512;
  }
  bool parseHeaders(Slot &s) {
    String headers(s.request);headers=headers.substring(0,s.headerBytes-2);
    int first=headers.indexOf("\r\n"),space=headers.indexOf(' '),last=headers.indexOf(' ',space+1);
    if(first<0||space<1||last<0||headers.substring(last+1,first)!="HTTP/1.1")return false;
    s.method=headers.substring(0,space);s.path=headers.substring(space+1,last);
    if(s.path.length()>64||(s.method!="GET"&&s.method!="POST"))return false;
    bool hostSeen=false,lengthSeen=false,tokenSeen=false,typeSeen=false,customSeen=false;
    int at=first+2;
    while(at<int(headers.length())) {
      int end=headers.indexOf("\r\n",at);if(end<0)break;if(end==at)break;
      int colon=headers.indexOf(':',at);if(colon<=at||colon>=end)return false;
      String name=headers.substring(at,colon);name.toLowerCase();
      String value=headers.substring(colon+1,end);value.trim();
      if(name=="host") { if(hostSeen)return false;hostSeen=true;s.host=value; }
      else if(name=="content-length") { if(lengthSeen||!decimal(value,s.contentLength))return false;lengthSeen=true; }
      else if(name=="transfer-encoding")return false;
      else if(name=="origin") { if(s.hasOrigin)return false;s.hasOrigin=true;s.origin=value; }
      else if(name=="content-type") { if(typeSeen)return false;typeSeen=true;s.contentType=value; }
      else if(name=="x-hexa-token") { if(tokenSeen)return false;tokenSeen=true;s.token=value; }
      else if(name=="x-hexa-phone") { if(customSeen)return false;customSeen=true;s.customHeader=value=="1"; }
      else if(name=="sec-fetch-site"&&value=="cross-site")s.crossSite=true;
      at=end+2;
    }
    return hostSeen&&(s.host=="192.168.4.1"||s.host=="192.168.4.1:80")&&(s.method!="POST"||lengthSeen);
  }
  bool parseForm(Slot &s,PhoneRequest &r) {
    String body;body.reserve(s.contentLength);
    for(size_t i=0;i<s.contentLength;++i)body+=s.request[s.headerBytes+i];
    int at=0;
    while(at<int(body.length())) {
      if(r.fields>=8)return false;
      int end=body.indexOf('&',at);if(end<0)end=body.length();
      int equal=body.indexOf('=',at);if(equal<=at||equal>=end)return false;
      String name=body.substring(at,equal),value=body.substring(equal+1,end);
      if(name.length()>16||value.length()>40)return false;
      for(size_t i=0;i<name.length();++i)if(!((name[i]>='a'&&name[i]<='z')||name[i]=='_'))return false;
      for(size_t i=0;i<value.length();++i)if(!((value[i]>='a'&&value[i]<='z')||(value[i]>='0'&&value[i]<='9')||value[i]=='-'))return false;
      for(uint8_t i=0;i<r.fields;++i)if(r.names[i]==name)return false;
      r.names[r.fields]=name;r.values[r.fields]=value;++r.fields;at=end+1;
    }
    return true;
  }
  void route(Slot &s) {
    if(s.method=="GET"&&s.contentLength) { respond(s,400,"application/json","{\"ok\":false}");return; }
    if(s.method=="GET"&&(s.path=="/"||s.path=="/style.css"||s.path=="/app.js")) {
      const uint8_t *asset=s.path=="/"?kPhoneIndexGzip:s.path=="/style.css"?kPhoneCssGzip:kPhoneJsGzip;
      size_t size=s.path=="/"?kPhoneIndexGzipSize:s.path=="/style.css"?kPhoneCssGzipSize:kPhoneJsGzipSize;
      const char *type=s.path=="/"?"text/html; charset=utf-8":s.path=="/style.css"?"text/css; charset=utf-8":"text/javascript; charset=utf-8";
      respond(s,200,type,String(),asset,size);return;
    }
    if(s.method=="POST"&&(!s.customHeader||s.crossSite||(s.hasOrigin&&s.origin!="http://192.168.4.1")||
       !(s.contentType=="application/x-www-form-urlencoded"||s.contentType.startsWith("application/x-www-form-urlencoded;")))) {
      respond(s,403,"application/json","{\"ok\":false,\"message\":\"Use the paired HexaBot page\"}");return;
    }
    PhoneRequest request;request.method=s.method;request.path=s.path;request.token=s.token;
    if(s.method=="POST"&&!parseForm(s,request)) {respond(s,400,"application/json","{\"ok\":false,\"message\":\"Invalid form\"}");return;}
    int status=200;String result=handler_(request,status);respond(s,status,"application/json",result);
  }
  void respond(Slot &s,int status,const char *type,const String &body,const uint8_t *asset=nullptr,size_t size=0) {
    s.body=body;s.asset=asset;s.assetSize=size;s.responding=true;s.sent=0;s.started=millis();
    s.header="HTTP/1.1 "+String(status)+" "+(status==200?"OK":"Error")+"\r\nContent-Type: "+type+"\r\nContent-Length: "+String(asset?size:body.length())+
      "\r\nConnection: close\r\nCache-Control: no-store\r\nX-Content-Type-Options: nosniff\r\nReferrer-Policy: no-referrer\r\nContent-Security-Policy: default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'self'\r\n";
    if(asset)s.header+="Content-Encoding: gzip\r\n";
    s.header+="\r\n";
  }
  void sendSome(Slot &s) {
    const size_t head=s.header.length(),body=s.asset?s.assetSize:s.body.length();
    if(s.sent>=head+body) {close(s);return;}
    const uint8_t *ptr;size_t available;
    if(s.sent<head) {ptr=reinterpret_cast<const uint8_t*>(s.header.c_str())+s.sent;available=head-s.sent;}
    else {ptr=(s.asset?s.asset:reinterpret_cast<const uint8_t*>(s.body.c_str()))+(s.sent-head);available=body-(s.sent-head);}
    const int sent=::send(s.client.fd(),ptr,available>512?512:available,MSG_DONTWAIT);
    if(sent>0)s.sent+=size_t(sent);
    else if(sent<0&&errno!=EAGAIN&&errno!=EWOULDBLOCK&&errno!=EINTR)close(s);
  }
};
