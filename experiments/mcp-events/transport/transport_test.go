package callback
import("context";"errors";"io";"net";"net/http";"net/netip";"strings";"testing")
const host="callback.example.com"
func TestAddressPolicy(t *testing.T){
 for _,s:=range []string{"127.0.0.1","10.0.0.1","169.254.169.254","100.64.0.1","::1","::ffff:127.0.0.1","fe80::1","ff02::1","2001:db8::1","2002::1","192.0.2.1","198.18.0.1"}{if public(netip.MustParseAddr(s)){t.Errorf("accepted %s",s)}}
 for _,s:=range []string{"8.8.8.8","2606:4700::1111"}{if !public(netip.MustParseAddr(s)){t.Errorf("rejected %s",s)}}
}
func TestTarget(t *testing.T){
 for _,s:=range []string{"http://"+host+"/x","https://"+host+".evil.test/x","https://user@"+host+"/x","https://"+host+":444/x","https://"+host+"/x#","https://"+host+"/x\\y"}{if _,e:=target(s,host);e==nil{t.Errorf("accepted %s",s)}}
 if _,e:=target("https://"+host+"/x?q=token",host);e!=nil{t.Fatal(e)}
}
func TestPinAndMixedAnswers(t *testing.T){
 calls:=0;var got string
 answers:=[]netip.Addr{netip.MustParseAddr("8.8.8.8")}
 resolve:=func(_ context.Context,n,h string)([]netip.Addr,error){calls++;if n!="ip"||h!=host{t.Fatal("unexpected lookup")};return answers,nil}
 connect:=func(_ context.Context,n,a string)(net.Conn,error){got=a;return nil,errors.New("fake dial")}
 d:=pinned(host,resolve,connect)
 d(context.Background(),"tcp",host+":443");if got!="8.8.8.8:443"||calls!=1{t.Fatal(got,calls)}
 got="";answers=append(answers,netip.MustParseAddr("127.0.0.1"));d(context.Background(),"tcp",host+":443");if got!=""||calls!=2{t.Fatal("mixed answer dialed")}
 d(context.Background(),"tcp","evil.test:443");if calls!=2{t.Fatal("unexpected lookup")}
}
type rt func(*http.Request)(*http.Response,error)
func(f rt)RoundTrip(r *http.Request)(*http.Response,error){return f(r)}
func TestSend(t *testing.T){
 h:=http.Header{};for _,n:=range []string{"webhook-id","webhook-timestamp","webhook-signature","X-MCP-Subscription-Id"}{h.Set(n,"synthetic")};h.Set("Content-Type","application/json")
 status:=200;reply:="ok";calls:=0
 c:=&http.Client{Transport:rt(func(r *http.Request)(*http.Response,error){calls++;b,_:=io.ReadAll(r.Body);if string(b)!="{}"||r.URL.Host!=host||r.Method!="POST"||r.Header.Get("webhook-signature")!="synthetic"{t.Fatal("request changed")};return &http.Response{StatusCode:status,Header:http.Header{},Body:io.NopCloser(strings.NewReader(reply))},nil}),CheckRedirect:func(*http.Request,[]*http.Request)error{return http.ErrUseLastResponse}}
 if s,b,e:=send(context.Background(),c,host,"https://"+host+"/x",[]byte("{}"),h);s!=200||string(b)!="ok"||e!=nil{t.Fatal(s,e)}
 status=302;if _,_,e:=send(context.Background(),c,host,"https://"+host+"/x",[]byte("{}"),h);e==nil{t.Fatal("redirect accepted")}
 status=200;reply=strings.Repeat("x",4097);if _,_,e:=send(context.Background(),c,host,"https://"+host+"/x",[]byte("{}"),h);e==nil{t.Fatal("oversize accepted")}
 h.Del("webhook-id");if _,_,e:=send(context.Background(),c,host,"https://"+host+"/x",[]byte("{}"),h);e==nil||calls!=3{t.Fatal("unsigned sent")}
}
func TestClientPolicy(t *testing.T){c:=client(host,nil,nil);tr:=c.Transport.(*http.Transport);if tr.Proxy!=nil||!tr.DisableKeepAlives||c.Timeout==0||tr.TLSClientConfig!=nil{t.Fatal("unexpected transport policy")};if c.CheckRedirect(nil,nil)!=http.ErrUseLastResponse{t.Fatal("redirect enabled")}}
