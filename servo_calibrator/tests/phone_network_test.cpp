// Host transport harness: no Wi-Fi, serial ports, or hardware are opened.
#include <algorithm>
#include <cassert>
#include <cctype>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <deque>
#include <map>
#include <memory>
#include <string>
#include <vector>
#include <cerrno>

class String {
  std::string v;
 public:
  String()=default; String(const char *s):v(s?s:""){} String(const std::string&s):v(s){}
  template<class T, typename std::enable_if<std::is_arithmetic<T>::value,int>::type=0>
  String(T n):v(std::to_string(n)){}
  size_t length()const{return v.size();} const char*c_str()const{return v.c_str();}
  char operator[](size_t i)const{return v[i];}
  void reserve(size_t n){v.reserve(n);} void toLowerCase(){for(char&c:v)c=std::tolower(c);}
  void trim(){size_t first=v.find_first_not_of(" \t\r\n"),last=v.find_last_not_of(" \t\r\n");v=first==v.npos?"":v.substr(first,last-first+1);}
  int indexOf(const char*s,int start=0)const{auto p=v.find(s,size_t(std::max(start,0)));return p==v.npos?-1:int(p);}
  int indexOf(char c,int start=0)const{auto p=v.find(c,size_t(std::max(start,0)));return p==v.npos?-1:int(p);}
  String substring(int start,int end)const{return v.substr(size_t(std::max(start,0)),size_t(std::max(0,end-start)));}
  String substring(int start)const{return v.substr(size_t(std::max(start,0)));}
  bool startsWith(const char*s)const{return v.rfind(s,0)==0;}
  String&operator+=(char c){v+=c;return *this;} String&operator+=(const String&s){v+=s.v;return *this;}
  friend String operator+(const String&a,const String&b){return a.v+b.v;}
  friend bool operator==(const String&a,const String&b){return a.v==b.v;}
  friend bool operator!=(const String&a,const String&b){return !(a==b);}
};
uint32_t fakeNow=0; uint32_t millis(){return fakeNow;}
struct ESPClass {uint64_t getEfuseMac(){return 0x1234567890abcdefULL;}} ESP;
void esp_fill_random(void*out,size_t n){std::memset(out,0xab,n);}
class IPAddress{public:IPAddress(int,int,int,int){}};
constexpr int WIFI_AP=1,MSG_DONTWAIT=0x80;
struct Transport {int id;bool connected=true,blocked=false;std::string input,output;size_t cursor=0,readBytes=0,sendBytes=0;};
std::deque<std::shared_ptr<Transport>> arrivals;
std::map<int,std::shared_ptr<Transport>> transports;
int nextId=1;
class WiFiClient {
  std::shared_ptr<Transport> t;
 public:
  WiFiClient()=default;explicit WiFiClient(std::shared_ptr<Transport>x):t(x){}
  explicit operator bool()const{return t&&t->connected;}
  void setNoDelay(bool){} bool connected(){return t&&t->connected;}
  int available(){return t?int(t->input.size()-t->cursor):0;}
  int read(uint8_t*out,size_t n){n=std::min(n,size_t(available()));std::memcpy(out,t->input.data()+t->cursor,n);t->cursor+=n;t->readBytes+=n;return int(n);}
  void stop(){if(t)t->connected=false;} int fd(){return t?t->id:-1;}
};
class WiFiServer{public:explicit WiFiServer(int){}void begin(){} WiFiClient accept(){if(arrivals.empty())return {};auto t=arrivals.front();arrivals.pop_front();return WiFiClient(t);}};
struct WiFiClass {bool mode(int){return true;}void setSleep(bool){}bool softAPConfig(IPAddress,IPAddress,IPAddress){return true;}bool softAP(const char*,const char*,int,bool,int){return true;}} WiFi;
class Preferences{public:bool begin(const char*,bool){return true;}String getString(const char*,const char*){return "0123456789abcdef0123456789abcdef";}size_t putString(const char*,const String&s){return s.length();}void end(){}};
int send(int fd,const void*data,size_t n,int flags){assert(flags==MSG_DONTWAIT);auto t=transports.at(fd);if(t->blocked){errno=EAGAIN;return -1;}t->output.append(static_cast<const char*>(data),n);t->sendBytes+=n;return int(n);}
#include "PhoneNetwork.h"

int routed=0;
PhoneRequest lastRequest;
String handler(const PhoneRequest&r,int&status){++routed;lastRequest=r;status=200;return "{\"ok\":true}";}
std::shared_ptr<Transport> connect(const std::string&s){auto t=std::make_shared<Transport>();t->id=nextId++;t->input=s;transports[t->id]=t;arrivals.push_back(t);return t;}
std::string request(const std::string&body="token=0123456789abcdef0123456789abcdef&seq=1&action=drive",const std::string&extra="",const std::string&host="192.168.4.1"){
  return "POST /api/phone/action HTTP/1.1\r\nHost: "+host+"\r\nX-Hexa-Phone: 1\r\nContent-Type: application/x-www-form-urlencoded\r\nContent-Length: "+std::to_string(body.size())+"\r\n"+extra+"\r\n"+body;
}
void pump(PhoneNetwork&net,int n=30){for(int i=0;i<n;++i){net.poll();++fakeNow;}}
void rejected(PhoneNetwork&net,const std::string&req,int status){int before=routed;auto t=connect(req);pump(net);assert(routed==before);assert(t->output.rfind("HTTP/1.1 "+std::to_string(status)+" ",0)==0);assert(!t->connected);}

int main(){
  PhoneNetwork net;assert(net.begin(handler));
  // Complete and arbitrarily split requests execute once, and only once complete.
  std::string good=request("token=0123456789abcdef0123456789abcdef&seq=1&action=drive","Origin: http://192.168.4.1\r\n");
  auto t=connect(good.substr(0,11));pump(net,3);assert(routed==0);
  for(size_t i=11;i<good.size();++i){t->input+=good[i];net.poll();++fakeNow;if(i+1<good.size())assert(routed==0);}
  assert(routed==1);assert(lastRequest.field("action")=="drive");assert(lastRequest.field("seq")=="1");pump(net);assert(!t->connected);assert(t->output.find("Cache-Control: no-store")!=std::string::npos);
  rejected(net,request("seq=1","Origin: http://evil.test\r\n"),403);
  rejected(net,request("seq=1","Sec-Fetch-Site: cross-site\r\n"),403);
  rejected(net,request("seq=1","","evil.test"),400);
  rejected(net,request("seq=1","Host: 192.168.4.1\r\n"),400);
  rejected(net,request("seq=1","Content-Length: 5\r\n"),400);
  rejected(net,request("seq=1","Transfer-Encoding: chunked\r\n"),400);
  rejected(net,request("seq=1&seq=2"),400);
  rejected(net,request("seq=%31"),400);
  rejected(net,request("x="+std::string(41,'a')),400);
  rejected(net,request("a=1&b=1&c=1&d=1&e=1&f=1&g=1&h=1&i=1"),400);
  rejected(net,request(std::string(513,'a')),400);
  auto missing=request("seq=1");missing.erase(missing.find("X-Hexa-Phone: 1\r\n"),17);rejected(net,missing,403);
  rejected(net,"GET /api/phone/state HTTP/1.1\r\nHost: 192.168.4.1\r\nContent-Length: 1\r\n\r\nx",400);
  // Header/body reads remain bounded and oversized unclosed headers fail closed.
  auto huge=connect("GET /api/phone/state HTTP/1.1\r\nHost: 192.168.4.1\r\nLong: "+std::string(2300,'x'));
  net.poll();assert(huge->readBytes<=256);pump(net);assert(huge->output.rfind("HTTP/1.1 413 ",0)==0);
  // Partial clients cannot block processing or persist past the absolute deadline.
  auto partial=connect(good.substr(0,11));net.poll();uint32_t began=fakeNow;
  auto valid=connect(request());pump(net);assert(valid->output.find("200 OK")!=std::string::npos);
  partial->input+="P";fakeNow=began+1001;net.poll();assert(!partial->connected);
  // Non-reading clients get no blocking retry loop; slots remain usable.
  auto slow=connect("GET / HTTP/1.1\r\nHost: 192.168.4.1\r\n\r\n");slow->blocked=true;net.poll();uint32_t responseStart=fakeNow;
  auto concurrent=connect(request());pump(net);assert(concurrent->output.find("200 OK")!=std::string::npos);assert(slow->connected);
  fakeNow=responseStart+3001;net.poll();assert(!slow->connected);
  // 4-slot limit bounds memory; fifth pending connection is closed.
  std::vector<std::shared_ptr<Transport>> waiting;
  for(int i=0;i<5;++i){waiting.push_back(connect("POST"));net.poll();}
  for(int i=0;i<4;++i)assert(waiting[i]->connected);assert(!waiting[4]->connected);fakeNow+=1001;net.poll();
  // Receive deadline remains correct over millis wraparound.
  fakeNow=UINT32_MAX-200;auto wrapped=connect("POST");net.poll();fakeNow+=1001;net.poll();assert(!wrapped->connected);
  std::puts("Phone HTTP chunking, bounds, deadlines, origin checks and concurrency passed");
}
