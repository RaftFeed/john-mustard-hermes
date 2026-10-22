package main

import (
 "context"
 "net/http"
 "net/http/httptest"
 "strings"
 "testing"
)

func TestVoiceClientAuthSequenceAndErrors(t *testing.T){
 var calls int
 server:=httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter,r *http.Request){calls++;if r.Header.Get("Authorization")!="Bearer "+strings.Repeat("x",40){t.Error("missing auth")};if r.URL.Path=="/internal/voice/sessions"{w.Header().Set("Content-Type","application/json");w.Write([]byte(`{"callId":"12345678-1234-1234-1234-123456789012","targetPhone":"6285236467838"}`));return};if r.Header.Get("X-Voice-Sequence")!="1"{t.Error("sequence missing")};w.WriteHeader(409)}));defer server.Close()
 c,e:=newVoiceClient(server.URL,strings.Repeat("x",40));if e!=nil{t.Fatal(e)};s,e:=c.start(context.Background());if e!=nil||s.TargetPhone!="6285236467838"{t.Fatal("invalid start",e)}
 if _,e=c.request(context.Background(),"POST","/sessions/"+s.CallID+"/turn",encodeWav([]int16{1}),1);e==nil{t.Fatal("HTTP failure ignored")};if calls!=2{t.Fatal("unexpected retry")}
 ctx,cancel:=context.WithCancel(context.Background());cancel();if _,e=c.request(ctx,"GET","/audio/greeting",nil,0);e==nil{t.Fatal("cancellation ignored")};if calls!=2{t.Fatal("canceled request dispatched")}
}
