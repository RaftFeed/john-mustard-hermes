package main
import("context";"errors";"sync";"time")
type conversationPolicy struct{started,last time.Time;reminded bool;failures int}
func newConversationPolicy(now time.Time)*conversationPolicy{return &conversationPolicy{started:now,last:now}}
func(p *conversationPolicy)activity(now time.Time){p.last=now;p.reminded=false}
func(p *conversationPolicy)idle(now time.Time)string{elapsed:=now.Sub(p.last);if elapsed>=60*time.Second{return "end"};if elapsed>=30*time.Second&&!p.reminded{p.reminded=true;return "remind"};return ""}
func(p *conversationPolicy)failed(success bool)bool{if success{p.failures=0}else{p.failures++};return p.failures>=2}
func(p *conversationPolicy)expired(now time.Time)bool{return now.Sub(p.started)>=180*time.Second}
func awaitPlayback(ctx context.Context,start func(func()),stop func())error{
 finished:=make(chan struct{});var once sync.Once;start(func(){once.Do(func(){close(finished)})});timer:=time.NewTimer(45*time.Second);defer timer.Stop()
 select{case <-finished:return nil;case <-ctx.Done():stop();return ctx.Err();case <-timer.C:stop();return errors.New("playback timeout")}
}
