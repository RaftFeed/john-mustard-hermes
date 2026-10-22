package main

import (
 "bytes"
 "context"
 "encoding/json"
 "errors"
 "fmt"
 "io"
 "net/http"
 "net/url"
 "strconv"
 "strings"
 "time"
)

type voiceSession struct{CallID string `json:"callId"`;TargetPhone string `json:"targetPhone"`}
type voiceClient struct{base,key string;http *http.Client}
func newVoiceClient(base,key string)(*voiceClient,error){
 u,e:=url.Parse(base);if e!=nil||u.Scheme!="http"||u.Hostname()==""||u.User!=nil||u.RawQuery!=""||u.Fragment!=""||u.Path!=""&&u.Path!="/"||len(key)<32{return nil,errors.New("invalid internal voice configuration")}
 return &voiceClient{strings.TrimRight(base,"/"),key,&http.Client{Timeout:75*time.Second,CheckRedirect:func(*http.Request,[]*http.Request)error{return errors.New("redirect refused")}}},nil
}
func(c *voiceClient)request(ctx context.Context,method,path string,data []byte,seq int)([]byte,error){
 req,e:=http.NewRequestWithContext(ctx,method,c.base+"/internal/voice"+path,bytes.NewReader(data));if e!=nil{return nil,e};req.Header.Set("Authorization","Bearer "+c.key)
 if seq>0{req.Header.Set("Content-Type","audio/wav");req.Header.Set("X-Voice-Sequence",strconv.Itoa(seq))}
 res,e:=c.http.Do(req);if e!=nil{return nil,errors.New("internal voice connection failed")};defer res.Body.Close()
 if res.StatusCode<200||res.StatusCode>=300{return nil,fmt.Errorf("internal voice HTTP %d",res.StatusCode)}
 limit:=5*1024*1024;if seq==0&&!strings.Contains(path,"/audio/"){limit=4096}else if !strings.HasPrefix(res.Header.Get("Content-Type"),"audio/"){return nil,errors.New("expected audio response")}
 b,e:=io.ReadAll(io.LimitReader(res.Body,int64(limit+1)));if e!=nil{return nil,errors.New("voice response read failed")};if len(b)>limit{return nil,errors.New("voice response too large")};return b,nil
}
func(c *voiceClient)start(ctx context.Context)(voiceSession,error){var s voiceSession;b,e:=c.request(ctx,"POST","/sessions",nil,0);if e==nil{e=json.Unmarshal(b,&s)};if e==nil&&(len(s.CallID)!=36||len(s.TargetPhone)<7||strings.Trim(s.TargetPhone,"0123456789")!=""){e=errors.New("invalid session identity")};return s,e}
