package main
import("context";"testing";"time")
func TestConversationPolicy(t *testing.T){
 now:=time.Unix(1000,0);p:=newConversationPolicy(now)
 if p.idle(now.Add(29*time.Second))!=""||p.idle(now.Add(30*time.Second))!="remind"||p.idle(now.Add(40*time.Second))!=""||p.idle(now.Add(60*time.Second))!="end"{t.Fatal("idle policy")}
 p.activity(now.Add(61*time.Second));if p.idle(now.Add(91*time.Second))!="remind"{t.Fatal("reminder did not reset")}
 if p.failed(false)||p.failed(true)||p.failed(false)||!p.failed(false){t.Fatal("consecutive failure limit")}
 if !p.expired(now.Add(180*time.Second)){t.Fatal("call deadline")}
}
func TestPlaybackImmediateFinishAndHangup(t *testing.T){
 if e:=awaitPlayback(context.Background(),func(done func()){done()},func(){});e!=nil{t.Fatal(e)}
 ctx,cancel:=context.WithCancel(context.Background());stopped:=false
 e:=awaitPlayback(ctx,func(done func()){cancel()},func(){stopped=true});if e==nil||!stopped{t.Fatal("hangup did not stop playback")}
}
