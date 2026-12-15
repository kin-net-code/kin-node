// Package callback is an experimental HTTPS transport, not an MCP service.
// The trusted caller supplies an exact locally approved DNS host and signed body.
package callback

import (
 "bytes"
 "context"
 "errors"
 "io"
 "net"
 "net/http"
 "net/netip"
 "net/url"
 "strings"
 "time"
)

const limit = 4096
var blocked = []netip.Prefix{
 netip.MustParsePrefix("0.0.0.0/8"), netip.MustParsePrefix("100.64.0.0/10"),
 netip.MustParsePrefix("192.0.0.0/24"), netip.MustParsePrefix("192.0.2.0/24"),
 netip.MustParsePrefix("192.88.99.0/24"), netip.MustParsePrefix("198.18.0.0/15"),
 netip.MustParsePrefix("198.51.100.0/24"), netip.MustParsePrefix("203.0.113.0/24"),
 netip.MustParsePrefix("240.0.0.0/4"), netip.MustParsePrefix("2001::/23"),
 netip.MustParsePrefix("2001:db8::/32"), netip.MustParsePrefix("2002::/16"),
 netip.MustParsePrefix("3fff::/20"),
}
func public(ip netip.Addr) bool {
 if !ip.IsValid() || ip.Zone()!="" { return false }
 ip=ip.Unmap()
 if !ip.IsGlobalUnicast() || ip.IsPrivate() || ip.IsLoopback() || ip.IsLinkLocalUnicast() {return false}
 for _,p:=range blocked {if p.Contains(ip) {return false}}
 return ip.Is4() || netip.MustParsePrefix("2000::/3").Contains(ip)
}
func target(raw, host string) (*url.URL,error) {
 if len(raw)>2048 || host=="" || strings.ContainsAny(host,"/:@\\%") {return nil,errors.New("invalid target policy")}
 for _,c:=range raw {if c<33 || c>126 || c=='\\' {return nil,errors.New("invalid target")}}
 u,e:=url.Parse(raw)
 if e!=nil || u.Scheme!="https" || u.Hostname()!=host || u.User!=nil || u.Fragment!="" || strings.Contains(raw,"#") || u.Opaque!="" || (u.Host!=host && u.Host!=host+":443") || !strings.HasPrefix(u.Path,"/") {return nil,errors.New("invalid target")}
 if _,e=netip.ParseAddr(host);e==nil{return nil,errors.New("DNS host required")}
 return u,nil
}
type lookup func(context.Context,string,string)([]netip.Addr,error)
type dial func(context.Context,string,string)(net.Conn,error)
func pinned(host string, resolve lookup, connect dial) dial {
 return func(ctx context.Context, network,address string)(net.Conn,error){
  h,p,e:=net.SplitHostPort(address)
  if e!=nil || h!=host || p!="443" {return nil,errors.New("destination mismatch")}
  ips,e:=resolve(ctx,"ip",h)
  if e!=nil || len(ips)==0 || len(ips)>32 {return nil,errors.New("resolution failed")}
  for _,ip:=range ips {if !public(ip){return nil,errors.New("nonpublic answer")}}
  // No second DNS lookup, no proxy and no fallback to an unvalidated address.
  return connect(ctx,network,net.JoinHostPort(ips[0].Unmap().String(),p))
 }
}
func client(host string, resolve lookup, connect dial) *http.Client {
 return &http.Client{Timeout:10*time.Second,
  CheckRedirect:func(*http.Request,[]*http.Request)error{return http.ErrUseLastResponse},
  Transport:&http.Transport{Proxy:nil,DialContext:pinned(host,resolve,connect),
   DisableKeepAlives:true,TLSHandshakeTimeout:5*time.Second,ResponseHeaderTimeout:5*time.Second,
   MaxResponseHeaderBytes:8192},}
}
// Send sends exact signed bytes to one approved host; never logs the URL or key.
// Host approval must originate outside the subscriber and model. No real host is
// built into this package. The caller owns authorization and durable retry state.
func Send(ctx context.Context, host, raw string, body []byte, headers http.Header)(int,[]byte,error){
 c:=client(host,net.DefaultResolver.LookupNetIP,(&net.Dialer{Timeout:5*time.Second}).DialContext)
 defer c.CloseIdleConnections()
 return send(ctx,c,host,raw,body,headers)
}
func send(ctx context.Context,c *http.Client,host,raw string,body []byte,headers http.Header)(int,[]byte,error){
 u,e:=target(raw,host);if e!=nil{return 0,nil,e}
 if len(body)==0 || len(body)>limit{return 0,nil,errors.New("body limit")}
 req,e:=http.NewRequestWithContext(ctx,http.MethodPost,u.String(),bytes.NewReader(body));if e!=nil{return 0,nil,errors.New("invalid request")}
 for _,name:=range []string{"Content-Type","webhook-id","webhook-timestamp","webhook-signature","X-MCP-Subscription-Id"}{
  v:=headers.Values(name);if len(v)!=1 || v[0]=="" || len(v[0])>512 || strings.ContainsAny(v[0],"\r\n"){return 0,nil,errors.New("invalid signed headers")};req.Header.Set(name,v[0])
 }
 if req.Header.Get("Content-Type")!="application/json" {return 0,nil,errors.New("content type")}
 resp,e:=c.Do(req);if e!=nil{return 0,nil,errors.New("delivery failed")};defer resp.Body.Close()
 if resp.StatusCode>=300 && resp.StatusCode<400{return resp.StatusCode,nil,errors.New("redirect refused")}
 data,e:=io.ReadAll(io.LimitReader(resp.Body,limit+1));if e!=nil || len(data)>limit{return 0,nil,errors.New("response limit or read failure")}
 return resp.StatusCode,data,nil
}
