package main

import (
 "context"
 "errors"
 "flag"
 "fmt"
 "io"
 "os"
 "strconv"
 "strings"
 "sync"
 "sync/atomic"
 "time"

 meowcaller "github.com/purpshell/meowcaller"
 "github.com/rs/zerolog"
)

func runConversation(ctx context.Context,args []string,stderr io.Writer)error{
 flags:=flag.NewFlagSet("conversation",flag.ContinueOnError);flags.SetOutput(stderr);store:=flags.String("store","/session/whatsapp.db","paired private session");if e:=flags.Parse(args);e!=nil{return e};if flags.NArg()!=0{return errors.New("conversation accepts no destination arguments")}
 key,e:=os.ReadFile(os.Getenv("VOICE_KEY_FILE"));if e!=nil{return errors.New("cannot read voice bearer file")};client,e:=newVoiceClient(os.Getenv("JOHN_VOICE_URL"),strings.TrimSpace(string(key)));if e!=nil{return e}
 ctx,cancel:=context.WithCancel(ctx);defer cancel();s,e:=client.start(ctx);if e!=nil{return e}
 defer func(){cleanup,stop:=context.WithTimeout(context.Background(),5*time.Second);defer stop();_,_=client.request(cleanup,"DELETE","/sessions/"+s.CallID,nil,0)}()
 clips:=map[string][]byte{};for _,name:=range []string{"greeting","idle","error"}{clips[name],e=client.request(ctx,"GET","/audio/"+name,nil,0);if e!=nil{return e}}
 log:=zerolog.Ctx(ctx);session,e:=openSession(ctx,*store,*log);if e!=nil{return e};defer session.Close();caller:=meowcaller.NewClient(session.client,meowcaller.WithLogger(*log));if e=session.ConnectPaired(ctx);e!=nil{return e}
 call,e:=caller.Call(ctx,"+"+s.TargetPhone);if e!=nil{return errors.New("place conversation call failed")};defer call.Hangup()
 ready:=make(chan struct{});ended:=make(chan struct{});var onceReady,onceEnd sync.Once
 call.OnReady(func(){onceReady.Do(func(){close(ready)})});call.OnEnd(func(string){onceEnd.Do(func(){close(ended);cancel()})})
 frames:=make(chan []float32,32);var listening atomic.Bool;var overrun atomic.Bool
 call.Receive(meowcaller.SinkFunc(func(frame []float32){if !listening.Load(){return};copyFrame:=append([]float32(nil),frame...);select{case frames<-copyFrame:default:overrun.Store(true)}}))
 switch call.State(){case meowcaller.CallPhaseActive:onceReady.Do(func(){close(ready)});case meowcaller.CallPhaseEnded:return errors.New("call already ended")}
 select{case <-ready:case <-ended:return errors.New("call ended before audio ready");case <-time.After(30*time.Second):return errors.New("answer timeout");case <-ctx.Done():return ctx.Err()}
 ctx,stop:=context.WithTimeout(ctx,180*time.Second);defer stop();if _,e=client.request(ctx,"POST","/sessions/"+s.CallID+"/connected",nil,0);e!=nil{return e}
 player:=meowcaller.NewPlayer();call.Subscribe(player);defer player.Stop();policy:=newConversationPolicy(time.Now())
 threshold:=0.012;if v:=os.Getenv("VOICE_ENERGY_THRESHOLD");v!=""{threshold,e=strconv.ParseFloat(v,64);if e!=nil||threshold<=0||threshold>1{return errors.New("invalid energy threshold")}}
 detector:=newDetector(threshold)
 play:=func(audio []byte)error{
  listening.Store(false)
  source,err:=meowcaller.MP3Bytes(audio);if err!=nil{return errors.New("invalid response MP3")};defer source.Close()
  if err=awaitPlayback(ctx,func(done func()){player.OnFinish(done);player.Play(source)},player.Stop);err!=nil{return err}
  select{case <-time.After(500*time.Millisecond):case <-ctx.Done():return ctx.Err()};for len(frames)>0{<-frames};detector.reset();listening.Store(true);return nil
 }
 if e=play(clips["greeting"]);e!=nil{return e};fmt.Fprintln(stderr,"Voice conversation listening")
 sequence:=0;policy.activity(time.Now());tick:=time.NewTicker(100*time.Millisecond);defer tick.Stop()
 for{select{
 case <-ctx.Done():return nil
 case <-ended:return nil
 case frame:=<-frames:
  if overrun.Load(){return errors.New("audio receive buffer overrun")}
  segment:=detector.push(frame);if detector.voiced>0{policy.activity(time.Now())};if segment==nil{continue}
  listening.Store(false);sequence++;turnCtx,turnStop:=context.WithTimeout(ctx,60*time.Second);started:=time.Now();audio,err:=client.request(turnCtx,"POST","/sessions/"+s.CallID+"/turn",encodeWav(segment),sequence);turnStop()
  if ctx.Err()!=nil{return nil};fmt.Fprintf(stderr,"Voice turn %d completed in %s; success=%t\n",sequence,time.Since(started).Round(time.Millisecond),err==nil)
  terminate:=policy.failed(err==nil);if err!=nil{if e=play(clips["error"]);e!=nil{return e};if terminate{return errors.New("two consecutive voice provider failures")}}else{if e=play(audio);e!=nil{return e}}
  policy.activity(time.Now())
 case <-tick.C:
  if policy.expired(time.Now()){return nil};switch policy.idle(time.Now()){case "end":return nil;case "remind":if e=play(clips["idle"]);e!=nil{return e}}
 }}
}
