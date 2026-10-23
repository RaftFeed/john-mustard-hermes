package meowcaller
import("bytes";"context";"errors";"strings";"testing";"github.com/rs/zerolog";waBinary "go.mau.fi/whatsmeow/binary")
func TestMediaFailureEndsCall(t *testing.T){
 c:=&Call{};ended:=0;c.OnEnd(func(reason string){if reason!="media-error"{t.Error("unexpected reason")};ended++})
 e:=&engine{c:&Client{log:zerolog.Nop()},calls:map[string]*engineCall{"test":{call:c}}}
 e.reportMediaFailure("test",context.Canceled);if ended!=0{t.Fatal("normal cancellation reported as failure")}
 e.reportMediaFailure("test",errors.New("relay receive failed"));if ended!=1||c.State()!=CallPhaseEnded{t.Fatal("media failure not propagated")}
}
func TestCallSignalTraceExcludesPayload(t *testing.T){
 var out bytes.Buffer;e:=&engine{c:&Client{log:zerolog.New(&out)},calls:map[string]*engineCall{}}
 e.onCallRaw(&waBinary.Node{Tag:"call",Content:[]waBinary.Node{{Tag:"diagnostic",Attrs:waBinary.Attrs{"call-id":"test"},Content:[]byte("private-key-or-audio")}}})
 if !strings.Contains(out.String(),"diagnostic")||strings.Contains(out.String(),"private-key-or-audio"){t.Fatal("missing or unsafe signal trace")}
}
